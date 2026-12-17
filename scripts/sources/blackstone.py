"""Veille stages Blackstone (Luxembourg) via l'API CXS Workday.

Host blackstone.wd1.myworkdayjobs.com, tenant blackstone, site(s) Blackstone_Careers + Blackstone_Campus_Careers.
robots.txt: Allow des sites, seul Disallow /refreshFacet/ (non utilise).
Recherche searchText="Luxembourg", pagination jusqu'a total, filtre LU cote client (scope.is_luxembourg).
fetch_blackstone() -> list[dict] avec id, title, location, url. Leve RuntimeError si la structure change.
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

HOST = "blackstone.wd1.myworkdayjobs.com"
TENANT = "blackstone"
SITES = ("Blackstone_Careers", "Blackstone_Campus_Careers")
PUBLIC_BASE = "https://blackstone.wd1.myworkdayjobs.com/"  # + site + externalPath
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
PAGE_SIZE = 20
MAX_PAGES = 50
SEARCH = "Luxembourg"
MULTI_LOC = re.compile(r"^\s*\d+\s+locations?\s*$", re.I)
ID_RE = re.compile(r"^[A-Z]{0,2}-?\d{3,}$")
PATH_ID_RE = re.compile(r"_([A-Z]{0,2}-?\d{3,})(?:-\d+)?$")


def _robots_ok(s: requests.Session, paths: list[str]) -> None:
    """RFC 9309 simplifie : 4xx = pas de restriction, 5xx/reseau = abstention, plus longue regle gagne."""
    try:
        r = s.get(f"https://{HOST}/robots.txt", timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"Blackstone: robots.txt injoignable ({exc})") from exc
    if 400 <= r.status_code < 500:
        return
    if r.status_code != 200:
        raise RuntimeError(f"Blackstone: robots.txt HTTP {r.status_code}")
    rules, applies = [], False
    for raw in r.text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        k, v = (x.strip() for x in line.split(":", 1))
        k = k.lower()
        if k == "user-agent":
            applies = v == "*" or v.lower() in "stagewatch"
        elif applies and k in ("allow", "disallow") and v:
            rules.append((k == "allow", v))
    for path in paths:
        best = (0, True)
        for allow, pat in rules:
            core = pat.rstrip("$")
            rx = "^" + ".*".join(re.escape(x) for x in core.split("*")) + ("$" if pat.endswith("$") else "")
            if re.match(rx, path) and (len(pat), allow) > best:
                best = (len(pat), allow)
        if not best[1]:
            raise RuntimeError(f"Blackstone: robots.txt interdit {path}")


def _post(s: requests.Session, site: str, offset: int, limit: int, search: str) -> dict:
    body = {"appliedFacets": {}, "limit": limit, "offset": offset, "searchText": search}
    try:
        r = s.post(f"https://{HOST}/wday/cxs/{TENANT}/{site}/jobs", json=body, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"Blackstone: requete Workday echouee ({exc})") from exc
    if r.status_code != 200:
        raise RuntimeError(f"Blackstone: Workday HTTP {r.status_code}")
    try:
        data = r.json()
    except ValueError as exc:
        raise RuntimeError("Blackstone: reponse non JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("jobPostings"), list) or not isinstance(data.get("total"), int):
        raise RuntimeError("Blackstone: schema Workday inattendu (jobPostings/total)")
    return data


def _job_id(p: dict) -> str:
    for b in p.get("bulletFields") or []:
        if isinstance(b, str) and ID_RE.match(b):
            return b
    m = PATH_ID_RE.search(p["externalPath"])
    if not m:
        raise RuntimeError(f"Blackstone: id de requisition introuvable ({p['externalPath']})")
    return m.group(1)


def _site_postings(s: requests.Session, site: str) -> list[dict]:
    rows: list[dict] = []
    total = None
    for _ in range(MAX_PAGES):
        data = _post(s, site, len(rows), PAGE_SIZE, SEARCH)
        if total is None:
            total = data["total"]  # Workday ne renseigne total que sur la page 1
            if total == 0:
                time.sleep(1)
                if _post(s, site, 0, 1, "")["total"] == 0:
                    raise RuntimeError(f"Blackstone: 0 offre au total sur {site} (anomalie)")
                return []
        page = data["jobPostings"]
        if not page:
            raise RuntimeError(f"Blackstone: page vide a offset={len(rows)} alors que total={total}")
        rows += page
        if len(rows) >= total:
            break
        time.sleep(1)
    else:
        raise RuntimeError("Blackstone: MAX_PAGES atteint")
    if len(rows) != total:
        raise RuntimeError(f"Blackstone: {len(rows)} offres recues pour total={total}")
    return rows


def fetch_blackstone() -> list[dict]:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    out: dict[str, dict] = {}
    try:
        _robots_ok(s, [f"/wday/cxs/{TENANT}/{x}/jobs" for x in SITES])
        for i, site in enumerate(SITES):
            if i:
                time.sleep(1)
            for p in _site_postings(s, site):
                if not isinstance(p, dict) or not all(isinstance(p.get(k), str) for k in ("title", "externalPath", "locationsText")):
                    raise RuntimeError("Blackstone: offre sans title/externalPath/locationsText")
                title, path, loc = p["title"].strip(), p["externalPath"], p["locationsText"].strip()
                lu = is_luxembourg(loc) or (MULTI_LOC.match(loc) and is_luxembourg(title + " " + path.replace("-", " ")))
                if not lu or not keep_internship(title):
                    continue
                jid = _job_id(p)
                out.setdefault(jid, {"id": jid, "title": title, "location": loc if is_luxembourg(loc) else f"{loc}, Luxembourg", "url": PUBLIC_BASE + site + path})
    finally:
        s.close()
    return list(out.values())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_blackstone():
        print(job)
