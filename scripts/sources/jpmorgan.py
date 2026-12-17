"""Veille stages J.P. Morgan (Luxembourg) via l'API Oracle HCM CE (jpmc.fa.oraclecloud.com, site CX_1001).

robots.txt lu le 2026-10-29 sur jpmc.fa.oraclecloud.com (hote different de careers.jpmorgan.com) : HTTP 403
(Block-Reason: Invalid_URL_Block, c'est le WAF, pas un fichier robots). RFC 9309 : 4xx = « unavailable » = pas de
restriction ; meme regle que scripts/sources/esm.py. 5xx/injoignable = on s'abstient. Si un robots.txt 200 apparait,
il est applique (plus longue regle gagne). Le endpoint hcmRestApi/.../recruitingCEJobRequisitions repond 200 sans
contournement (User-Agent standard, aucun en-tete navigateur) ; si le WAF refuse (403/429) on leve une erreur, sans retry.
Depuis le 12/12/2026 le pod repond 302 (sans Location) + page « Unplanned Outage » (en-tete x-oracle-rats-data:
unplanned-outage) pour robots.txt, l'API et la page offre : erreur explicite, un seul GET robots par passage, API non appelee.
Requetes par passage : 1 (robots) + 3 (recherche plein texte « Luxembourg », « internship Luxembourg », « internship France ») = 4.
"""
from __future__ import annotations

import os
import re
import sys
import time
from urllib.parse import quote, urlsplit

import requests
from internship_filter import keep_internship  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402

HOST = "jpmc.fa.oraclecloud.com"
SITE = "CX_1001"
API = f"https://{HOST}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
PUBLIC = f"https://{HOST}/hcmUI/CandidateExperience/en/sites/{SITE}/job/"
USER_AGENT = ("Mozilla/5.0 (compatible; StageWatch/1.0; veille de stages etudiants Luxembourg; "
              "respecte robots.txt)")
TIMEOUT = (10, 30)
PAGE_SIZE = 100
KEYWORDS = ("Luxembourg", "internship Luxembourg", "internship France")
PAUSE = 1.0



FR = re.compile(r"\bFrance\b|\bParis\b|La D[ée]fense|Puteaux|Courbevoie|Nanterre|Neuilly|Levallois|Boulogne-Billancourt|Issy-les-Moulineaux|Montrouge|Saint-Denis|Lyon|Marseille|Lille|Bordeaux|Toulouse|Nantes|Strasbourg|Rennes|Nice\b|Montpellier|Grenoble|Rueil|V[ée]lizy", re.I)


OUTAGE_MSG = "JPMorgan : page Unplanned Outage servie aux robots depuis le 12/12 (pod Oracle, rien n'est contourne)"


def _is_outage(resp) -> bool:
    """Page « Unplanned Outage » d'Oracle Fusion (302 sans Location, x-oracle-rats-data: unplanned-outage)."""
    hdr = str(resp.headers.get("x-oracle-rats-data", "")).lower()
    body = (getattr(resp, "text", "") or "")[:2000]
    return "unplanned-outage" in hdr or "<title>Unplanned Outage</title>" in body


def _check_robots(session: requests.Session) -> None:
    try:
        resp = session.get(f"https://{HOST}/robots.txt", timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"JPMorgan: robots.txt injoignable: {exc}") from exc
    if _is_outage(resp):
        raise RuntimeError(OUTAGE_MSG)
    if 400 <= resp.status_code < 500:
        return
    if resp.status_code != 200:
        raise RuntimeError(f"JPMorgan: robots.txt HTTP {resp.status_code}, on s'abstient")
    path, rules, in_star = urlsplit(API).path, [], False
    for raw in resp.text.splitlines():
        field, _, value = raw.split("#", 1)[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            in_star = value == "*"
        elif in_star and field in ("allow", "disallow") and value:
            rules.append((field == "allow", value))
    hits = [(len(p), allow) for allow, p in rules
            if re.match(re.escape(p.rstrip("$")).replace(r"\*", ".*") + ("$" if p.endswith("$") else ""), path)]
    if hits and not max(hits)[1]:
        raise RuntimeError(f"JPMorgan: robots.txt interdit {path}")


def _search(session: requests.Session, keyword: str) -> list[dict]:
    url = (f"{API}?onlyData=true&expand=requisitionList"
           f"&finder=findReqs;siteNumber={SITE},keyword={quote(keyword)},"
           f"limit={PAGE_SIZE},offset=0,sortBy=POSTING_DATES_DESC")
    try:
        resp = session.get(url, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"JPMorgan: requete echouee: {exc}") from exc
    if resp.status_code != 200:
        raise RuntimeError(f"JPMorgan HTTP {resp.status_code}")
    try:
        item = resp.json()["items"][0]
        reqs, total = item["requisitionList"], item["TotalJobsCount"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"JPMorgan schema inattendu: {exc}") from exc
    if not isinstance(reqs, list) or not isinstance(total, int):
        raise RuntimeError("JPMorgan schema inattendu")
    if total > PAGE_SIZE:
        raise RuntimeError(f"JPMorgan: {total} resultats > {PAGE_SIZE} (pagination requise)")
    if len(reqs) != total:
        raise RuntimeError(f"JPMorgan: recu {len(reqs)} offres pour total={total}")
    return reqs


def _is_stage(title: str, description: str) -> bool:
    return keep_internship(title)


def fetch_jpmorgan() -> list[dict]:
    """Stages Luxembourg (intern/internship/stage/traineeship ; trainee seul avec 2e signal)."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json",
                            "ora-irc-vanity-domain": "Y"})
    found: dict[str, dict] = {}
    try:
        _check_robots(session)
        total_seen = 0
        for i, kw in enumerate(KEYWORDS):
            if i:
                time.sleep(PAUSE)
            reqs = _search(session, kw)
            total_seen += len(reqs)
            for req in reqs:
                title = str(req.get("Title") or "").strip()
                req_id = str(req.get("Id") or "").strip()
                loc = str(req.get("PrimaryLocation") or "").strip()
                if not title or not req_id:
                    raise RuntimeError(f"JPMorgan offre incomplete: {str(req)[:200]}")
                cc = str(req.get("PrimaryLocationCountry") or "")
                is_lu = cc in ("LU", "FR") or is_luxembourg(loc) or bool(FR.search(loc))  # FR : filtre métier global
                if is_lu and _is_stage(title, str(req.get("ShortDescriptionStr") or "")):
                    found[req_id] = {"id": req_id, "title": title, "location": loc or "Luxembourg",
                                     "country": cc, "url": PUBLIC + req_id}
        if total_seen == 0:
            raise RuntimeError("JPMorgan: 0 offre au total (anomalie)")
    finally:
        session.close()
    return list(found.values())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_jpmorgan():
        print(job)
