"""Veille stages UBP (Union Bancaire Privee) Luxembourg via l'API Oracle HCM CE du site CX_1.

iaadtu.fa.ocs.oraclecloud.eu/robots.txt renvoie 404 (RFC 9309 : 4xx = pas de restriction).
La liste monde (~57 offres, 2 pages de 50) est lue en entier puis filtree cote client sur
PrimaryLocationCountry == LU (ou lieu reconnu par scope.is_luxembourg si le pays manque).
Stage = \\bintern\\b strict dans le titre : "Internal Auditor" ne passe pas.
"""

from __future__ import annotations

import os
import re
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

HOST = "iaadtu.fa.ocs.oraclecloud.eu"
SITE = "CX_1"
API = f"https://{HOST}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
PUBLIC = f"https://{HOST}/hcmUI/CandidateExperience/en/sites/{SITE}/job/"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
PAGE = 50
MAX_PAGES = 10


def fetch_ubp() -> list[dict]:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    robots = s.get(f"https://{HOST}/robots.txt", timeout=TIMEOUT)
    if robots.status_code == 200 and re.search(r"(?im)^disallow:\s*/(hcmRestApi)?\s*$", robots.text):
        raise RuntimeError("UBP: robots.txt interdit l'API")
    reqs, offset, total = [], 0, None
    for _ in range(MAX_PAGES):
        if total is not None and offset >= total:
            break
        time.sleep(1)
        finder = f"findReqs;siteNumber={SITE},facetsList=LOCATIONS,limit={PAGE},offset={offset},sortBy=POSTING_DATES_DESC"
        r = s.get(API, params={"onlyData": "true", "expand": "requisitionList", "finder": finder}, timeout=TIMEOUT)
        r.raise_for_status()
        try:
            item = r.json()["items"][0]
            total, rows = item["TotalJobsCount"], item["requisitionList"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"UBP: schema JSON inattendu a offset={offset}") from exc
        if not isinstance(total, int) or not isinstance(rows, list):
            raise RuntimeError("UBP: schema JSON inattendu (total/liste)")
        if not rows and offset < total:
            raise RuntimeError(f"UBP: page vide a offset={offset} alors que total={total}")
        reqs += rows
        offset += PAGE
    else:
        raise RuntimeError(f"UBP: MAX_PAGES={MAX_PAGES} atteint sans fin de liste")
    if not reqs:
        raise RuntimeError("UBP: 0 offre au total (anomalie)")
    if not all(isinstance(x, dict) and "Id" in x and "Title" in x for x in reqs):
        raise RuntimeError("UBP: offres sans Id/Title (champ renomme ?)")
    if not any(x.get("PrimaryLocationCountry") for x in reqs):
        raise RuntimeError("UBP: aucun pays dans les offres (champ renomme ?)")
    out = []
    for x in reqs:
        title, loc = str(x["Title"]).strip(), str(x.get("PrimaryLocation") or "")
        country = str(x.get("PrimaryLocationCountry") or "")
        if not (country == "LU" or (not country and is_luxembourg(loc))):
            continue
        if keep_internship(title):
            out.append({"id": str(x["Id"]), "title": title, "location": loc or "Luxembourg",
                        "country": country, "url": PUBLIC + str(x["Id"])})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_ubp():
        print(job)
