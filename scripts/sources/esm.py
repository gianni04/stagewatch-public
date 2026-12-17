"""Veille stages ESM (Luxembourg) via l'API Oracle HCM CE du site CX.

Autorise par robots.txt : ebuz.fa.em2.oraclecloud.com/robots.txt renvoie 404 (RFC 9309 :
4xx = pas de restriction), et le endpoint hcmRestApi/.../recruitingCEJobRequisitions n'est
pas interdit. Traineeships = stages (gardes). 2 requetes par passage (robots + liste).
"""

from __future__ import annotations

import re
import sys
from urllib.parse import urlsplit

import requests
from internship_filter import keep_internship  # noqa: E402

HOST = "ebuz.fa.em2.oraclecloud.com"
SITE = "CX"
API = f"https://{HOST}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
PUBLIC = f"https://{HOST}/hcmUI/CandidateExperience/en/sites/{SITE}/job/"  # format lu par cover_letter
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
PAGE_SIZE = 200  # une seule page suffit (liste courte) ; total > page = anomalie



def _check_robots(session: requests.Session) -> None:
    """RFC 9309 : 4xx = pas de restriction ; 5xx ou reponse non lisible = on s'abstient."""
    try:
        resp = session.get(f"https://{HOST}/robots.txt", timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"ESM: robots.txt injoignable: {exc}") from exc
    if 400 <= resp.status_code < 500:
        return
    if resp.status_code != 200:
        raise RuntimeError(f"ESM: robots.txt HTTP {resp.status_code}, on s'abstient")
    path, rules, in_star = urlsplit(API).path, [], False
    for raw in resp.text.splitlines():
        field, _, value = raw.split("#", 1)[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            in_star = value == "*"
        elif in_star and field in ("allow", "disallow") and value:
            rules.append((field == "allow", value))
    # Plus longue regle gagne, Allow a egalite.
    hits = [(len(p), allow) for allow, p in rules
            if re.match(re.escape(p.rstrip("$")).replace(r"\*", ".*") + ("$" if p.endswith("$") else ""), path)]
    if hits and not max(hits)[1]:
        raise RuntimeError(f"ESM: robots.txt interdit {path}")


def _requisitions(session: requests.Session) -> list[dict]:
    url = (f"{API}?onlyData=true&expand=requisitionList"
           f"&finder=findReqs;siteNumber={SITE},facetsList=LOCATIONS,"
           f"limit={PAGE_SIZE},offset=0,sortBy=POSTING_DATES_DESC")
    try:
        resp = session.get(url, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"ESM: requete echouee: {exc}") from exc
    if resp.status_code != 200:
        raise RuntimeError(f"ESM HTTP {resp.status_code}")
    try:
        item = resp.json()["items"][0]
        reqs, total = item["requisitionList"], item["TotalJobsCount"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"ESM schema inattendu: {exc}") from exc
    if not isinstance(reqs, list) or not isinstance(total, int):
        raise RuntimeError("ESM schema inattendu")
    if not total or len(reqs) != total:
        raise RuntimeError(f"ESM: recu {len(reqs)} offres pour total={total} (0 = anomalie)")
    return reqs


LU = re.compile(r"Luxembourg|Kirchberg|Munsbach|Leudelange|Belval|\bEsch\b|Strassen|Bertrange|Howald|Senningerberg|Findel|Windhof|Bettembourg|Gasperich|Contern|Mamer|Capellen|\bLUX?\b", re.I)


def _is_stage(title: str, description: str) -> bool:
    return keep_internship(title)


def fetch_esm() -> list[dict]:
    """Stages Luxembourg (intern/stage/traineeship ; trainee seul avec 2e signal)."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json",
                            "ora-irc-vanity-domain": "Y"})
    try:
        _check_robots(session)
        reqs = _requisitions(session)
    finally:
        session.close()
    if not any(r.get("PrimaryLocation") or r.get("PrimaryLocationCountry") for r in reqs):
        raise RuntimeError("ESM: aucun lieu dans les offres (champ renommé ?)")
    stages = []
    for req in reqs:
        title = str(req.get("Title") or "").strip()
        req_id = str(req.get("Id") or "").strip()
        loc = str(req.get("PrimaryLocation") or "").strip()
        if not title or not req_id:
            raise RuntimeError(f"ESM offre incomplete: {str(req)[:200]}")
        is_lu = str(req.get("PrimaryLocationCountry") or "") == "LU" or bool(LU.search(loc))
        if is_lu and _is_stage(title, str(req.get("ShortDescriptionStr") or "")):
            stages.append({"id": req_id, "title": title, "location": loc or "Luxembourg",
                           "url": PUBLIC + req_id})
    return stages


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_esm():
        print(job)
