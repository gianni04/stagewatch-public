"""Veille stages Fidelity International (Luxembourg) via l'API CXS Workday (tenant fil, site 001).

Voie : careers.fidelityinternational.com (robots.txt du 2026-10-29 : "User-agent: *" / "Disallow:" vide = tout autorise)
renvoie vers fil.wd3.myworkdayjobs.com. robots.txt de cet hote (2026-10-29) : "Allow: /001/", "Allow: /fidelitycanada/",
seul "Disallow: /refreshFacet/" ; l'endpoint /wday/cxs/fil/001/jobs n'est pas interdit. Lecture seule, sans login.
Requetes par passage : 1 sonde + 1 page de 20 par tranche (facette pays Luxembourg) => 2 a ~4 requetes, pause 1 s.
"""
from __future__ import annotations

import re
import sys
import time

import requests
from internship_filter import keep_internship  # noqa: E402

HOST = "fil.wd3.myworkdayjobs.com"
TENANT = "fil"
SITE = "001"
API_URL = f"https://{HOST}/wday/cxs/{TENANT}/{SITE}/jobs"
PUBLIC_BASE = f"https://{HOST}/en-US/{SITE}"
UA = {
    "User-Agent": "Mozilla/5.0 (compatible; StageWatch/1.0; veille de stages etudiants Luxembourg; respecte robots.txt)",
    "Accept": "application/json",
}
PAGE_SIZE = 20
MAX_PAGES = 6
PAUSE = 1.0


def _post(session: requests.Session, applied: dict, offset: int, limit: int) -> dict:
    body = {"appliedFacets": applied, "limit": limit, "offset": offset, "searchText": ""}
    r = session.post(API_URL, json=body, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"Fidelity Workday HTTP {r.status_code} (offset={offset})")
    data = r.json()
    if not isinstance(data.get("jobPostings"), list) or not isinstance(data.get("total"), int):
        raise RuntimeError("Fidelity: schema Workday inattendu")
    return data


def _lu_facet(data: dict) -> str | None:
    """Id de la facette pays Luxembourg ; None si la facette pays est lisible (>= 3 pays) mais sans Luxembourg
    (aucune offre LU : constate le 2026-12-07, 58 offres dans 11 pays). Leve si la facette pays est absente."""
    countries = 0
    for facet in data.get("facets") or []:
        if facet.get("facetParameter") != "locationMainGroup":
            continue
        for group in facet.get("values") or []:
            if group.get("facetParameter") != "locationCountry":
                continue
            for value in group.get("values") or []:
                countries += 1
                if value.get("descriptor") == "Luxembourg" and isinstance(value.get("id"), str):
                    return value["id"]
    if countries >= 3:
        return None
    raise RuntimeError("Fidelity: facette pays Luxembourg introuvable (structure changee ?)")


def _is_stage(title: str) -> bool:
    return keep_internship(title)


def fetch_fidelity() -> list:
    session = requests.Session()
    session.headers.update(UA)
    probe = _post(session, {}, 0, 1)
    if probe["total"] == 0:
        raise RuntimeError("Fidelity: liste Workday globale vide (anomalie)")
    lu_id = _lu_facet(probe)
    if lu_id is None:
        return []
    time.sleep(PAUSE)
    offers, total, offset = {}, None, 0
    for _ in range(MAX_PAGES):
        data = _post(session, {"locationCountry": [lu_id]}, offset, PAGE_SIZE)
        total = data["total"] if total is None else total
        page = data["jobPostings"]
        if not page:
            break
        for p in page:
            path, title = p.get("externalPath"), p.get("title")
            if not (isinstance(path, str) and path.startswith("/") and isinstance(title, str)):
                raise RuntimeError(f"Fidelity: offre incomplete: {str(p)[:200]}")
            bullets = [b for b in p.get("bulletFields") or [] if isinstance(b, str)]
            req = next((b.split()[0] for b in bullets if re.match(r"J\d+\b", b)), None)
            if req is None:  # repli : suffixe _J123 du path, puis path
                m = re.search(r"_(J\d+)(?:-\d+)?$", path)
                req = m.group(1) if m else path
            loc = p.get("locationsText") or (bullets[0] if bullets else "Luxembourg")
            offers[req] = {"id": req, "title": title.strip(), "location": str(loc).strip(), "url": PUBLIC_BASE + path}
        offset += len(page)
        if offset >= total:
            break
        time.sleep(PAUSE)
    else:
        raise RuntimeError(f"Fidelity: MAX_PAGES={MAX_PAGES} atteint sans fin de liste")
    if total is None or len(offers) != total:
        raise RuntimeError(f"Fidelity: {len(offers)} offres recues pour total={total}")
    return [o for o in offers.values() if _is_stage(o["title"])]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    res = fetch_fidelity()
    print(len(res), "stage(s) LU")
    for j in res:
        print(j)
