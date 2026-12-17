"""Veille stages Wellington Management (Luxembourg) via l'API CXS Workday.

Hote wellington.wd5.myworkdayjobs.com, tenant wellington, site(s) External.
robots.txt : Allow sur le(s) site(s), Disallow /refreshFacet/ seulement (non utilise ici).
Requete searchText "Luxembourg" puis filtre cote client sur locationsText
(offres "N Locations" : retenues seulement si titre ou externalPath nomme Luxembourg).

fetch_wellington() -> list[dict] avec les cles id, title, location, url.
Leve RuntimeError si la structure change (jamais de [] silencieux sur structure cassee).
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from urllib.robotparser import RobotFileParser

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

HOST = "wellington.wd5.myworkdayjobs.com"
TENANT = "wellington"
SITES = ["External"]
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
PAGE_SIZE = 20
MAX_PAGES = 50
SEARCH = "Luxembourg"

MULTI_LOC_RE = re.compile(r"^\s*\d+\s+locations?\s*$", re.I)
BULLET_ID_RE = re.compile(r"(?:JR|R)-?\d+")
PATH_ID_RE = re.compile(r"_((?:JR|R)-?\d+)(?:-\d+)?$")


def _check_robots(session: requests.Session) -> None:
    """Un GET robots.txt ; 4xx = pas de restriction, 5xx/reseau = on s'abstient."""
    try:
        resp = session.get(f"https://{HOST}/robots.txt", headers={"Accept": "*/*"}, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"robots.txt injoignable, on s'abstient: {exc}") from exc
    if 400 <= resp.status_code < 500:
        return
    if resp.status_code != 200:
        raise RuntimeError(f"robots.txt HTTP {resp.status_code}, on s'abstient")
    rp = RobotFileParser()
    rp.parse(resp.text.splitlines())
    for site in SITES:
        for path in (f"/wday/cxs/{TENANT}/{site}/jobs", f"/{site}/"):
            if not rp.can_fetch("StageWatch", f"https://{HOST}{path}"):
                raise RuntimeError(f"BLOQUE: robots.txt interdit {path}")


def _post(session: requests.Session, site: str, offset: int) -> dict:
    url = f"https://{HOST}/wday/cxs/{TENANT}/{site}/jobs"
    body = {"appliedFacets": {}, "limit": PAGE_SIZE, "offset": offset, "searchText": SEARCH}
    try:
        resp = session.post(url, json=body, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"requete Workday echouee ({site}, offset={offset}): {exc}") from exc
    if resp.status_code != 200:
        raise RuntimeError(f"Workday HTTP {resp.status_code} ({site}, offset={offset})")
    try:
        data = resp.json()
    except ValueError as exc:
        raise RuntimeError(f"JSON Workday invalide ({site})") from exc
    if not isinstance(data, dict) or not isinstance(data.get("jobPostings"), list) or not isinstance(data.get("total"), int):
        raise RuntimeError(f"schema Workday inattendu ({site})")
    return data


def _req_id(posting: dict, path: str) -> str:
    for b in posting.get("bulletFields") or []:
        if isinstance(b, str) and BULLET_ID_RE.fullmatch(b):
            return b
    m = PATH_ID_RE.search(path)
    if not m:
        raise RuntimeError(f"identifiant de requisition introuvable: {path!r}")
    return m.group(1)


def _site_postings(session: requests.Session, site: str) -> list[dict]:
    raw: list[dict] = []
    total: int | None = None
    offset = 0
    for _ in range(MAX_PAGES):
        data = _post(session, site, offset)
        if total is None:
            total = data["total"]
        page = data["jobPostings"]
        if not page:
            break
        raw.extend(page)
        offset += len(page)
        if offset >= total:
            break
        time.sleep(1)
    else:
        raise RuntimeError(f"MAX_PAGES atteint sans fin de liste ({site})")
    if len(raw) != total:
        raise RuntimeError(f"recu {len(raw)} offres pour total={total} ({site})")
    out = []
    for p in raw:
        title, path, loc = p.get("title"), p.get("externalPath"), p.get("locationsText")
        if not all(isinstance(x, str) and x.strip() for x in (title, path, loc)) or not path.startswith("/"):
            raise RuntimeError(f"offre Workday incomplete: {str(p)[:200]}")
        out.append({"title": title.strip(), "path": path, "loc": loc.strip(), "id": _req_id(p, path), "site": site})
    return out


def _is_lu(p: dict) -> bool:
    if is_luxembourg(p["loc"]):
        return True
    return bool(MULTI_LOC_RE.match(p["loc"])) and is_luxembourg(p["title"] + " " + p["path"].replace("-", " ").replace("/", " "))


def fetch_wellington() -> list[dict]:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        _check_robots(session)
        time.sleep(1)
        postings: list[dict] = []
        for i, site in enumerate(SITES):
            if i:
                time.sleep(1)
            postings.extend(_site_postings(session, site))
    finally:
        session.close()
    seen: dict[str, dict] = {}
    for p in postings:
        if p["id"] in seen or not _is_lu(p):
            continue
        if keep_internship(p["title"]):
            seen[p["id"]] = {
                "id": p["id"],
                "title": p["title"],
                "location": p["loc"] if is_luxembourg(p["loc"]) else p["loc"] + ", Luxembourg",
                "url": f"https://{HOST}/{p['site']}{p['path']}",
            }
    return list(seen.values())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_wellington():
        print(job)
