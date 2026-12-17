"""Veille stages Apex Group (Luxembourg + France) via l'API CXS Workday.

Tenant: theapexgroup.wd3.myworkdayjobs.com, site apexgroupcareers.
Facettes pays "Luxembourg" et "France" (locationCountry) resolues dynamiquement ;
une requete de pagination par pays (champ "country" LU/FR renvoye).

fetch_apex() -> list[dict] avec les cles id, title, location, url.
Leve une exception sur reponse anormale (jamais de [] silencieux).
Aucun sys.exit dans le code de fetch.
"""

from __future__ import annotations

import logging
import re
import sys
import time
from urllib.parse import urlsplit

import requests
from internship_filter import keep_internship  # noqa: E402

log = logging.getLogger("apex")

TENANT = "theapexgroup"
SITE = "apexgroupcareers"
HOST = f"{TENANT}.wd3.myworkdayjobs.com"
API_URL = f"https://{HOST}/wday/cxs/{TENANT}/{SITE}/jobs"
PUBLIC_BASE = f"https://{HOST}/{SITE}"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
ROBOTS_PRODUCT = "stagewatch"
TIMEOUT = (10, 30)  # (connect, read) secondes
PAGE_SIZE = 20
MAX_PAGES = 50
PAGE_DELAY_S = 1.0
COUNTRY_FACET = "locationCountry"
COUNTRY_NAME = "Luxembourg"
FRANCE_NAME = "France"

REQ_ID_RE = re.compile(r"[A-Z]{1,5}-\d{4,}")
PATH_REQ_RE = re.compile(r"_([A-Z]{1,5}-\d{4,})(?:-\d+)?$")


class RobotsDisallowed(RuntimeError):
    """robots.txt interdit le chemin (BLOQUE) ou est indisponible (5xx)."""


# ---------- robots.txt, RFC 9309 (plus longue regle gagne, Allow a egalite) ----------


def _parse_robots(text: str) -> dict[str, list[tuple[bool, str]]]:
    groups: dict[str, list[tuple[bool, str]]] = {}
    agents: list[str] = []
    in_agent_block = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = (part.strip() for part in line.split(":", 1))
        field = field.lower()
        if field == "user-agent":
            if not in_agent_block:
                agents = []
            agent = value.lower()
            agents.append(agent)
            groups.setdefault(agent, [])
            in_agent_block = True
            continue
        in_agent_block = False
        # Disallow vide = tout autorise, on ignore la ligne.
        if field in ("allow", "disallow") and value and agents:
            for agent in agents:
                groups[agent].append((field == "allow", value))
    return groups


def _rule_regex(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    core = pattern[:-1] if anchored else pattern
    body = ".*".join(re.escape(part) for part in core.split("*"))
    return re.compile("^" + body + ("$" if anchored else ""))


def _robots_path_allowed(groups: dict[str, list[tuple[bool, str]]], target: str) -> bool:
    # Groupe exact du produit, sinon groupe "*" (RFC 9309 2.2.1).
    if ROBOTS_PRODUCT in groups:
        chosen = ROBOTS_PRODUCT
    elif "*" in groups:
        chosen = "*"
    else:
        return True
    best: tuple[int, bool] | None = None
    for allow, pattern in groups[chosen]:
        if _rule_regex(pattern).match(target):
            key = (len(pattern), allow)  # plus longue, a egalite Allow gagne
            if best is None or key > best:
                best = key
    return True if best is None else best[1]


def _check_robots(session: requests.Session, paths: list[str]) -> None:
    robots_url = f"https://{HOST}/robots.txt"
    try:
        resp = session.get(robots_url, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RobotsDisallowed(f"robots.txt injoignable, on s'abstient: {exc}") from exc
    if 400 <= resp.status_code < 500:
        return  # RFC 9309: 4xx = pas de restriction
    if resp.status_code != 200:
        raise RobotsDisallowed(f"robots.txt HTTP {resp.status_code}, on s'abstient")
    groups = _parse_robots(resp.text)
    for path in paths:
        if not _robots_path_allowed(groups, path):
            raise RobotsDisallowed(f"BLOQUE: robots.txt interdit {path}")


# ---------- API Workday ----------


def _session() -> requests.Session:
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    return session


def _post_jobs(session: requests.Session, applied: dict, offset: int, limit: int) -> dict:
    body = {"appliedFacets": applied, "limit": limit, "offset": offset, "searchText": ""}
    try:
        resp = session.post(API_URL, json=body, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"requete Workday echouee (offset={offset}): {exc}") from exc
    if resp.status_code != 200:
        raise RuntimeError(f"Workday HTTP {resp.status_code} (offset={offset}): {resp.text[:200]!r}")
    ctype = resp.headers.get("Content-Type", "")
    if "json" not in ctype.lower():
        raise RuntimeError(f"Workday reponse non JSON: {ctype!r}")
    try:
        data = resp.json()
    except ValueError as exc:
        raise RuntimeError(f"JSON Workday invalide (offset={offset})") from exc
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("jobPostings"), list)
        or not isinstance(data.get("total"), int)
    ):
        keys = list(data)[:10] if isinstance(data, dict) else type(data).__name__
        raise RuntimeError(f"schema Workday inattendu (offset={offset}): {keys}")
    return data


def _find_luxembourg_facet(data: dict, name: str = COUNTRY_NAME, required: bool = True) -> tuple[str, int] | None:
    """Id et compte de la facette pays `name` (resolu, jamais code en dur) ; None si absente et non requise."""
    stack = list(data.get("facets") or [])
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        if node.get("facetParameter") == COUNTRY_FACET:
            for value in node.get("values") or []:
                if (
                    isinstance(value, dict)
                    and value.get("descriptor") == name
                    and isinstance(value.get("id"), str)
                ):
                    return value["id"], int(value.get("count") or 0)
        stack.extend(node.get("values") or [])
    if not required:
        return None
    raise RuntimeError(f"facette '{name}' ({COUNTRY_FACET}) introuvable dans la reponse Workday")


def _normalize(posting: dict) -> dict:
    title = posting.get("title")
    path = posting.get("externalPath")
    location = posting.get("locationsText")
    if not all(isinstance(x, str) and x.strip() for x in (title, path, location)):
        raise RuntimeError(f"offre Workday incomplete: {str(posting)[:200]}")
    if not path.startswith("/"):
        raise RuntimeError(f"externalPath inattendu: {path!r}")
    req = next(
        (b for b in posting.get("bulletFields") or [] if isinstance(b, str) and REQ_ID_RE.fullmatch(b)),
        None,
    )
    if req is None:
        match = PATH_REQ_RE.search(path)
        if match is None:
            raise RuntimeError(f"identifiant de requisition introuvable pour {path!r}")
        req = match.group(1)
    return {
        "id": req,
        "title": title.strip(),
        "location": location.strip(),
        "url": PUBLIC_BASE + path,
    }


def _crawl_country(session: requests.Session, lu_id: str, count: int, country: str) -> tuple[list[dict], int]:
    """Toutes les offres d'un pays (facette `lu_id`), toutes categories, toutes pages."""
    applied = {COUNTRY_FACET: [lu_id]}
    raw: list[dict] = []
    bad = 0
    total: int | None = None
    offset = 0
    for _ in range(MAX_PAGES):
        data = _post_jobs(session, applied, offset=offset, limit=PAGE_SIZE)
        if total is None:
            total = data["total"]
        elif data["total"] not in (0, total):
            # Workday ne renvoie total que sur la 1re page (0 ensuite): 0 = non renseigne.
            raise RuntimeError(f"total instable entre pages: {total} puis {data['total']}")
        page = data["jobPostings"]
        if not page:
            if offset < total:
                raise RuntimeError(f"page vide a offset={offset} alors que total={total}")
            break
        for p in page:
            try:
                item = _normalize(p)
                item["country"] = country
                raw.append(item)
            except (RuntimeError, AttributeError, TypeError) as exc:
                bad += 1  # une offre mal formee n'invalide pas la source
                log.warning("Apex: offre ignoree (%s)", exc)
        offset += len(page)
        if offset >= total:
            break
        time.sleep(PAGE_DELAY_S)
    else:
        raise RuntimeError(f"MAX_PAGES={MAX_PAGES} atteint sans fin de liste")

    if total is None:
        raise RuntimeError("aucune reponse de pagination Workday")
    if total != count:
        raise RuntimeError(f"facette {country}={count} mais total filtre={total} (reponse incoherente)")
    if offset != total:
        raise RuntimeError(f"recu {offset} offres pour total={total}")
    if bad and bad > len(raw):  # plus de la moitie mal formee
        raise RuntimeError(f"Apex: {bad} offres mal formees sur {bad + len(raw)} (structure changee ?)")
    return raw, total


def _crawl_lu() -> tuple[list[dict], int]:
    """Toutes les offres Luxembourg + France, toutes categories, toutes pages.

    Renvoie (offres normalisees uniques avec champ "country", total LU prouve par l'API).
    """
    session = _session()
    try:
        _check_robots(session, [urlsplit(API_URL).path, urlsplit(PUBLIC_BASE).path + "/"])
        probe = _post_jobs(session, {}, offset=0, limit=1)
        lu_id, lu_count = _find_luxembourg_facet(probe)
        raw, total = _crawl_country(session, lu_id, lu_count, "LU")
        fr = _find_luxembourg_facet(probe, FRANCE_NAME, required=False)
        if fr and fr[1] > 0:
            time.sleep(PAGE_DELAY_S)
            raw += _crawl_country(session, fr[0], fr[1], "FR")[0]
    finally:
        session.close()

    unique: dict[str, dict] = {}
    for posting in raw:
        previous = unique.setdefault(posting["id"], posting)
        if previous["url"] != posting["url"]:
            log.warning("id %s en double avec des URL differentes (premiere gardee)", posting["id"])
    return list(unique.values()), total


def _is_intern_title(title: str) -> bool:
    return keep_internship(title)


def fetch_apex() -> list[dict]:
    """Stages Luxembourg + France (titre intern/stage/trainee, hors alternance/CDI/CDD)."""
    postings, lu_total = _crawl_lu()
    stages = [
        {
            "id": posting["id"],
            "title": posting["title"],
            "location": posting["location"],
            "country": posting["country"],
            "url": posting["url"],
        }
        for posting in postings
        if _is_intern_title(posting["title"])
    ]
    if not stages:
        log.warning("0 stage LU prouve: %d offres LU toutes categories verifiees", lu_total)
    return sorted(stages, key=lambda s: s["id"])


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    sys.stdout.reconfigure(encoding="utf-8")
    first = fetch_apex()
    second = fetch_apex()
    if [s["id"] for s in first] != [s["id"] for s in second]:
        raise RuntimeError("ids instables entre deux appels fetch_apex()")
    _, lu_total = _crawl_lu()
    print(f"Stages LU: {len(first)} | offres LU toutes categories: {lu_total}")
    for stage in first[:3]:
        print(f"{stage['id']} | {stage['title']} | {stage['url']}")
