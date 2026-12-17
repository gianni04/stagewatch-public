"""Veille stages Capgemini / Sogeti Luxembourg via l'API JSON du site carrieres (cg-jobstream-api.azurewebsites.net).

GET /api/job-search?page=N&size=50&country_code=en-lu -> {count, data[]} (id, title, location, contract_type,
experience_level, apply_job_url, wp_url). robots.txt (lu le 2026-11-13) : hote API = 404 (aucune restriction) ;
www.capgemini.com : Allow /. Stage = titre de stage OU contract_type / experience_level de stage (titre prefixe
« Stage - » pour passer is_internship()). Requetes par passage : 1 (pages de 50, borne MAX_PAGES, pause 1 s).
"""

from __future__ import annotations

import os
import re
import sys
import time

import requests
from internship_filter import is_internship, not_internship  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402

API = "https://cg-jobstream-api.azurewebsites.net/api/job-search"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
SIZE = 50
MAX_PAGES = 6


def fetch_capgemini() -> list[dict]:
    rows, count = [], None
    for page in range(1, MAX_PAGES + 1):
        if page > 1:
            time.sleep(1)
        r = requests.get(API, params={"page": page, "size": SIZE, "country_code": "en-lu"},
                         headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        r.raise_for_status()
        j = r.json()
        if not isinstance(j, dict) or not isinstance(j.get("data"), list) or not isinstance(j.get("count"), int):
            raise RuntimeError("Capgemini: réponse sans count/data (structure changée ?)")
        count = j["count"]
        rows += j["data"]
        if not j["data"] or len(rows) >= count:
            break
    if len(rows) < count:
        raise RuntimeError(f"Capgemini: {len(rows)} offres lues sur {count} annoncées (pagination > {MAX_PAGES} pages ?)")
    out = []
    for d in rows:
        if not (d.get("id") and d.get("title")):
            raise RuntimeError("Capgemini: offre sans id/title (structure changée ?)")
        title = re.sub(r"\s+", " ", d["title"]).strip()
        kind = f"{d.get('contract_type') or ''} {d.get('experience_level') or ''}"
        if not (is_internship(title) or is_internship(kind)) or not_internship(title) or not_internship(kind):
            continue
        raw = (d.get("location") or "").strip()
        if raw and not is_luxembourg(raw):
            continue
        loc = f"{raw}, Luxembourg" if raw else "Luxembourg"
        if not is_internship(title):
            title = "Stage - " + title
        out.append({"id": str(d["id"]), "title": title, "location": loc,
                    "url": d.get("apply_job_url") or d.get("wp_url") or "https://www.capgemini.com/lu-en/careers/"})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_capgemini():
        print(job)
