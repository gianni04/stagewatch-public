"""Veille stages Lombard Odier (Luxembourg) via l'API CXS Workday.

fetch_lombardodier() -> list[dict] avec les cles id, title, location, url.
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

HOST = "lombardodier.wd3.myworkdayjobs.com"
SITE = "Lombard_Odier_Careers"
API_URL = f"https://{HOST}/wday/cxs/lombardodier/{SITE}/jobs"
PUBLIC_BASE = f"https://{HOST}/en-US/{SITE}"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
ROBOTS_PRODUCT = "stagewatch"
TIMEOUT = (10, 30)  # (connect, read) secondes
PAGE_SIZE = 20
MAX_PAGES = 50
PAGE_DELAY_S = 1.0

log = logging.getLogger(__name__)
REQ_ID_RE = re.compile(r"R\d{4,}")
PATH_REQ_RE = re.compile(r"_(R\d{4,})$")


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
    if resp.status_code != 200:
        raise RobotsDisallowed(f"robots.txt HTTP {resp.status_code}, on s'abstient")
    target = parts.path or "/"
    if parts.query:
        target += "?" + parts.query
    if not _robots_path_allowed(_parse_robots(resp.text), target):
        raise RobotsDisallowed(f"robots.txt interdit {target}")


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


def _find_luxembourg_facet(data: dict) -> tuple[str, int]:
    stack = list(data.get("facets") or [])
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        if node.get("facetParameter") == "locations":
            for value in node.get("values") or []:
                if (
                    isinstance(value, dict)
                    and value.get("descriptor") == "Luxembourg"
                    and isinstance(value.get("id"), str)
                ):
                    return value["id"], int(value.get("count") or 0)
        stack.extend(node.get("values") or [])
    raise RuntimeError("facette 'Luxembourg' introuvable dans la reponse Workday")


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


def _fetch_lu_postings() -> list[dict]:
    """Toutes les offres Luxembourg, toutes categories, toutes pages."""
    session = _session()
    try:
        _check_robots(session, API_URL)
        probe = _post_jobs(session, {}, offset=0, limit=1)
        lu_id, lu_count = _find_luxembourg_facet(probe)
        applied = {"locations": [lu_id]}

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
                    raw.append(_normalize(p))
                except (RuntimeError, AttributeError, TypeError) as exc:
                    bad += 1  # une offre mal formee n'invalide pas la source
                    log.warning("Lombard Odier: offre ignoree (%s)", exc)
            offset += len(page)
            if offset >= total:
                break
            time.sleep(PAGE_DELAY_S)
        else:
            raise RuntimeError(f"MAX_PAGES={MAX_PAGES} atteint sans fin de liste")
    finally:
        session.close()

    if total == 0 and lu_count > 0:
        raise RuntimeError(f"facette LU={lu_count} mais total filtre=0 (reponse incoherente)")
    if offset != total:
        raise RuntimeError(f"recu {offset} offres pour total={total}")
    if bad and not raw:
        raise RuntimeError(f"Lombard Odier: les {bad} offres sont mal formees (structure changee ?)")
    unique: dict[str, dict] = {}
    for posting in raw:
        unique.setdefault(posting["id"], posting)
    return list(unique.values())


def _is_intern_title(title: str) -> bool:
    return keep_internship(title)


def fetch_lombardodier() -> list[dict]:
    """Stages Luxembourg (titre intern/stage/trainee, hors alternance/CDI)."""
    stages = []
    for posting in _fetch_lu_postings():
        if _is_intern_title(posting["title"]):
            stages.append(
                {
                    "id": posting["id"],
                    "title": posting["title"],
                    "location": posting["location"],
                    "url": posting["url"],
                }
            )
    return stages


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    stages = fetch_lombardodier()
    lu_all = _fetch_lu_postings()
    print(f"Stages LU: {len(stages)} | offres LU toutes categories: {len(lu_all)}")
    for stage in stages[:3]:
        print(f"{stage['id']} | {stage['title']} | {stage['url']}")
    print("IDS:", ",".join(sorted(s["id"] for s in stages)))
