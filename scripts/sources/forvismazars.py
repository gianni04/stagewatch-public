"""Veille stages Forvis Mazars (Luxembourg) via l'API CXS Workday.

fetch_forvismazars() -> list[dict] avec les cles id, title, location, url.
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
from internship_filter import is_internship, not_internship  # noqa: E402

log = logging.getLogger(__name__)

HOST = "mazarslu.wd3.myworkdayjobs.com"
SITE = "Forvis_Mazars"
API_URL = f"https://{HOST}/wday/cxs/mazarslu/{SITE}/jobs"
PUBLIC_BASE = f"https://{HOST}/en-US/{SITE}"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
ROBOTS_PRODUCT = "stagewatch"
TIMEOUT = (10, 30)  # (connect, read) secondes
PAGE_SIZE = 20
MAX_PAGES = 50
PAGE_DELAY_S = 1.0

# Titres de stage. "praktikant" = stagiaire en allemand (ex. "Praktikant*in in der Wirtschaftspruefung").
# Facette Workday "Job Type" : valeur "Intern (Fixed Term) (Trainee)" observee.
INTERN_FACET_RE = re.compile(r"intern|trainee|praktik|stage|stagiaire", re.IGNORECASE)
REQ_ID_RE = re.compile(r"[A-Z]{1,5}\d{4,}")
PATH_REQ_RE = re.compile(r"_([A-Z]{1,5}\d{4,})(?:-\d+)?$")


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


def _facet_values(data: dict, facet_param: str, wanted, allow_empty: bool = False) -> list[tuple[str, str, int]]:
    """Valeurs (id, descriptor, count) de la facette `facet_param` ; leve si la facette est absente
    (ou, sauf allow_empty, si aucune valeur ne correspond)."""
    found: list[tuple[str, str, int]] = []
    present = False
    stack = list(data.get("facets") or [])
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        if node.get("facetParameter") == facet_param:
            present = True
            for value in node.get("values") or []:
                if not isinstance(value, dict):
                    continue
                desc = value.get("descriptor")
                if isinstance(desc, str) and wanted(desc) and isinstance(value.get("id"), str):
                    found.append((value["id"], desc, int(value.get("count") or 0)))
        stack.extend(node.get("values") or [])
    if not present or (not found and not allow_empty):
        raise RuntimeError(f"facette {facet_param!r} absente de la reponse Workday")
    return found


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


def _paginate(session: requests.Session, applied: dict) -> tuple[int, list[dict]]:
    """Toutes les offres pour `applied`, toutes pages. Retourne (total annonce, offres)."""
    raw: list[dict] = []
    bad = 0
    total: int | None = None
    offset = 0
    for _ in range(MAX_PAGES):
        data = _post_jobs(session, applied, offset=offset, limit=PAGE_SIZE)
        if total is None:
            total = data["total"]
        elif data["total"] not in (total, 0):
            # Workday renvoie total=0 sur certaines pages suivantes (observe), d'ou la tolerance.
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
                log.warning("Forvis Mazars: offre ignoree (%s)", exc)
        offset += len(page)
        if offset >= total:
            break
        time.sleep(PAGE_DELAY_S)
    else:
        raise RuntimeError(f"MAX_PAGES={MAX_PAGES} atteint sans fin de liste")
    if offset != total:
        raise RuntimeError(f"recu {offset} offres pour total={total}")
    if bad and bad > len(raw):  # plus de la moitie mal formee : structure changee
        raise RuntimeError(f"Forvis Mazars: {bad}/{bad + len(raw)} offres mal formees (structure changee ?)")
    return total, raw


def _fetch_all() -> tuple[list[dict], set[str]]:
    """(toutes offres LU toutes categories, ids LU de la facette Intern)."""
    session = _session()
    try:
        _check_robots(session, API_URL)
        probe = _post_jobs(session, {}, offset=0, limit=1)
        lu_id, _, lu_count = _facet_values(probe, "locations", lambda d: d == "Luxembourg")[0]
        intern_ids = [
            vid for vid, _, _ in _facet_values(probe, "workerSubType", lambda d: bool(INTERN_FACET_RE.search(d)),
                         allow_empty=True)  # aucune valeur Intern dans le tenant : repli sur le filtre titre
        ]

        lu_total, lu_raw = _paginate(session, {"locations": [lu_id]})
        if lu_total != lu_count:
            raise RuntimeError(f"compteur LU incoherent: facette={lu_count} liste={lu_total}")
        if lu_total == 0:
            raise RuntimeError("0 offre LU : reponse suspecte, aucune sortie silencieuse")

        intern_lu: set[str] = set()
        if intern_ids:
            _, intern_raw = _paginate(session, {"locations": [lu_id], "workerSubType": intern_ids})
            intern_lu = {p["id"] for p in intern_raw}
    finally:
        session.close()

    unique: dict[str, dict] = {}
    for posting in lu_raw:
        unique.setdefault(posting["id"], posting)
    if not intern_lu <= unique.keys():
        raise RuntimeError(f"offres Intern hors liste LU: {sorted(intern_lu - unique.keys())}")
    return list(unique.values()), intern_lu


def _is_stage(title: str, intern_subtype: bool) -> bool:
    if not_internship(title):
        return False
    return intern_subtype or is_internship(title)


def fetch_forvismazars() -> list[dict]:
    """Stages Luxembourg (titre stage/intern/trainee/praktikant ou type Intern, hors alternance/CDI/CDD)."""
    lu_all, intern_lu = _fetch_all()
    stages = []
    for posting in lu_all:
        if _is_stage(posting["title"], posting["id"] in intern_lu):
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
    first = fetch_forvismazars()
    second = fetch_forvismazars()
    ids_first = sorted(s["id"] for s in first)
    ids_second = sorted(s["id"] for s in second)
    if ids_first != ids_second:
        print(f"ERREUR: ids differents entre deux appels: {ids_first} vs {ids_second}", file=sys.stderr)
        sys.exit(1)
    lu_all, _ = _fetch_all()
    print(f"Stages LU: {len(first)} | offres LU toutes categories: {len(lu_all)}")
    for stage in first[:3]:
        print(f"{stage['id']} | {stage['title']} | {stage['url']}")
    print("IDS:", ",".join(ids_first))
