"""Veille stages PwC Luxembourg + France.

Source: Workday CXS JSON API of the public site Global_Campus_Careers
(tenant pwc, wd3). Filters: location Luxembourg AND (ATS job type Intern /
Intern (Trainee), or explicit internship keyword in title). Full-time
regular/fixed-term offers without an internship marker are excluded.
France: the site has no country facet, only one "locations" value per city; the
French city ids are resolved dynamically from the facets (FR_CITIES) and combined
with the Intern workerSubType ids (server-side), so only ~1-2 extra pages are read.
"""

from __future__ import annotations

import sys
import time
import unicodedata
import urllib.robotparser

import requests
from internship_filter import keep_internship, is_internship, not_internship  # noqa: E402

TENANT_HOST = "https://pwc.wd3.myworkdayjobs.com"
SITE = "Global_Campus_Careers"
CXS_JOBS = f"{TENANT_HOST}/wday/cxs/pwc/{SITE}/jobs"
JOB_BASE = f"{TENANT_HOST}/{SITE}"
# Second site Workday (postes experimentes) : seuls les titres de stage sont retenus.
EXP_SITE = "Global_Experienced_Careers"
EXP_CXS_JOBS = f"{TENANT_HOST}/wday/cxs/pwc/{EXP_SITE}/jobs"
EXP_JOB_BASE = f"{TENANT_HOST}/{EXP_SITE}"

# Workday facet IDs (tenant config). "locations" = Luxembourg.
LUX_LOCATION_ID = "e57e6863118d01dfdb58e379342b0eb5"
INTERN_TYPE_IDS = [
    "e57e6863118d01e8c8ee4356e52a5e2d",  # workerSubType = Intern
    "e57e6863118d01ccc3941a45322bfba2",  # workerSubType = Intern (Trainee)
]

# Villes francaises de la facette "locations" (pas de facette pays sur ce site).
FR_CITIES = {
    "paris", "neuilly-sur-seine", "courbevoie", "la defense", "puteaux", "levallois-perret", "lyon", "marseille",
    "toulouse", "bordeaux", "lille", "nantes", "rennes", "strasbourg", "montpellier", "nice", "grenoble", "rouen",
    "dijon", "tours", "orleans", "clermont-ferrand", "poitiers", "reims", "metz", "nancy", "aix-en-provence",
    "angers", "brest", "caen", "le mans", "mulhouse", "limoges", "pau", "saint-denis", "nanterre", "boulogne-billancourt",
}

USER_AGENT = "Mozilla/5.0 (compatible; stage-watch/1.0)"
HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}
TIMEOUT = (5, 20)
PAGE_SIZE = 20
MAX_PAGES = 20



def _robots_allows(url: str) -> bool:
    """Check robots.txt of the tenant host (missing robots.txt = allowed)."""
    try:
        r = requests.get(
            f"{TENANT_HOST}/robots.txt",
            headers={"User-Agent": USER_AGENT, "Accept": "text/plain,*/*;q=0.8"},
            timeout=TIMEOUT,
        )
    except requests.RequestException:
        return False
    if r.status_code == 404:
        return True
    if r.status_code >= 500:  # RFC 9309 : 5xx = on s'abstient. 429 Workday : géré en amont par le limiteur (WorkdayCooled)
        raise RuntimeError(f"robots.txt indisponible (HTTP {r.status_code})")
    if r.status_code != 200:
        return False
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(r.text.splitlines())
    return rp.can_fetch(USER_AGENT, url)


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower().strip()


def _facet_ids(session: requests.Session) -> dict[str, dict[str, str]]:
    """Facettes de la requete de sonde : {facetParameter: {id: descriptor}} (1 requete)."""
    r = session.post(CXS_JOBS, json={"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""}, timeout=TIMEOUT)
    r.raise_for_status()
    try:
        facets = r.json().get("facets") or []
    except (ValueError, AttributeError) as exc:
        raise RuntimeError(f"PwC: reponse Workday illisible ({exc!r})") from exc
    out: dict[str, dict[str, str]] = {}
    stack = list(facets)
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        param = node.get("facetParameter")
        if isinstance(param, str):
            bucket = out.setdefault(param, {})
            for v in node.get("values") or []:
                if isinstance(v, dict) and isinstance(v.get("id"), str):
                    bucket[v["id"]] = str(v.get("descriptor"))
        stack.extend(v for v in node.get("values") or [] if isinstance(v, dict) and "values" in v)
    return out


def _check_hardcoded_ids(facets: dict[str, dict[str, str]]) -> list[str]:
    """Leve si les ids Workday en dur ont disparu des facettes ; renvoie les ids Intern encore valides."""
    if LUX_LOCATION_ID not in facets.get("locations", {}):
        raise RuntimeError("PwC: id de facette Luxembourg introuvable (ids Workday changes ?)")
    intern_ids = [i for i in INTERN_TYPE_IDS if i in facets.get("workerSubType", {})]
    if not intern_ids:
        raise RuntimeError("PwC: ids workerSubType Intern introuvables (ids Workday changes ?)")
    return intern_ids


def _fr_location_ids(facets: dict[str, dict[str, str]]) -> list[str]:
    """Ids des lieux francais (FR_CITIES) dans la facette 'locations'."""
    return [i for i, d in facets.get("locations", {}).items() if _norm(d) in FR_CITIES]


def _all_postings(session: requests.Session, facets: dict, url: str = CXS_JOBS) -> list[dict]:
    """Paginate the CXS jobs endpoint for the given applied facets."""
    out: list[dict] = []
    offset = 0
    total = None
    for _ in range(MAX_PAGES):
        body = {"appliedFacets": facets, "limit": PAGE_SIZE, "offset": offset, "searchText": ""}
        r = session.post(url, json=body, timeout=TIMEOUT)
        r.raise_for_status()
        try:
            data = r.json()
            page = data["jobPostings"]
        except (ValueError, KeyError, TypeError) as exc:
            raise RuntimeError(f"PwC: reponse Workday illisible ({exc!r})") from exc
        if total is None:
            total = data.get("total")  # Workday: total seulement sur la page 1
            if not isinstance(total, int):
                raise RuntimeError("PwC: 'total' absent de la reponse (structure changee ?)")
        out.extend(page)
        if offset:
            time.sleep(1)
        offset += PAGE_SIZE
        if not page or offset >= total:
            break
    if total is not None and len(out) < total:
        raise RuntimeError(f"PwC: {len(out)} offres lues sur {total} (pagination tronquee)")
    return out


def fetch_pwc() -> list[dict]:
    """Return Luxembourg + France internship postings at PwC as {id, title, location, country, url}."""
    if not _robots_allows(CXS_JOBS):
        raise RuntimeError("BLOQUE robots.txt")

    with requests.Session() as session:
        session.headers.update(HEADERS)
        facets = _facet_ids(session)
        intern_ids = _check_hardcoded_ids(facets)
        lux_all = _all_postings(session, {"locations": [LUX_LOCATION_ID]})
        fr_ids = _fr_location_ids(facets)
        fr_all = _all_postings(session, {"locations": fr_ids, "workerSubType": intern_ids}) if fr_ids else []
        intern_paths = {
            p.get("externalPath", "")
            for p in _all_postings(session, {"locations": [LUX_LOCATION_ID], "workerSubType": intern_ids})
        }
        time.sleep(1)
        exp_all = _all_postings(session, {"locations": [LUX_LOCATION_ID]}, EXP_CXS_JOBS)

    if not lux_all:
        raise RuntimeError("PwC: 0 offre Luxembourg (facet/structure changee ?)")
    seen: set[str] = set()
    items: list[dict] = []
    for p in lux_all:
        path = p.get("externalPath", "")
        if not path or path in seen:
            continue
        location = p.get("locationsText", "") or "Luxembourg"
        if "luxembourg" not in (location + " " + path).lower():
            continue
        title = " ".join(p.get("title", "").split())
        if not_internship(title):
            continue
        if path not in intern_paths and not is_internship(title):
            continue
        seen.add(path)
        req_id = (p.get("bulletFields") or [""])[0] or path
        items.append(
            {
                "id": req_id,
                "title": title,
                "location": location,
                "country": "LU",
                "url": JOB_BASE + path,
            }
        )
    for p in exp_all:  # site Experienced : titre de stage seulement, id deja vu ignore
        path = p.get("externalPath", "")
        location = p.get("locationsText", "") or "Luxembourg"
        title = " ".join(p.get("title", "").split())
        if not path or "luxembourg" not in (location + " " + path).lower():
            continue
        if not keep_internship(title):
            continue
        req_id = (p.get("bulletFields") or [""])[0] or path
        if path in seen or req_id in {i["id"] for i in items}:
            continue
        seen.add(path)
        items.append({"id": req_id, "title": title, "location": location, "country": "LU", "url": EXP_JOB_BASE + path})
    for p in fr_all:  # France : le serveur filtre deja villes FR + type Intern ; le metier est filtre par scope.in_scope
        path = p.get("externalPath", "")
        title = " ".join(p.get("title", "").split())
        if not path or path in seen or not_internship(title):
            continue
        seen.add(path)
        location = p.get("locationsText", "") or "France"
        items.append(
            {
                "id": (p.get("bulletFields") or [""])[0] or path,
                "title": title,
                "location": location if "france" in location.lower() else f"{location}, France",
                "country": "FR",
                "url": JOB_BASE + path,
            }
        )
    return items


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    results = fetch_pwc()
    print(f"{len(results)} stages PwC Luxembourg")
    for item in results[:3]:
        print(f"{item['title']} | {item['url']}")
