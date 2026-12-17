"""Veille stages State Street (Luxembourg + France) via l'API CXS Workday.

fetch_statestreet() -> list[dict] avec les cles id, title, location, url.
fetch_statestreet_with_lu_total() -> (list[dict], int) : idem + nombre d'offres LU toutes categories.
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

log = logging.getLogger(__name__)

HOST = "statestreet.wd1.myworkdayjobs.com"
TENANT = "statestreet"
SITE = "Global"
API_URL = f"https://{HOST}/wday/cxs/{TENANT}/{SITE}/jobs"
PUBLIC_BASE = f"https://{HOST}/{SITE}"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
ROBOTS_PRODUCT = "stagewatch"
TIMEOUT = (10, 30)  # (connect, read) secondes
PAGE_SIZE = 20
MAX_PAGES = 50
PAGE_DELAY_S = 1.0

REQ_ID_RE = re.compile(r"R-?\d{4,}")  # ex. "R-799849" (tiret present chez State Street)
PATH_REQ_RE = re.compile(r"_(R-?\d{4,})$")


class RobotsDisallowed(RuntimeError):
    """robots.txt interdit l'acces ou est indisponible (5xx)."""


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
    chosen: str | None = None
    for agent in groups:
        if agent != "*" and agent in ROBOTS_PRODUCT:
            if chosen is None or len(agent) > len(chosen):
                chosen = agent
    if chosen is None:
        chosen = "*" if "*" in groups else None
    if chosen is None:
        return True
    best: tuple[int, bool] | None = None
    for allow, pattern in groups[chosen]:
        if _rule_regex(pattern).match(target):
            key = (len(pattern), allow)  # plus longue, a egalite Allow gagne
            if best is None or key > best:
                best = key
    return True if best is None else best[1]


def _check_robots(session: requests.Session, url: str) -> None:
    parts = urlsplit(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    try:
        resp = session.get(robots_url, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RobotsDisallowed(f"robots.txt injoignable, on s'abstient: {exc}") from exc
    if 400 <= resp.status_code < 500:
        return  # RFC 9309: 4xx = pas de restriction
    if resp.status_code >= 500:
        raise RobotsDisallowed(f"robots.txt HTTP {resp.status_code}, on s'abstient")
    if not 200 <= resp.status_code < 300:
        raise RobotsDisallowed(f"robots.txt HTTP {resp.status_code} inattendu, on s'abstient")
    target = parts.path or "/"
    if parts.query:
        target += "?" + parts.query
    if not _robots_path_allowed(_parse_robots(resp.text), target):
        raise RobotsDisallowed(f"BLOQUE: robots.txt interdit {target}")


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


def _find_luxembourg_facet(data: dict, name: str = "Luxembourg", required: bool = True) -> tuple[str, str, int] | None:
    """Retourne (facetParameter, id, count) de la facette pays `name`, resolue dynamiquement (None si absente et non requise)."""
    candidates: set[tuple[str, str, int]] = set()
    for node in data.get("facets") or []:
        if not isinstance(node, dict):
            continue
        param = node.get("facetParameter")
        # Facette pays uniquement : "Location_Region_State_Province" contient aussi une valeur Luxembourg.
        if param != "Location_Country":
            continue
        for value in node.get("values") or []:
            if (
                isinstance(value, dict)
                and value.get("descriptor") == name
                and isinstance(value.get("id"), str)
                and value["id"]
                and isinstance(value.get("count"), int)
            ):
                candidates.add((param, value["id"], value["count"]))
    if not candidates:
        if not required:
            return None
        raise RuntimeError(f"facette pays '{name}' (Location_Country) introuvable")
    if len({c[1] for c in candidates}) != 1:
        raise RuntimeError(f"facettes {name} ambigues: {sorted(candidates)}")
    param, facet_id, count = sorted(candidates)[0]
    if count <= 0:
        raise RuntimeError(f"facette {name} avec count={count}: reponse incoherente")
    return param, facet_id, count


def _normalize(posting: dict) -> dict:
    title = posting.get("title")
    path = posting.get("externalPath")
    location = posting.get("locationsText")
    if not all(isinstance(x, str) and x.strip() for x in (title, path, location)):
        raise RuntimeError(f"offre Workday incomplete: {str(posting)[:200]}")
    if not path.startswith("/"):
        raise RuntimeError(f"externalPath inattendu: {path!r}")
    req = next(
        (
            b.strip()
            for b in posting.get("bulletFields") or []
            if isinstance(b, str) and REQ_ID_RE.fullmatch(b.strip())
        ),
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


def _crawl_country(session: requests.Session, param: str, facet_id: str, count: int, country: str) -> tuple[list[dict], int]:
    """Toutes les offres d'un pays, toutes categories, toutes pages."""
    applied = {param: [facet_id]}
    raw: list[dict] = []
    bad = 0
    total: int | None = None
    offset = 0
    for _ in range(MAX_PAGES):
        data = _post_jobs(session, applied, offset=offset, limit=PAGE_SIZE)
        if total is None:
            total = data["total"]
        elif data["total"] not in (total, 0):  # Workday: total seulement sur la page 1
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
                log.warning("State Street: offre ignoree (%s)", exc)
        offset += len(page)
        if offset >= total:
            break
        time.sleep(PAGE_DELAY_S)
    else:
        raise RuntimeError(f"MAX_PAGES={MAX_PAGES} atteint sans fin de liste")

    if total is None or total == 0:
        raise RuntimeError(f"0 offre {country} alors que la facette annonce {count}: anomalie")
    if offset != total:
        raise RuntimeError(f"recu {offset} offres pour total={total}")
    if total != count:
        raise RuntimeError(f"total {country} filtre={total} different de la facette={count}")
    if bad and not raw:
        raise RuntimeError(f"State Street: les {bad} offres sont mal formees (structure changee ?)")
    return raw, total


def _fetch_lu_postings() -> tuple[list[dict], int]:
    """Toutes les offres Luxembourg + France, toutes categories, toutes pages. Retourne (offres, total LU)."""
    session = _session()
    try:
        _check_robots(session, API_URL)
        probe = _post_jobs(session, {}, offset=0, limit=1)
        param, lu_id, lu_count = _find_luxembourg_facet(probe)
        raw, total = _crawl_country(session, param, lu_id, lu_count, "LU")
        fr = _find_luxembourg_facet(probe, "France", required=False)
        if fr:
            time.sleep(PAGE_DELAY_S)
            try:
                raw += _crawl_country(session, *fr, "FR")[0]
            except (RuntimeError, requests.RequestException) as exc:  # une erreur FR ne doit pas annuler le LU
                log.error("State Street: France ignoree (%s)", exc)
    finally:
        session.close()

    unique: dict[str, dict] = {}
    for posting in raw:
        unique.setdefault(posting["id"], posting)
    return list(unique.values()), total


def _is_intern_title(title: str) -> bool:
    return keep_internship(title)


def fetch_statestreet_with_lu_total() -> tuple[list[dict], int]:
    """Stages Luxembourg + France + nombre d'offres LU toutes categories (preuve d'un vrai 0)."""
    postings, lu_total = _fetch_lu_postings()
    stages = [
        {
            "id": p["id"],
            "title": p["title"],
            "location": p["location"],
            "country": p["country"],
            "url": p["url"],
        }
        for p in postings
        if _is_intern_title(p["title"])
    ]
    return stages, lu_total


def fetch_statestreet() -> list[dict]:
    """Stages Luxembourg (titre intern/stage/trainee, hors alternance/CDI/CDD)."""
    stages, _ = fetch_statestreet_with_lu_total()
    return stages


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    stages_1, lu_total_1 = fetch_statestreet_with_lu_total()
    stages_2, lu_total_2 = fetch_statestreet_with_lu_total()
    ids_1 = sorted(s["id"] for s in stages_1)
    ids_2 = sorted(s["id"] for s in stages_2)
    if ids_1 != ids_2:
        raise RuntimeError(f"ids instables entre deux fetch: {ids_1} vs {ids_2}")
    if lu_total_1 != lu_total_2:
        raise RuntimeError(f"total LU instable: {lu_total_1} vs {lu_total_2}")
    print(f"Stages LU: {len(stages_1)} | offres LU toutes categories: {lu_total_1}")
    for stage in stages_1[:3]:
        print(f"{stage['id']} | {stage['title']} | {stage['url']}")
    print("IDS:", ",".join(ids_1))
