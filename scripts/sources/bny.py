"""Veille stages BNY (The Bank of New York Mellon) Luxembourg.

ATS reel : Oracle Recruiting Cloud (Candidate Experience), site BNY-Careers,
hote eofe.fa.us2.oraclecloud.com. Endpoint REST public utilise par le site
carriere (aucun login, aucun cookie).

fetch_bny() -> list[dict] avec les cles id, title, location, url.
Leve une exception sur reponse anormale (jamais de [] silencieux).
Aucun sys.exit dans le code de fetch.
"""

from __future__ import annotations

import http.client
import json
import logging
import re
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from internship_filter import keep_internship  # noqa: E402

log = logging.getLogger(__name__)

HOST = "eofe.fa.us2.oraclecloud.com"
SITE = "BNY-Careers"
REST_PATH = "/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
REST_BASE = f"https://{HOST}{REST_PATH}"
ROBOTS_URL = f"https://{HOST}/robots.txt"
PUBLIC_BASE = f"https://{HOST}/hcmUI/CandidateExperience/en/sites/{SITE}/job/"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
ROBOTS_PRODUCT = "stagewatch"
TIMEOUT_S = 30  # timeout reseau par requete (urllib: valeur unique)
PAGE_SIZE = 50
MAX_PAGES = 50
PAGE_DELAY_S = 1.0
FOREIGN_MIN_READ = 4  # garde-fou "facette cassee" : pas avant 4 offres lues
LU_FACET_NAME = "Luxembourg"
LU_COUNTRY_CODE = "LU"



class RobotsDisallowed(RuntimeError):
    """robots.txt interdit le chemin (BLOQUE) ou est indisponible (5xx)."""


# ---------- HTTP ----------


def _http_get(url: str, accept: str) -> tuple[int, str, bytes]:
    """GET avec timeout. Renvoie (status, content-type, body) pour tout statut HTTP."""
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "User-Agent": USER_AGENT,
            "Accept": accept,
            "REST-Framework-Version": "4",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()
    except urllib.error.HTTPError as exc:
        body = exc.read() if exc.fp is not None else b""
        ctype = exc.headers.get("Content-Type", "") if exc.headers else ""
        return exc.code, ctype, body
    except (OSError, http.client.HTTPException) as exc:
        raise RuntimeError(f"requete echouee vers {urlsplit(url).netloc}: {exc}") from exc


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
        # Valeur vide = pas de regle (RFC 9309 : Disallow vide = tout autorise).
        if field in ("allow", "disallow") and value and agents:
            for agent in agents:
                groups[agent].append((field == "allow", value))
    return groups


def _rule_regex(pattern: str) -> re.Pattern[str]:
    anchored = pattern.endswith("$")
    core = pattern[:-1] if anchored else pattern
    body = ".*".join(re.escape(part) for part in core.split("*"))
    return re.compile("^" + body + ("$" if anchored else ""))


def _select_group(groups: dict[str, list[tuple[bool, str]]]) -> str | None:
    best: str | None = None
    for agent in groups:
        # agent vide ou "*" exclus : "" est sous-chaine de tout.
        if agent and agent != "*" and agent in ROBOTS_PRODUCT:
            if best is None or len(agent) > len(best):
                best = agent
    if best is None and "*" in groups:
        best = "*"
    return best


def _path_allowed(groups: dict[str, list[tuple[bool, str]]], target: str) -> bool:
    chosen = _select_group(groups)
    if chosen is None:
        return True
    best: tuple[int, bool] | None = None
    for allow, pattern in groups[chosen]:
        if _rule_regex(pattern).match(target):
            key = (len(pattern), allow)  # plus longue regle; a egalite, Allow gagne
            if best is None or key > best:
                best = key
    return True if best is None else best[1]


def _load_robots() -> dict[str, list[tuple[bool, str]]]:
    status, _, body = _http_get(ROBOTS_URL, "text/plain, */*;q=0.1")
    if 400 <= status < 500:
        return {}  # RFC 9309 : 4xx = pas de restriction
    if status != 200:
        raise RobotsDisallowed(f"robots.txt HTTP {status} sur {HOST}, on s'abstient")
    return _parse_robots(body.decode("utf-8", errors="replace"))


def _assert_allowed(groups: dict[str, list[tuple[bool, str]]], target: str) -> None:
    if not _path_allowed(groups, target):
        raise RobotsDisallowed(f"BLOQUE: robots.txt interdit {target}")


# ---------- API Oracle Recruiting (Candidate Experience) ----------


def _get_json(query: str, groups: dict[str, list[tuple[bool, str]]]) -> dict:
    """Premier element de 'items' (la reponse ORC enveloppe tout dans items[0])."""
    _assert_allowed(groups, f"{REST_PATH}?{query}")  # verifie AVANT tout appel
    status, ctype, body = _http_get(f"{REST_BASE}?{query}", "application/json")
    if status != 200:
        raise RuntimeError(f"ATS HTTP {status}: {body[:200]!r}")
    if "json" not in ctype.lower():
        raise RuntimeError(f"reponse ATS non JSON: {ctype!r}")
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise RuntimeError("JSON ATS invalide") from exc
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items or not isinstance(items[0], dict):
        keys = list(data)[:10] if isinstance(data, dict) else type(data).__name__
        raise RuntimeError(f"schema ATS inattendu: {keys}")
    return items[0]


def _global_total(groups: dict[str, list[tuple[bool, str]]]) -> int:
    """Nombre total d'offres BNY (tous pays), pour prouver qu'un 0 Luxembourg n'est pas un site casse."""
    head = _get_json(
        f"onlyData=true&finder=findReqs;siteNumber={SITE},limit=1,offset=0,sortBy=POSTING_DATES_DESC",
        groups,
    )
    tot = head.get("TotalJobsCount")
    if not isinstance(tot, int) or isinstance(tot, bool):
        raise RuntimeError(f"TotalJobsCount global inattendu: {tot!r}")
    return tot


def _find_lu_facet_id(groups: dict[str, list[tuple[bool, str]]], name: str = LU_FACET_NAME) -> int | None:
    """ID de la facette pays 'Luxembourg' ou 'France' (recherche mot-cle, facette locations)."""
    query = (
        "onlyData=true"
        f"&finder=findReqs;siteNumber={SITE},keyword={name}"
        ",facetsList=LOCATIONS%3BLOCATIONS_0%3BLOCATIONS_1%3BLOCATIONS_2%3BLOCATIONS_3"
        ",limit=1,offset=0,sortBy=POSTING_DATES_DESC"
    )
    first = _get_json(query, groups)
    facets = first.get("locationsFacet")
    values = facets.get("items") if isinstance(facets, dict) else None
    if not isinstance(values, list):
        raise RuntimeError("schema locationsFacet inattendu")
    ids = {
        v["Id"]
        for v in values
        if isinstance(v, dict) and v.get("Name") == name and isinstance(v.get("Id"), int)
    }
    if not ids and first.get("TotalJobsCount") == 0 and _global_total(groups) > 0:
        return None  # vrai zero: le site a des offres mais aucune a Luxembourg
    if not ids and name != LU_FACET_NAME:
        return None  # pas de facette France : BNY n'a aucune offre en France
    if len(ids) != 1:
        raise RuntimeError(f"facette '{name}' introuvable ou ambigue: {sorted(ids)}")
    return ids.pop()


def _list_query(facet_id: int, offset: int) -> str:
    return (
        "onlyData=true&expand=requisitionList.secondaryLocations"
        f"&finder=findReqs;siteNumber={SITE},selectedLocationsFacet={facet_id}"
        f",limit={PAGE_SIZE},offset={offset},sortBy=POSTING_DATES_DESC"
    )


def _normalize(req: dict, name: str = LU_FACET_NAME, code: str = LU_COUNTRY_CODE) -> dict | None:
    """Offre normalisée, ou None si le site la classe hors du pays de la facette (ignorée, avec un warning)."""
    rid = req.get("Id")
    if isinstance(rid, int) and not isinstance(rid, bool):
        rid = str(rid)
    title = req.get("Title")
    location = req.get("PrimaryLocation")
    country = req.get("PrimaryLocationCountry")
    if not isinstance(rid, str) or not rid.isdigit():
        raise RuntimeError(f"identifiant requisition inattendu: {rid!r}")
    if not all(isinstance(x, str) and x.strip() for x in (title, location)):
        raise RuntimeError(f"requisition {rid} incomplete: {str(req)[:200]}")
    if country != code and name not in location:
        log.warning("BNY: requisition %s hors %s malgre la facette (%r), ignoree", rid, name, location)
        return None
    return {
        "id": rid,
        "title": title.strip(),
        "location": location.strip(),
        "url": PUBLIC_BASE + rid,
    }


def _scan_lu(name: str = LU_FACET_NAME, code: str = LU_COUNTRY_CODE) -> tuple[list[dict], int]:
    """Toutes les offres Luxembourg, toutes categories.

    Renvoie (offres uniques, total annonce par l'ATS).
    """
    groups = _load_robots()
    facet_id = _find_lu_facet_id(groups, name)
    if facet_id is None:
        return [], 0

    raw: list[dict] = []
    foreign = 0  # offres hors pays malgre la facette (mal classees par le site)
    total: int | None = None
    offset = 0
    for _ in range(MAX_PAGES):
        head = _get_json(_list_query(facet_id, offset), groups)
        page_total = head.get("TotalJobsCount")
        if not isinstance(page_total, int) or isinstance(page_total, bool):
            raise RuntimeError(f"TotalJobsCount inattendu: {page_total!r}")
        if total is None:
            total = page_total
        elif page_total != total:
            raise RuntimeError(f"total instable entre pages: {total} puis {page_total}")
        block = head.get("requisitionList")
        items = block.get("items") if isinstance(block, dict) else None
        if not isinstance(items, list):
            raise RuntimeError("schema requisitionList inattendu")
        if not items:
            if offset < total:
                raise RuntimeError(f"page vide a offset={offset} alors que total={total}")
            break
        norm = [_normalize(r, name, code) for r in items]
        foreign += sum(1 for n in norm if n is None)
        raw.extend(n for n in norm if n is not None)
        offset += len(items)
        if offset >= FOREIGN_MIN_READ and foreign * 2 > offset:  # (seulement apres FOREIGN_MIN_READ offres lues) majorite hors pays : la facette ne marche plus, on ne devine pas
            raise RuntimeError(f"{foreign} offres hors {name} sur {offset} malgre la facette: facette cassee ?")
        if offset >= total:
            break
        time.sleep(PAGE_DELAY_S)
    else:
        raise RuntimeError(f"MAX_PAGES={MAX_PAGES} atteint sans fin de liste")

    if total is None:
        raise RuntimeError("aucune reponse ATS exploitable")
    if total == 0 and _global_total(groups) <= 0:
        raise RuntimeError("0 offre LU et 0 offre globale: site ou API change ?")
    if len(raw) + foreign != total:
        raise RuntimeError(f"recu {len(raw) + foreign} offres pour total={total}")
    unique: dict[str, dict] = {}
    for posting in raw:
        unique.setdefault(posting["id"], posting)
    return list(unique.values()), total


def _is_stage_title(title: str) -> bool:
    return keep_internship(title)


def fetch_bny() -> list[dict]:
    """Stages BNY Luxembourg (titre intern/stage/trainee, hors alternance/CDI/CDD)."""
    postings, _ = _scan_lu()
    try:  # France : meme API, facette pays « France » (filtre métier FR : banks_scanner) ; +2-3 requêtes
        postings += _scan_lu("France", "FR")[0]
    except RuntimeError as exc:  # robots/robustesse : la France ne fait pas tomber le Luxembourg
        log.error("BNY France ignorée, offres LU conservées: %s", exc)
    stages = [
        {
            "id": p["id"],
            "title": p["title"],
            "location": p["location"],
            "url": p["url"],
        }
        for p in postings
        if _is_stage_title(p["title"])
    ]
    ids = [s["id"] for s in stages]
    if len(set(ids)) != len(ids):
        raise RuntimeError("ids de stages dupliques")
    return sorted(stages, key=lambda s: int(s["id"]))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    stages_1 = fetch_bny()
    stages_2 = fetch_bny()
    ids_1 = [s["id"] for s in stages_1]
    ids_2 = [s["id"] for s in stages_2]
    if ids_1 != ids_2:
        raise RuntimeError(f"ids instables entre deux appels: {ids_1} vs {ids_2}")
    _, lu_total = _scan_lu()
    print(f"Stages LU: {len(stages_1)} | offres LU toutes categories: {lu_total}")
    for stage in stages_1[:3]:
        print(f"{stage['id']} | {stage['title']} | {stage['url']}")
    print("IDS:", ",".join(ids_1))
