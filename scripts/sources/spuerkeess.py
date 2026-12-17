"""Veille stages Spuerkeess (BCEE, Luxembourg) - sans login.

Source: page carriere publique Cornerstone (site 1, corp 'spuerkeess').
Flux reproduit depuis le JS public de la page (aucun identifiant utilise):
  1. GET page publique /ux/ats/careersite/1/home?c=spuerkeess
     -> la page embarque un token anonyme (user -100) dans csod.context.
  2. POST https://eu-fra.api.csod.com/rec-job-search/external/jobs
     avec ce token Bearer -> JSON {data: {totalCount, requisitions: [...]}}.
Filtre local sur le titre (stage / stagiaire / intern / trainee ...).
"""

from __future__ import annotations

import re
import sys
import time
import urllib.robotparser
from urllib.parse import urlsplit

import requests
from internship_filter import keep_internship  # noqa: E402

CORP = "spuerkeess"
SITE_ID = 1
CULTURE_ID = 13  # fr-FR
CULTURE_NAME = "fr-FR"
HOME_URL = f"https://spuerkeess.csod.com/ux/ats/careersite/{SITE_ID}/home?c={CORP}"
SEARCH_URL = "https://eu-fra.api.csod.com/rec-job-search/external/jobs"
DETAIL_URL = (
    f"https://spuerkeess.csod.com/ux/ats/careersite/{SITE_ID}/home/requisition/{{id}}?c={CORP}"
)
USER_AGENT = "veille-stages-bot/1.0 (lecture publique des offres)"
TIMEOUT = (10, 30)  # (connect, read) secondes
PAGE_SIZE = 100
MAX_PAGES = 20
DEFAULT_CRAWL_DELAY = 10  # Crawl-delay du robots.txt csod (10 s)

TOKEN_RE = re.compile(r'"token"\s*:\s*"(eyJ[A-Za-z0-9_\-.]+)"')
# alternance/apprentissage et CDI sont EXCLUS (pas des stages)

_robots_cache: dict[str, urllib.robotparser.RobotFileParser] = {}


def _robots_for(url: str) -> urllib.robotparser.RobotFileParser:
    parts = urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    if base not in _robots_cache:
        rp = urllib.robotparser.RobotFileParser()
        resp = requests.get(
            base + "/robots.txt", headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT
        )
        if resp.status_code in (401, 403):
            raise RuntimeError(f"BLOQUE robots.txt ({resp.status_code}) sur {base}")
        if resp.status_code >= 500:
            raise RuntimeError(f"robots.txt indisponible ({resp.status_code}) sur {base}")
        # 404 ou pas de regles -> autorise (RFC 9309). Certains hotes renvoient
        # une page HTML a la place: aucune directive reconnue -> autorise.
        # BOM UTF-8 en tête du fichier : resp.text (latin-1) masquerait « User-agent: * ».
        rp.parse(resp.content.decode("utf-8-sig", errors="replace").splitlines() if resp.status_code == 200 else [])
        _robots_cache[base] = rp
    return _robots_cache[base]


def _allowed(url: str) -> bool:
    return _robots_for(url).can_fetch(USER_AGENT, url)


def _crawl_delay(url: str) -> float:
    delay = _robots_for(url).crawl_delay(USER_AGENT)
    return float(delay) if delay is not None else float(DEFAULT_CRAWL_DELAY)


def _anonymous_token(session: requests.Session) -> str:
    if not _allowed(HOME_URL):
        raise RuntimeError("BLOQUE robots.txt: page publique interdite")
    resp = session.get(HOME_URL, headers={"Accept": "text/html"}, timeout=TIMEOUT)
    resp.raise_for_status()
    match = TOKEN_RE.search(resp.text)
    if not match:
        raise RuntimeError("token anonyme introuvable dans la page publique")
    return match.group(1)


def _search_page(session: requests.Session, token: str, page: int) -> tuple[int, list]:
    body = {
        "careerSiteId": SITE_ID,
        "careerSitePageId": SITE_ID,
        "pageNumber": page,
        "pageSize": PAGE_SIZE,
        "cultureId": CULTURE_ID,
        "searchText": "",
        "cultureName": CULTURE_NAME,
        "states": [],
        "countryCodes": [],
        "cities": [],
        "placeID": "",
        "radius": None,
        "postingsWithinDays": None,
        "customFieldCheckboxKeys": [],
        "customFieldDropdowns": [],
        "customFieldRadios": [],
    }
    headers = {
        "Authorization": f"Bearer {token}",
        "CSOD-Accept-Language": CULTURE_NAME,
        "Accept": "application/json",
    }
    resp = session.post(SEARCH_URL, json=body, headers=headers, timeout=TIMEOUT)
    resp.raise_for_status()
    try:
        data = resp.json()["data"]
        reqs = data["requisitions"]
        total = int(data["totalCount"])
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"Spuerkeess: reponse API illisible ({exc!r})") from exc
    if not isinstance(reqs, list):
        raise RuntimeError("Spuerkeess: 'requisitions' n'est pas une liste (structure changee ?)")
    return total, reqs


def _all_requisitions(session: requests.Session, token: str) -> tuple[list, int]:
    delay = _crawl_delay(HOME_URL)
    seen: set[str] = set()
    items: list = []
    total = 0
    for page in range(1, MAX_PAGES + 1):
        if page > 1:
            time.sleep(delay)
        total_page, reqs = _search_page(session, token, page)
        total = total or total_page
        new = 0
        for item in reqs:
            rid = str(item.get("requisitionId", ""))
            if rid and rid not in seen:
                seen.add(rid)
                items.append(item)
                new += 1
        if not reqs or new == 0 or len(items) >= total:
            break
    if len(items) < total:
        raise RuntimeError(f"Spuerkeess: {len(items)} offres lues sur {total} (pagination tronquee)")
    return items, total


def _location(item: dict) -> str:
    names: list[str] = []
    for loc in item.get("locations") or []:
        city = (loc.get("city") or "").strip().title()
        country = (loc.get("country") or "").strip()
        label = ", ".join(x for x in (city, country) if x)
        if label and label not in names:
            names.append(label)
    return " | ".join(names)


def _is_internship(title: str) -> bool:
    return keep_internship(title)


def fetch_spuerkeess_report() -> tuple[list[dict], int]:
    """Renvoie (stages filtres, nombre total d'offres publiees)."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    if not _allowed(SEARCH_URL):
        raise RuntimeError("BLOQUE robots.txt: endpoint de recherche interdit")
    token = _anonymous_token(session)
    items, total = _all_requisitions(session, token)
    if not items:
        raise RuntimeError("Spuerkeess: 0 offre renvoyee par l'API (structure changee ?)")
    stages = []
    for item in items:
        title = (item.get("displayJobTitle") or "").strip()
        if not _is_internship(title):
            continue
        rid = str(item.get("requisitionId"))
        stages.append(
            {
                "id": rid,
                "title": title,
                "location": _location(item),
                "url": DETAIL_URL.format(id=rid),
            }
        )
    return stages, total


def fetch_spuerkeess() -> list[dict]:
    """Stages Spuerkeess deja filtres: [{id, title, location, url}, ...]."""
    stages, _ = fetch_spuerkeess_report()
    return stages


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    try:
        stages, total = fetch_spuerkeess_report()
    except (requests.RequestException, RuntimeError) as exc:
        print(f"ERREUR: {exc}", file=sys.stderr)
        sys.exit(1)
    print(f"Offres publiees: {total} | stages filtres: {len(stages)}")
    for s in stages[:3]:
        print(f"- {s['title']} | {s['url']}")
    sys.exit(0)
