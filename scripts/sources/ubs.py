"""Veille stages UBS Luxembourg.

Source: jobs.ubs.com (moteur IBM Kenexa BrassRing / TalentGateway, partnerid 25008,
siteid 5131, linkId 15232, lie a la page early-careers d'ubs.com).

Flux anonyme (aucun login, aucun captcha):
  1. GET de la page de recherche -> cookies de session + jeton CSRF (__RequestVerificationToken).
  2. POST /TgNewUI/Search/Ajax/ProcessSortAndShowMoreJobs (JSON, header RFT=jeton),
     pageNumber = 1..N, 50 offres par page, jusqu'a JobsCount.
Filtre: localisation contient Luxembourg ET titre de type stage/internship/trainee.
"""
from __future__ import annotations

import html
import json
import re
import sys
import time
import urllib.robotparser

import requests
from internship_filter import keep_internship  # noqa: E402

BASE = "https://jobs.ubs.com"
LANDING = (
    BASE + "/TGnewUI/Search/home/HomeWithPreLoad?partnerid=25008&siteid=5131"
    "&PageType=searchResults&SearchType=linkquery&LinkID=15232"
)
SEARCH_EP = BASE + "/TgNewUI/Search/Ajax/ProcessSortAndShowMoreJobs"
JOB_URL = BASE + "/TGnewUI/Search/home/HomeWithPreLoad?partnerid=25008&siteid=5131&PageType=JobDetails&jobid={id}"

USER_AGENT = "Mozilla/5.0 (compatible; stage-watch/1.0)"
TIMEOUT = (10, 30)  # (connect, read) en secondes
PAGE_SIZE = 50
MAX_PAGES = 20  # 87 offres le 12/11/2026 = 2 pages de 50
PAUSE_S = 1.0  # entre deux POST

TOKEN_RE = re.compile(r'name="__RequestVerificationToken"[^>]*value="([^"]+)"')
LU_RE = re.compile(
    r"\b(luxembourg|kirchberg|munsbach|leudelange|belval|esch-sur-alzette|strassen|bertrange|howald"
    r"|senningerberg|findel|windhof|bettembourg|gasperich|contern|mamer|capellen|lu|lux)\b", re.IGNORECASE)
FR_RE = re.compile(r"\b(france|paris|la d[eé]fense|courbevoie|puteaux|neuilly|lyon|marseille|lille|bordeaux|toulouse|nantes"
                   r"|strasbourg|nice)\b", re.IGNORECASE)


def _robots_allows(url: str) -> bool:
    """Lit robots.txt du domaine de l'URL et teste l'URL. 404 = pas de regles (autorise)."""
    scheme, host = url.split("/")[0], url.split("/")[2]
    robots_url = f"{scheme}//{host}/robots.txt"
    rp = urllib.robotparser.RobotFileParser()
    try:
        resp = requests.get(robots_url, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
    except requests.RequestException as exc:
        raise RuntimeError(f"UBS: robots.txt injoignable: {exc}") from exc
    if resp.status_code in (401, 403):
        return False
    if resp.status_code >= 500:
        raise RuntimeError(f"robots.txt indisponible ({resp.status_code}) sur {host}")
    if resp.status_code == 200:
        rp.parse(resp.text.splitlines())
        return rp.can_fetch(USER_AGENT, url)
    return True  # 4xx hors 401/403 : pas de robots.txt -> pas de restriction


def check_robots() -> None:
    for url in (LANDING, SEARCH_EP):  # seuls hotes reellement appeles (jobs.ubs.com)
        if not _robots_allows(url):
            raise PermissionError(f"BLOQUE robots.txt: {url}")


def _read_pass(session, headers, raw: dict, total):
    """Une passe de pagination (pages 1..N) ; complete `raw` (par reqid) et renvoie JobsCount."""
    seen_pass: set[str] = set()  # reqid vus pendant CETTE passe (garde anti-boucle ; raw peut deja en contenir)
    for page in range(1, MAX_PAGES + 1):
        if page > 1:
            time.sleep(PAUSE_S)
        body = {
            "partnerId": "25008",
            "siteId": "5131",
            "keyword": "",
            "location": "",
            "keywordCustomSolrFields": [],
            "locationCustomSolrFields": [],
            "Latitude": 0,
            "Longitude": 0,
            "linkId": "15232",
            "facetfilterfields": {"Facet": []},
            "powersearchoptions": {"PowerSearchOption": []},
            "SortType": "LastUpdated",
            "pageNumber": page,
            "encryptedSessionValue": "",
        }
        try:
            resp = session.post(SEARCH_EP, data=json.dumps(body), headers=headers, timeout=TIMEOUT)
            resp.raise_for_status()
            data = resp.json()
        except (requests.RequestException, ValueError) as exc:
            raise RuntimeError(f"UBS: page {page} illisible: {exc}") from exc
        if not isinstance(data, dict):
            raise RuntimeError("UBS: reponse JSON inattendue (markup change ?)")
        total = data.get("JobsCount", total)
        if total is None:
            raise RuntimeError("UBS: JobsCount absent de la reponse (format change ?)")
        jobs = (data.get("Jobs") or {}).get("Job") or []
        if not jobs:
            if page == 1 and int(total) > 0:
                raise RuntimeError(f"UBS: {total} offres annoncees, page 1 vide (format change ?)")
            break
        new = 0
        for job in jobs:
            fields = {q.get("QuestionName"): q.get("Value") or "" for q in job.get("Questions", [])}
            rid = fields.get("reqid")
            if rid and rid not in seen_pass:
                seen_pass.add(rid)
                new += 1
                raw.setdefault(rid, fields)
        if new == 0 or len(jobs) < PAGE_SIZE:
            break
        if total is not None and len(raw) >= int(total):
            break
    return total


def _fetch_raw_jobs() -> dict[str, dict[str, str]]:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    try:
        landing = session.get(LANDING, timeout=TIMEOUT)
        landing.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(f"UBS: page de recherche illisible: {exc}") from exc
    match = TOKEN_RE.search(landing.text)
    if not match:
        raise RuntimeError("Jeton CSRF introuvable sur la page de recherche")
    headers = {
        "RFT": match.group(1),
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json",
    }

    raw: dict[str, dict[str, str]] = {}
    total = None
    # Tri "LastUpdated" : une offre mise a jour entre deux POST change de rang, d'ou un doublon en haut de la
    # page suivante et une offre jamais vue (N-1 lues sur N annoncees). On refait donc jusqu'a 3 passes en
    # fusionnant par reqid ; l'ecart persistant apres 3 passes leve toujours.
    for attempt in range(3):
        total = _read_pass(session, headers, raw, total)
        if int(total or 0) <= len(raw):
            break
        time.sleep(PAUSE_S)
    if int(total or 0) > 0 and not any(f.get("jobtitle") for f in raw.values()):
        raise RuntimeError(f"UBS: {total} offres annoncees, 0 exploitable (markup change ?)")
    if int(total or 0) > len(raw):
        raise RuntimeError(f"UBS: {len(raw)} offres lues, {total} annoncees (pagination tronquee ?)")
    if raw and not any(f.get("formtext23") or f.get("formtext2") for f in raw.values()):
        raise RuntimeError("UBS: champs de lieu (formtext23/formtext2) absents, format change ?")
    return raw


def fetch_ubs() -> list[dict]:
    """Retourne les stages UBS en Luxembourg: [{"id","title","location","url"}, ...]."""
    check_robots()
    raw = _fetch_raw_jobs()
    result: list[dict] = []
    for rid, fields in raw.items():
        location = html.unescape(fields.get("formtext23") or "").strip()
        city = html.unescape(fields.get("formtext2") or "").strip()
        if not any(rx.search(v) for rx in (LU_RE, FR_RE) for v in (location, city)):  # LU + FR (métier FR : banks_scanner)
            continue
        title = html.unescape(fields.get("jobtitle") or "").strip()
        if not keep_internship(title):
            continue
        result.append(
            {
                "id": rid,
                "title": title,
                "location": ", ".join(dict.fromkeys(x for x in (city, location) if x)),
                "url": JOB_URL.format(id=rid),
            }
        )
    return result


if __name__ == "__main__":
    try:
        offers = fetch_ubs()
    except Exception as exc:  # affiche l'erreur sans trace pour le bot
        print(f"ERREUR: {exc}")
        sys.exit(1)
    print(f"{len(offers)} stage(s) UBS Luxembourg")
    for offer in offers[:3]:
        print(f"{offer['title']} | {offer['url']}")
