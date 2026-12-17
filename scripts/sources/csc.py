"""Veille stages CSC (ex-Intertrust) Luxembourg via l'API Oracle HCM CE du site CX_1001.

hczw.fa.us2.oraclecloud.com/robots.txt renvoie 404 (RFC 9309 : 4xx = pas de restriction).
La facette Luxembourg laisse passer NL/GB : on filtre PrimaryLocationCountry in (LU, FR) cote client (France : filtre metier dans banks_scanner).
~200 offres monde, 4 pages de 50 par passage.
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

HOST = "hczw.fa.us2.oraclecloud.com"
SITE = "CX_1001"
API = f"https://{HOST}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
PUBLIC = f"https://{HOST}/hcmUI/CandidateExperience/en/sites/{SITE}/job/"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)


FR = re.compile(r"\bFrance\b|\bParis\b|La D[ée]fense|Puteaux|Courbevoie|Nanterre|Neuilly|Levallois|Boulogne-Billancourt|Issy-les-Moulineaux|Montrouge|Saint-Denis|Lyon|Marseille|Lille|Bordeaux|Toulouse|Nantes|Strasbourg|Rennes|Nice\b|Montpellier|Grenoble|Rueil|V[ée]lizy", re.I)


def fetch_csc() -> list[dict]:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    robots = s.get(f"https://{HOST}/robots.txt", timeout=TIMEOUT)
    if robots.status_code == 200 and re.search(r"(?im)^disallow:\s*/(hcmRestApi)?\s*$", robots.text):
        raise RuntimeError("CSC: robots.txt interdit l'API")
    reqs, offset, total = [], 0, None
    while total is None or offset < total:
        finder = f"findReqs;siteNumber={SITE},facetsList=LOCATIONS,limit=50,offset={offset},sortBy=POSTING_DATES_DESC"
        if offset:
            time.sleep(1)
        r = s.get(API, params={"onlyData": "true", "expand": "requisitionList", "finder": finder}, timeout=TIMEOUT)
        r.raise_for_status()
        try:
            item = r.json()["items"][0]
            total, rows = item["TotalJobsCount"], item["requisitionList"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"CSC: schéma JSON inattendu à offset={offset}") from exc
        if not isinstance(total, int) or not isinstance(rows, list):
            raise RuntimeError("CSC: schéma JSON inattendu (total/liste)")
        if not rows and offset < total:
            raise RuntimeError(f"CSC: page vide à offset={offset} alors que total={total}")
        reqs += rows
        offset += 50
    if not reqs:
        raise RuntimeError("CSC: 0 offre au total (anomalie)")
    if not any(x.get("PrimaryLocationCountry") for x in reqs):
        raise RuntimeError("CSC: aucun pays dans les offres (champ renommé ?)")
    return [{"id": str(x["Id"]), "title": x["Title"].strip(), "location": x.get("PrimaryLocation") or "Luxembourg",
             "country": x.get("PrimaryLocationCountry") or "", "url": PUBLIC + str(x["Id"])}
            for x in reqs if (x.get("PrimaryLocationCountry") in ("LU", "FR") or FR.search(x.get("PrimaryLocation") or "")
                              or (not x.get("PrimaryLocationCountry") and is_luxembourg(x.get("PrimaryLocation") or "")))
            and keep_internship(x.get("Title") or "")]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_csc():
        print(job)
