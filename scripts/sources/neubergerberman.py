"""Veille stages Neuberger Berman (Luxembourg) via l'API CXS Workday (nb.wd1.myworkdayjobs.com / site NBCareers).

robots.txt lu a chaque passage (RFC 9309) : Allow /NBCareers/, seul Disallow /refreshFacet/.
Requetes par passage : robots + 1 sonde (facettes) + 1 page filtree Luxembourg, pause 1 s.
Retourne uniquement les stages LU ; leve RuntimeError si la structure change.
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

HOST = "nb.wd1.myworkdayjobs.com"
TENANT = "nb"
SITE = "NBCareers"
API_URL = f"https://{HOST}/wday/cxs/{TENANT}/{SITE}/jobs"
PUBLIC_BASE = f"https://{HOST}/{SITE}"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
PAGE_SIZE = 20
MAX_PAGES = 20
REQ_RE = re.compile(r"_([A-Za-z]*\d{3,})(?:-\d+)?$")


def _robots_ok(session: requests.Session) -> None:
    try:
        r = session.get(f"https://{HOST}/robots.txt", timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"Neuberger Berman: robots.txt injoignable: {exc}") from exc
    if 400 <= r.status_code < 500:
        return
    if r.status_code != 200:
        raise RuntimeError(f"Neuberger Berman: robots.txt HTTP {r.status_code}")
    ua_block, rules = False, []
    for raw in r.text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        k, v = (p.strip() for p in line.split(":", 1))
        k = k.lower()
        if k == "user-agent":
            ua_block = v == "*"
        elif ua_block and k in ("allow", "disallow") and v:
            rules.append((k == "allow", v))
    best = None
    for allow, pat in rules:
        if f"/wday/cxs/{TENANT}/{SITE}/jobs".startswith(pat) or f"/{SITE}/".startswith(pat):
            key = (len(pat), allow)
            if best is None or key > best:
                best = key
    if best is not None and not best[1]:
        raise RuntimeError("Neuberger Berman: robots.txt interdit le chemin")


def _post(session: requests.Session, applied: dict, offset: int, limit: int) -> dict:
    body = {"appliedFacets": applied, "limit": limit, "offset": offset, "searchText": ""}
    try:
        r = session.post(API_URL, json=body, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"Neuberger Berman: requete Workday echouee (offset={offset}): {exc}") from exc
    if r.status_code != 200:
        raise RuntimeError(f"Neuberger Berman: Workday HTTP {r.status_code} (offset={offset})")
    try:
        data = r.json()
    except ValueError as exc:
        raise RuntimeError("Neuberger Berman: JSON Workday invalide") from exc
    if not isinstance(data, dict) or not isinstance(data.get("jobPostings"), list) or not isinstance(data.get("total"), int):
        raise RuntimeError("Neuberger Berman: schema Workday inattendu")
    return data


def _post_retry(session: requests.Session, applied: dict, offset: int, limit: int) -> dict:
    try:
        return _post(session, applied, offset, limit)
    except RuntimeError as exc:
        if "HTTP 5" not in str(exc):
            raise
        time.sleep(2)  # une seule nouvelle tentative sur 5xx transitoire
        return _post(session, applied, offset, limit)


def _lu_facet(data: dict) -> tuple[str, str, int]:
    """(parametre, id, count) de la facette valeur 'Luxembourg'."""
    found = []

    def walk(nodes, param):
        for n in nodes or []:
            if not isinstance(n, dict):
                continue
            if n.get("descriptor") == "Luxembourg" and isinstance(n.get("id"), str) and param:
                found.append((param, n["id"], int(n.get("count") or 0)))
            walk(n.get("values"), n.get("facetParameter") or param)

    walk(data.get("facets"), None)
    if len(found) != 1:
        raise RuntimeError(f"Neuberger Berman: facette Luxembourg trouvee {len(found)} fois (structure changee ?)")
    return found[0]


def _req_id(p: dict, path: str) -> str:
    for b in p.get("bulletFields") or []:
        if isinstance(b, str) and re.fullmatch(r"[A-Za-z]*\d{3,}", b):
            return b
    m = REQ_RE.search(path)
    if not m:
        raise RuntimeError(f"Neuberger Berman: id de requisition introuvable pour {path!r}")
    return m.group(1)


def fetch_neubergerberman() -> list[dict]:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        _robots_ok(s)
        time.sleep(1)
        probe = _post_retry(s, {}, 0, 1)
        if probe["total"] <= 0:
            raise RuntimeError("Neuberger Berman: 0 offre au total (anomalie)")
        param, fid, count = _lu_facet(probe)
        applied = {param: [fid]}
        rows, offset, total = [], 0, None
        for _ in range(MAX_PAGES):
            time.sleep(1)
            data = _post_retry(s, applied, offset, PAGE_SIZE)
            if total is None:
                total = data["total"]
            page = data["jobPostings"]
            if not page:
                if offset < total:
                    raise RuntimeError(f"Neuberger Berman: page vide a offset={offset} pour total={total}")
                break
            rows += page
            offset += len(page)
            if offset >= total:
                break
        else:
            raise RuntimeError("Neuberger Berman: MAX_PAGES atteint")
    finally:
        s.close()
    if total != count:
        raise RuntimeError(f"Neuberger Berman: total filtre={total} != count de facette={count}")
    out = {}
    for p in rows:
        title, path, loc = p.get("title"), p.get("externalPath"), p.get("locationsText")
        if not all(isinstance(x, str) and x.strip() for x in (title, path, loc)) or not path.startswith("/"):
            raise RuntimeError(f"Neuberger Berman: offre incomplete: {str(p)[:150]}")
        # La facette Luxembourg est appliquee : LU constate (commune inconnue de scope ou "2 Locations").
        place = loc.strip() if is_luxembourg(loc) else f"{loc.strip()}, Luxembourg"
        if keep_internship(title):
            rid = _req_id(p, path)
            out.setdefault(rid, {"id": rid, "title": title.strip(), "location": place, "url": PUBLIC_BASE + path})
    return list(out.values())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for j in fetch_neubergerberman():
        print(j["id"], "|", j["title"], "|", j["location"], "|", j["url"])
