"""Veille stages Vodafone Procurement Company (Luxembourg) : Eightfold, jobs.vodafone.com/api/pcsx/search.

robots.txt : Disallow / mais Allow /careers et /api/pcsx (la plus longue regle gagne) : l'API est autorisee.
La recherche par lieu est floue (renvoie aussi des offres allemandes) : filtre LU cote client
(scope.is_luxembourg sur location/locations, ou standardizedLocations finissant par ", LU").
Pagination par start jusqu'a count. Leve si data.positions / data.count absents.
"""
from __future__ import annotations

import os
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

BASE = "https://jobs.vodafone.com"
API = BASE + "/api/pcsx/search"
HEADERS = {"User-Agent": "StageWatch/1.0 (personal internship watch; robots-aware)", "Accept": "application/json"}
TIMEOUT = (10, 30)
MAX_PAGES = 5


def _get(start: int) -> dict:
    r = requests.get(API, params={"domain": "vodafone.com", "location": "Luxembourg", "start": start},
                     headers=HEADERS, timeout=TIMEOUT)
    r.raise_for_status()
    try:
        d = r.json()["data"]
        pos, count = d["positions"], d["count"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Vodafone: schema JSON inattendu (data.positions/count absents)") from exc
    if not isinstance(pos, list) or not isinstance(count, int):
        raise RuntimeError("Vodafone: positions/count de type inattendu")
    return d


def _is_lu(x: dict) -> bool:
    locs = [str(x.get("location") or "")] + [str(v) for v in (x.get("locations") or [])]
    std = [str(v) for v in (x.get("standardizedLocations") or [])]
    return any(v.rstrip().upper().endswith(", LU") for v in std) or any(is_luxembourg(v) for v in locs)


def fetch_vodafone() -> list[dict]:
    rows, start = [], 0
    for page in range(MAX_PAGES):
        if page:
            time.sleep(1)
        d = _get(start)
        rows += d["positions"]
        start += len(d["positions"])
        if not d["positions"] or start >= d["count"]:
            break
    else:
        raise RuntimeError(f"Vodafone: pagination non terminee apres {MAX_PAGES} pages")
    if not all(isinstance(x, dict) and "name" in x and "id" in x for x in rows):
        raise RuntimeError("Vodafone: positions sans id/name (champ renomme ?)")
    if rows and not any(x.get("location") or x.get("locations") for x in rows):
        raise RuntimeError("Vodafone: aucun lieu dans les offres (champ renomme ?)")
    out = []
    for x in rows:
        title = str(x.get("name") or "").strip()
        if not _is_lu(x) or not keep_internship(title):
            continue
        locs = x.get("locations") or []
        loc = str(x.get("location") or (", ".join(locs) if isinstance(locs, list) else locs))
        path = x.get("positionUrl") or f"/careers/job/{x['id']}"
        out.append({"id": str(x.get("displayJobId") or x["id"]), "title": title,
                    "location": loc or "Luxembourg", "url": BASE + path})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_vodafone():
        print(job)
