"""Veille stages eFinancialCareers (agrégateur finance) : Luxembourg, séniorité Stagiaire / Jeune diplômé, 7 derniers jours.

Page : https://www.efinancialcareers.fr/jobs/in-luxembourg?filters.seniority=INTERN_GRADUATE&filters.postedDate=SEVEN[&page=N].
Rendue serveur (Angular) : les résultats sont dans <script id="ng-state"> (clé ".../v1/efc/jobs/search?...", body.data,
15 offres par page, body.meta.pageCount). On lit cette page autorisée ; l'API JSON n'est PAS appelée directement
(robots.txt de www interdit /v1 et /search).
robots.txt www (2026-12-08) : /jobs/in-luxembourg autorisé ; « Crawl-delay: 10 » (non géré par http_util) -> 10 s entre 2 pages.
Id = jobId ; la séniorité inclut des non-stages (Duales Studium...) : is_internship(titre) ; positionType non fiable (« CDI »
pour des stagiaires). Rayon 40 km autour de Luxembourg : on garde jobLocation.country == Luxembourg.
Une même offre peut exister sous 2 jobId : dédoublonnage (entreprise, titre) dans la source.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from internship_filter import is_internship  # noqa: E402

BASE = "https://www.efinancialcareers.fr"
URL = BASE + "/jobs/in-luxembourg"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
CRAWL_DELAY = 10  # s (robots.txt)
MAX_PAGES = 3  # 45 offres ; la fenêtre de 7 jours en contient ~12 (2026-12-15) ; sans filtre de date : 81 offres / 6 pages
log = logging.getLogger("efinancialcareers")
STATE_RE = re.compile(r'<script id="ng-state" type="application/json">(.*?)</script>', re.S)


def parse_page(html: str) -> tuple[list[dict], int]:
    """(offres brutes de la page, nombre de pages). Lève si l'état Angular ou la réponse de recherche manque."""
    m = STATE_RE.search(html)
    if not m:
        raise RuntimeError("eFinancialCareers: <script id=\"ng-state\"> absent (structure changée ?)")
    try:
        state = json.loads(m.group(1))
    except ValueError as e:
        raise RuntimeError(f"eFinancialCareers: ng-state illisible ({e})") from e
    hits = [v for k, v in state.items() if "/v1/efc/jobs/search" in k and isinstance(v, dict)]
    body = hits[0].get("body") if hits else None
    if not isinstance(body, dict) or not isinstance(body.get("data"), list) or not isinstance(body.get("meta"), dict):
        raise RuntimeError("eFinancialCareers: réponse de recherche absente de ng-state (structure changée ?)")
    return body["data"], int(body["meta"].get("pageCount") or 1)


def to_jobs(raw: list[dict]) -> list[dict]:
    out, seen = [], set()
    for j in raw:
        title = " ".join(str(j.get("title") or "").split())
        loc = j.get("jobLocation") or {}
        if not (j.get("jobId") and title and j.get("detailsPageUrl")):
            raise RuntimeError("eFinancialCareers: offre sans jobId/title/detailsPageUrl (structure changée ?)")
        if (loc.get("country") or "").lower() != "luxembourg" or not is_internship(title):
            continue
        company = " ".join(str(j.get("companyName") or "").split())
        key = (company.lower(), title.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append({"id": str(j["jobId"]), "title": title, "location": loc.get("displayName") or "Luxembourg",
                    "url": BASE + j["detailsPageUrl"], "entity": company})
    return out


def fetch_efinancialcareers() -> list[dict]:
    raw, page, pages = [], 1, 1
    while page <= min(pages, MAX_PAGES):
        params = {"filters.seniority": "INTERN_GRADUATE", "filters.postedDate": "SEVEN"}
        if page > 1:
            params["page"] = page
        r = requests.get(URL, params=params, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        r.raise_for_status()
        r.encoding = "utf-8"
        data, pages = parse_page(r.text)
        raw += data
        page += 1
        if page <= min(pages, MAX_PAGES):
            time.sleep(CRAWL_DELAY)
    if pages > MAX_PAGES:
        log.warning("eFinancialCareers : %d pages sur 7 jours, seules les %d premières sont lues", pages, MAX_PAGES)
    return to_jobs(raw)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    import http_util
    http_util.install()
    for job in fetch_efinancialcareers():
        print(job)
