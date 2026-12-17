"""Veille stages Deutsche Bank Luxembourg + France (Workday, site DBWebsite).

fetch_deutschebank() -> list[dict] avec les clés id, title, location, url.
Lève DeutscheBankError si la réponse est anormale ou si robots.txt interdit l'accès.
Pas de login, pas de sys.exit dans les fonctions de fetch.
"""

from __future__ import annotations

import logging
import re
import sys
import time
from urllib.parse import urlsplit

import requests
import internship_filter  # noqa: E402

log = logging.getLogger(__name__)

BASE = "https://db.wd3.myworkdayjobs.com"
SITE = "DBWebsite"
PUBLIC_BASE = f"{BASE}/{SITE}"
CXS_JOBS = f"{BASE}/wday/cxs/db/{SITE}/jobs"
ROBOTS_URL = f"{BASE}/robots.txt"
UA_TOKEN = "C1-StageWatch"
USER_AGENT = f"{UA_TOKEN}/1.0 (personal job watch)"

PAGE_SIZE = 20
MAX_PAGES = 50
PAUSE_S = 1.0
TIMEOUT = (10, 30)

COUNTRY_FACET = "Country"  # facetParameter Workday (PAS "locationCountry", qui renvoie 400)
COUNTRY_NAME = "Luxembourg"
FRANCE_NAME = "France"

# Stage = intitulé contenant un mot de stage. "Graduate Programme" n'est PAS inclus.


class DeutscheBankError(RuntimeError):
    """Réponse anormale ou accès interdit : l'appelant doit sauter ce cycle."""


# --- robots.txt (RFC 9309 : règle la plus longue gagne, Allow gagne à égalité) ---

def _rule_regex(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    core = pattern[:-1] if anchored else pattern
    body = ".*".join(re.escape(part) for part in core.split("*"))
    return re.compile("^" + body + ("$" if anchored else ""))


def _parse_robots(text: str) -> dict[str, list[tuple[str, str]]]:
    groups: dict[str, list[tuple[str, str]]] = {}
    agents: list[str] = []
    in_agent_block = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = (x.strip() for x in line.split(":", 1))
        field = field.lower()
        if field == "user-agent":
            if not in_agent_block:
                agents = []
            agents.append(value.lower())
            groups.setdefault(value.lower(), [])
            in_agent_block = True
            continue
        in_agent_block = False
        if field in ("allow", "disallow") and value and agents:
            for ua in agents:
                groups[ua].append((field, value))
    return groups


def _allowed(groups: dict[str, list[tuple[str, str]]], path: str) -> bool:
    rules = groups.get(UA_TOKEN.lower(), groups.get("*", []))
    best: tuple[int, bool] | None = None
    for kind, pattern in rules:
        if _rule_regex(pattern).match(path):
            cand = (len(pattern), kind == "allow")
            if best is None or cand[0] > best[0] or (cand[0] == best[0] and cand[1]):
                best = cand
    return True if best is None else best[1]


def _load_robots(session: requests.Session) -> dict[str, list[tuple[str, str]]]:
    try:
        r = session.get(ROBOTS_URL, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise DeutscheBankError(f"robots.txt injoignable: {exc}") from exc
    if 400 <= r.status_code < 500:  # RFC 9309 : 4xx = pas de restriction
        return {}
    if r.status_code != 200:  # 5xx : RFC 9309 = tout interdit, on ne prend pas le risque
        raise DeutscheBankError(f"robots.txt HTTP {r.status_code}")
    return _parse_robots(r.text)


# --- Workday CXS ---

def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update(
        {"User-Agent": USER_AGENT, "Accept": "application/json", "Content-Type": "application/json"}
    )
    return s


def _post_jobs(session: requests.Session, facets: dict, offset: int, limit: int = PAGE_SIZE) -> dict:
    body = {"appliedFacets": facets, "limit": limit, "offset": offset, "searchText": ""}
    try:
        r = session.post(CXS_JOBS, json=body, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise DeutscheBankError(f"requête Workday échouée: {exc}") from exc
    if r.status_code != 200:
        raise DeutscheBankError(f"Workday HTTP {r.status_code} (offset={offset})")
    ctype = r.headers.get("Content-Type", "").lower()
    if "json" not in ctype:
        raise DeutscheBankError(f"content-type inattendu: {ctype!r}")
    try:
        data = r.json()
    except ValueError as exc:
        raise DeutscheBankError("JSON invalide") from exc
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("total"), int)
        or data["total"] < 0
        or not isinstance(data.get("jobPostings"), list)
    ):
        raise DeutscheBankError("schéma de réponse inattendu")
    return data


def _luxembourg_facet(data: dict, name: str = COUNTRY_NAME, required: bool = True) -> tuple[str, str, int] | None:
    for facet in data.get("facets") or []:
        if facet.get("facetParameter") != COUNTRY_FACET:
            continue
        for value in facet.get("values") or []:
            if value.get("descriptor") == name:
                if not value.get("id") or not isinstance(value.get("count"), int):
                    raise DeutscheBankError("facette Luxembourg mal formée")
                return COUNTRY_FACET, value["id"], value["count"]
    if not required:
        return None
    raise DeutscheBankError(f"facette {name} introuvable")


def _paginate(session: requests.Session, facets: dict, expected_total: int) -> list[dict]:
    items: list[dict] = []
    offset = 0
    total = -1
    for pages in range(MAX_PAGES):
        if pages:
            time.sleep(PAUSE_S)
        page = _post_jobs(session, facets, offset)
        if pages == 0:
            total = page["total"]
            if total != expected_total:
                raise DeutscheBankError(f"total {total} != compteur facette {expected_total}")
        elif page["total"] not in (total, 0):  # Workday: total seulement sur la page 1
            raise DeutscheBankError("total modifié pendant la pagination")
        batch = page["jobPostings"]
        if not batch:
            break
        items.extend(batch)
        offset += len(batch)
        if offset >= total:
            break
    else:
        raise DeutscheBankError("pagination: MAX_PAGES atteint")
    if len(items) != total:
        raise DeutscheBankError(f"{len(items)} offres reçues pour total={total}")
    return items


def _normalize(p: dict, country: str = "LU") -> dict:
    try:
        title, ext, loc = p["title"], p["externalPath"], p["locationsText"]
    except (KeyError, TypeError) as exc:
        raise DeutscheBankError(f"champ manquant dans une offre: {exc}") from exc
    if not all(isinstance(x, str) and x.strip() for x in (title, ext, loc)) or not ext.startswith("/job/"):
        raise DeutscheBankError("valeurs anormales dans une offre")
    req = next(
        (b for b in (p.get("bulletFields") or []) if isinstance(b, str) and re.fullmatch(r"R\d+", b)),
        None,
    )
    if not req:  # repli : id Workday en suffixe du path (_R123), puis path
        m = re.search(r"_(R\d+)(?:-\d+)?$", ext)
        req = m.group(1) if m else None
    return {
        "id": req or ext,
        "title": title.strip(),
        "location": loc.strip(),
        "country": country,
        "url": PUBLIC_BASE + ext,
    }


def is_internship(title: str) -> bool:
    return internship_filter.keep_internship(title)


def _fetch_all() -> tuple[list[dict], list[dict]]:
    """Retourne (toutes les offres LU + FR, stages LU + FR)."""
    with _session() as s:
        groups = _load_robots(s)
        if not _allowed(groups, urlsplit(CXS_JOBS).path):
            raise DeutscheBankError("robots.txt interdit l'endpoint Workday")

        first = _post_jobs(s, {}, 0, limit=1)
        if first["total"] == 0:
            raise DeutscheBankError("total global nul: anormal")
        facet_param, facet_id, lu_count = _luxembourg_facet(first)

        raw = [(p, "LU") for p in _paginate(s, {facet_param: [facet_id]}, lu_count)]
        fr = _luxembourg_facet(first, FRANCE_NAME, required=False)
        if fr and fr[2] > 0:
            time.sleep(PAUSE_S)
            raw += [(p, "FR") for p in _paginate(s, {fr[0]: [fr[1]]}, fr[2])]

    lu: list[dict] = []
    seen: set[str] = set()
    bad = 0
    for p, country in raw:
        try:
            item = _normalize(p, country)
        except DeutscheBankError as exc:
            bad += 1  # une offre mal formée n'invalide pas la source
            log.warning("offre ignorée: %s", exc)
            continue
        if item["id"] in seen:
            log.warning("doublon ignoré: %s", item["id"])
            continue
        seen.add(item["id"])
        lu.append(item)
    if bad and (not lu or bad * 2 > len(raw)):
        raise DeutscheBankError(f"Deutsche Bank: {bad}/{len(raw)} offres mal formées (structure changée ?)")

    stages = []
    for it in lu:
        if not is_internship(it["title"]):
            continue
        if not _allowed(groups, urlsplit(it["url"]).path):
            log.warning("robots.txt interdit %s, ignoré", it["url"])
            continue
        stages.append(it)
    return lu, stages


def fetch_deutschebank() -> list[dict]:
    """Stages Deutsche Bank au Luxembourg et en France (filtrés, toutes pages)."""
    _, stages = _fetch_all()
    return stages


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sys.stdout.reconfigure(encoding="utf-8")
    lu_all, stages_found = _fetch_all()
    print(f"stages LU: {len(stages_found)}")
    for st in stages_found[:3]:
        print(f"  {st['id']} | {st['title']} | {st['url']}")
    print(f"offres LU toutes categories: {len(lu_all)}")
