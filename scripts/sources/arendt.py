"""Veille de stages Arendt (Luxembourg) via l'endpoint Workday public.

Endpoint : POST https://arendt.wd3.myworkdayjobs.com/wday/cxs/arendt/Jobopportunities/jobs
Lecture seule, pas de login. Pagination par offset (limit=20).
Robots : arendt.wd3.myworkdayjobs.com/robots.txt est lisible (Allow /Jobopportunities/,
Disallow /refreshFacet/), verifie a chaque appel. (Le host wd3.myworkdaysite.com renvoie 422
sur robots.txt, d'ou l'abandon de ce host.)
"""

import os
import re
import sys
import time
import urllib.robotparser

import requests
from internship_filter import is_internship, not_internship  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402

BASE = "https://arendt.wd3.myworkdayjobs.com"
JOBS_URL = f"{BASE}/wday/cxs/arendt/Jobopportunities/jobs"
SITE_URL = f"{BASE}/Jobopportunities"
ROBOTS_URL = f"{BASE}/robots.txt"

# Facette Location (descriptor "Location", facetParameter "Management_Level") -> Luxembourg
LUX_FACET_PARAM = "Management_Level"
LUX_FACET_ID = "5d256d727380100101c44026c1460000"

PAGE_SIZE = 20
TIMEOUT_S = 20
PAUSE_S = 1.0
HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "User-Agent": "veille-stage-bot/1.0 (personal monitoring, read-only)",
}



class ArendtFeedError(RuntimeError):
    """Reponse Workday anormale: le caller doit la traiter comme une erreur."""


def _check_robots(session):
    """Leve ArendtFeedError si robots.txt interdit l'API (4xx = pas de restriction, RFC 9309)."""
    try:
        resp = session.get(ROBOTS_URL, headers={"User-Agent": HEADERS["User-Agent"]}, timeout=TIMEOUT_S)
    except requests.RequestException as exc:
        raise ArendtFeedError(f"robots.txt injoignable: {exc}") from exc
    if 400 <= resp.status_code < 500:
        return
    if resp.status_code != 200:
        raise ArendtFeedError(f"robots.txt HTTP {resp.status_code}")
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(resp.text.splitlines())
    if not rp.can_fetch(HEADERS["User-Agent"], JOBS_URL):
        raise ArendtFeedError("BLOQUE robots.txt: API Workday interdite")


def _post_page(session, offset):
    payload = {
        "appliedFacets": {LUX_FACET_PARAM: [LUX_FACET_ID]},
        "limit": PAGE_SIZE,
        "offset": offset,
        "searchText": "",
    }
    try:
        resp = session.post(JOBS_URL, json=payload, headers=HEADERS, timeout=TIMEOUT_S)
    except requests.RequestException as exc:
        raise ArendtFeedError(f"requete echouee offset={offset}: {exc}") from exc
    if resp.status_code != 200:
        raise ArendtFeedError(f"HTTP {resp.status_code} offset={offset}")
    try:
        data = resp.json()
    except ValueError as exc:
        raise ArendtFeedError(f"JSON invalide offset={offset}") from exc
    if not isinstance(data, dict):
        raise ArendtFeedError(f"racine non-objet offset={offset}: {type(data).__name__}")
    if not isinstance(data.get("total"), int) or data["total"] < 0:
        raise ArendtFeedError(f"'total' absent ou invalide offset={offset}")
    if not isinstance(data.get("jobPostings"), list):
        raise ArendtFeedError(f"'jobPostings' absent ou invalide offset={offset}")
    return data


def _check_lux_facet(data):
    """Verifie que la facette Luxembourg existe encore avec le meme id."""
    for facet in data.get("facets") or []:
        if facet.get("descriptor") != "Location":
            continue
        for value in facet.get("values") or []:
            if value.get("id") == LUX_FACET_ID:
                return
    raise ArendtFeedError("facette Location/Luxembourg introuvable: structure Workday changee ?")


def _fetch_all_postings(session):
    postings = []
    offset = 0
    total = None
    while True:
        data = _post_page(session, offset)
        if total is None:
            total = data["total"]
            _check_lux_facet(data)
        page = data["jobPostings"]
        if not page:
            if offset < total:
                raise ArendtFeedError(f"page vide a offset={offset} alors que total={total}")
            break
        postings.extend(page)
        offset += len(page)
        if offset >= total:
            break
        time.sleep(PAUSE_S)

    unique = {}
    skipped = 0
    for posting in postings:
        path = posting.get("externalPath") if isinstance(posting, dict) else None
        if isinstance(path, str) and path:
            unique[path] = posting
        else:
            skipped += 1  # offre mal formee : ignoree, comptee
    if postings and skipped * 2 > len(postings):
        raise ArendtFeedError(f"Arendt: {skipped}/{len(postings)} offres mal formees (structure changee ?)")
    if len(unique) + skipped < total:
        raise ArendtFeedError(f"{len(unique)} offres uniques recuperees pour total={total}")
    return list(unique.values())


def _to_item(posting):
    title = posting.get("title")
    path = posting.get("externalPath")
    if not isinstance(title, str) or not title.strip():
        raise ArendtFeedError(f"titre manquant: {posting!r:.200}")
    if not isinstance(path, str) or not path.startswith("/"):
        raise ArendtFeedError(f"externalPath invalide: {path!r}")

    location = posting.get("locationsText") or ""
    if not isinstance(location, str):
        raise ArendtFeedError("locationsText invalide")
    bullets = posting.get("bulletFields") or []
    if not isinstance(bullets, list):
        raise ArendtFeedError("bulletFields invalide")
    bullets = [b for b in bullets if isinstance(b, str)]

    # facette Luxembourg appliquee cote serveur : un lieu absent ne doit pas faire perdre l'offre
    is_lux = is_luxembourg(location + " " + path) or not location.strip() or bool(
        re.search(r"\d+\s+locations", location, re.IGNORECASE)
    )
    is_intern = is_internship(title) or any(
        re.search(r"\btrainee\b", b, re.IGNORECASE) for b in bullets
    )
    is_excluded = not_internship(title) or any(
        b.strip().lower() == "permanent" for b in bullets
    )
    if not (is_lux and is_intern) or is_excluded:
        return None

    match = re.search(r"_(JR\d+)$", path)
    job_id = match.group(1) if match else path
    return {
        "id": job_id,
        "title": title.strip(),
        "location": location.strip(),
        "url": f"{SITE_URL}{path}",
    }


def fetch_arendt() -> list[dict]:
    """Renvoie les stages Luxembourg Arendt, dedupliques par id, tries par id.

    Leve ArendtFeedError sur toute reponse anormale. Ne quitte jamais le process.
    """
    with requests.Session() as session:
        _check_robots(session)
        postings = _fetch_all_postings(session)
    items = {}
    bad = 0
    for posting in postings:
        try:
            item = _to_item(posting)
        except ArendtFeedError:
            bad += 1  # une offre mal formee n'invalide pas la source
            continue
        if item is not None:
            items[item["id"]] = item
    nolocs = sum(1 for p in postings if isinstance(p, dict) and not p.get("locationsText"))
    if postings and (bad * 2 > len(postings) or nolocs * 2 > len(postings)):
        raise ArendtFeedError(f"Arendt: {bad} offres mal formees, {nolocs} sans lieu sur {len(postings)} (structure changee ?)")
    return sorted(items.values(), key=lambda d: d["id"])


if __name__ == "__main__":
    stages = fetch_arendt()
    print(f"{len(stages)} stages Arendt Luxembourg")
    for item in stages[:3]:
        print(f"{item['id']} | {item['title']} | {item['url']}")
