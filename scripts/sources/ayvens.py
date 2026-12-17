"""Veille stages Ayvens (ex-ALD, groupe SG) Luxembourg via l'API CXS Workday.

Hote ayvens.wd3.myworkdayjobs.com, tenant ayvens, site AyvensCareers. robots.txt : Allow /AyvensCareers/,
Disallow /SG-Ayvens/ et /refreshFacet/ (non utilises). La facette pays Luxembourg (locationCountry) est resolue
dynamiquement. Stage = titre de stage OU sous-type de travailleur "Intern" (facette workerSubType, requete
supplementaire) ; dans ce cas le titre est prefixe "Stage - " (comme sg.py).

fetch_ayvens() -> list[dict] avec les cles id, title, location, url. Leve RuntimeError si la structure change.
"""
from __future__ import annotations

import os
import re
import sys
import time

import requests
from internship_filter import keep_internship, is_internship  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402

HOST = "ayvens.wd3.myworkdayjobs.com"
API = f"https://{HOST}/wday/cxs/ayvens/AyvensCareers/jobs"
PUBLIC = f"https://{HOST}/AyvensCareers"
HEADERS = {"User-Agent": "StageWatch/1.0 (personal internship watch; robots-aware)", "Accept": "application/json"}
TIMEOUT = (10, 30)
PAGE_SIZE = 20
MAX_PAGES = 20
REQ_RE = re.compile(r"JR[-_]?\d+|R-?\d{3,}")


def _post(session: requests.Session, applied: dict, offset: int, limit: int) -> dict:
    body = {"appliedFacets": applied, "limit": limit, "offset": offset, "searchText": ""}
    r = session.post(API, json=body, timeout=TIMEOUT)
    if r.status_code != 200:
        raise RuntimeError(f"Ayvens HTTP {r.status_code} (offset={offset})")
    try:
        data = r.json()
    except ValueError as exc:
        raise RuntimeError("Ayvens: reponse non JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("jobPostings"), list) or not isinstance(data.get("total"), int):
        raise RuntimeError("Ayvens: schema Workday inattendu (structure changee ?)")
    return data


def _facet_values(data: dict, param: str) -> list[dict]:
    out, stack = [], list(data.get("facets") or [])
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        if node.get("facetParameter") == param:
            out += [v for v in node.get("values") or [] if isinstance(v, dict) and isinstance(v.get("id"), str)]
        stack.extend(v for v in node.get("values") or [] if isinstance(v, dict) and "values" in v)
    return out


def _all(session: requests.Session, applied: dict) -> list[dict]:
    out: list[dict] = []
    total = None
    for page in range(MAX_PAGES):
        if page:
            time.sleep(1)
        data = _post(session, applied, len(out), PAGE_SIZE)
        if total is None:
            total = data["total"]
        if not data["jobPostings"]:
            break
        out += data["jobPostings"]
        if len(out) >= total:
            break
    else:
        raise RuntimeError(f"Ayvens: MAX_PAGES={MAX_PAGES} atteint sans fin de liste")
    if len(out) < (total or 0):
        raise RuntimeError(f"Ayvens: {len(out)} offres lues sur {total} (pagination tronquee)")
    return out


def _item(p: dict) -> tuple[str, str, str, str]:
    title, path, loc = p.get("title"), p.get("externalPath"), p.get("locationsText")
    if not (isinstance(title, str) and title.strip() and isinstance(path, str) and path.startswith("/")):
        raise RuntimeError(f"Ayvens: offre incomplete {str(p)[:150]}")
    req = next((b for b in p.get("bulletFields") or [] if isinstance(b, str) and REQ_RE.fullmatch(b)), None)
    if req is None:
        m = re.search(r"_(JR[-_]?\d+|R-?\d+)(?:-\d+)?$", path)
        if m is None:
            raise RuntimeError(f"Ayvens: identifiant de requisition introuvable pour {path!r}")
        req = m.group(1)
    return req, " ".join(title.split()), (loc or "").strip(), path


def fetch_ayvens() -> list[dict]:
    session = requests.Session()
    session.headers.update(HEADERS)
    try:
        probe = _post(session, {}, 0, 1)
        lu = [v for v in _facet_values(probe, "locationCountry") if v.get("descriptor") == "Luxembourg"]
        if not lu:
            raise RuntimeError("Ayvens: facette pays Luxembourg introuvable (structure changee ?)")
        applied = {"locationCountry": [lu[0]["id"]]}
        time.sleep(1)
        postings = _all(session, applied)
        interns = [v["id"] for v in _facet_values(probe, "workerSubType") if re.search(r"\bintern", str(v.get("descriptor")), re.I)]
        intern_paths: set[str] = set()
        if interns:
            time.sleep(1)
            intern_paths = {p.get("externalPath") for p in _all(session, {**applied, "workerSubType": interns})}
    finally:
        session.close()
    out, seen = [], set()
    for p in postings:
        oid, title, loc, path = _item(p)
        if oid in seen or (loc and not is_luxembourg(loc)):
            continue
        by_type = path in intern_paths
        if not (by_type or keep_internship(title)):  # by_type : filtre serveur « type de contrat = stage »
            continue
        seen.add(oid)
        if not is_internship(title):
            title = f"Stage - {title}"
        out.append({"id": oid, "title": title, "location": loc or "Luxembourg", "url": PUBLIC + path})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for j in fetch_ayvens():
        print(j)
