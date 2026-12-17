"""Veille stages Lazard via l'API Oracle HCM CE du site LazardStudentCareers.

icbpjb.fa.ocs.oraclecloud.com/robots.txt renvoie 404 (RFC 9309 : 4xx = pas de restriction).
Le site LazardStudentCareers (~120 offres monde) liste aussi les postes du site CX_1 (« Careers », non étudiants,
sans aucun stage) : un seul site suffit. Filtre côté client : pays LU/FR (ou lieu), titre de stage ;
le filtre métier France est appliqué ensuite par banks_scanner (scope.in_scope).
Pagination bornée : pages de 50, au plus MAX_PAGES.
"""

from __future__ import annotations

import re
import sys
import time

import requests
from internship_filter import keep_internship  # noqa: E402

HOST = "icbpjb.fa.ocs.oraclecloud.com"
SITE = "LazardStudentCareers"
API = f"https://{HOST}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
PUBLIC = f"https://{HOST}/hcmUI/CandidateExperience/en/sites/{SITE}/job/"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
PAGE = 50
MAX_PAGES = 10
LOC_RE = re.compile(r"\bLuxembourg\b|\bFrance\b|\bParis\b|\bLyon\b|\bNantes\b|\bMarseille\b|\bLille\b|\bBordeaux\b|\bToulouse\b", re.I)


def fetch_lazard() -> list[dict]:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    robots = s.get(f"https://{HOST}/robots.txt", timeout=TIMEOUT)
    if robots.status_code == 200 and re.search(r"(?im)^disallow:\s*/(hcmRestApi)?\s*$", robots.text):
        raise RuntimeError("Lazard: robots.txt interdit l'API")
    reqs, offset, total = [], 0, None
    for _ in range(MAX_PAGES):
        if total is not None and offset >= total:
            break
        finder = f"findReqs;siteNumber={SITE},limit={PAGE},offset={offset},sortBy=POSTING_DATES_DESC"
        if offset:
            time.sleep(1)
        r = s.get(API, params={"onlyData": "true", "expand": "requisitionList", "finder": finder}, timeout=TIMEOUT)
        r.raise_for_status()
        try:
            item = r.json()["items"][0]
            total, rows = item["TotalJobsCount"], item["requisitionList"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Lazard: schéma JSON inattendu à offset={offset}") from exc
        if not isinstance(total, int) or not isinstance(rows, list):
            raise RuntimeError("Lazard: schéma JSON inattendu (total/liste)")
        if "SiteNumber" not in item:
            raise RuntimeError("Lazard: champ SiteNumber absent de la réponse (structure changée ?)")
        if item.get("SiteNumber") != SITE:
            raise RuntimeError(f"Lazard: site inattendu {item.get('SiteNumber')!r}")
        if not rows and offset < total:
            raise RuntimeError(f"Lazard: page vide à offset={offset} alors que total={total}")
        reqs += rows
        offset += PAGE
    else:
        if total is not None and offset < total:
            raise RuntimeError(f"Lazard: pagination non terminée après {MAX_PAGES} pages (total={total})")
    if not reqs:
        raise RuntimeError("Lazard: 0 offre au total (anomalie)")
    if not any(x.get("PrimaryLocationCountry") for x in reqs):
        raise RuntimeError("Lazard: aucun pays dans les offres (champ renommé ?)")
    return [{"id": str(x["Id"]), "title": x["Title"].strip(), "location": x.get("PrimaryLocation") or "Luxembourg",
             "country": x.get("PrimaryLocationCountry") or "", "url": PUBLIC + str(x["Id"])}
            for x in reqs if (x.get("PrimaryLocationCountry") in ("LU", "FR") or LOC_RE.search(x.get("PrimaryLocation") or ""))
            and keep_internship(x.get("Title") or "")]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_lazard():
        print(job)
