"""BearingPoint Luxembourg : stages uniquement, source publique.

Source : flux JSON public (JSON Feed 1.1) du site carrieres Teamtailor
https://carrieresluxembourg.bearingpoint.com/jobs.json
Ce flux est annonce par le site lui-meme (/.well-known/api-catalog et
<link rel="alternate"> sur /jobs). robots.txt verifie avant tout appel.
"""
from __future__ import annotations

import json
import logging
import re
import sys
from urllib.parse import urlsplit

import requests
from internship_filter import keep_internship  # noqa: E402

LOG = logging.getLogger("bearingpoint")

HOST = "carrieresluxembourg.bearingpoint.com"
BASE = f"https://{HOST}"
FEED_PATH = "/jobs.json"
ROBOTS_PATH = "/robots.txt"
USER_AGENT = "BearingPointStageFetcher/1.0"
PRODUCT_TOKEN = "bearingpointstagefetcher"
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 30
MAX_REDIRECTS = 5

JOB_URL_RE = re.compile(rf"^{re.escape(BASE)}/jobs/(\d+)-[^/?#]+$")

_last_stats: dict = {}


class BearingPointError(RuntimeError):
    """Anomalie : reseau, HTTP, format ou robots.txt inattendu."""


class BearingPointBlocked(BearingPointError):
    """Chemin interdit par robots.txt : BLOQUE, endpoint non appele."""


# ---------- robots.txt (RFC 9309) ----------

def _parse_robots(text: str) -> list[tuple[set[str], list[tuple[str, str]]]]:
    groups: list[tuple[set[str], list[tuple[str, str]]]] = []
    agents: set[str] = set()
    rules: list[tuple[str, str]] = []
    in_rules = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if in_rules:
                groups.append((agents, rules))
                agents, rules, in_rules = set(), [], False
            agents.add(value.lower())
        elif key in ("allow", "disallow"):
            if not agents:
                continue
            in_rules = True
            if value:
                rules.append((key, value))
    if agents:
        groups.append((agents, rules))
    return groups


def _effective_rules(groups) -> list[tuple[str, str]]:
    # Groupe specifique au product token si present, sinon groupe(s) "*" fusionnes.
    specific = [g for g in groups if any(a and a != "*" and a in PRODUCT_TOKEN for a in g[0])]
    chosen = specific or [g for g in groups if "*" in g[0]]
    rules: list[tuple[str, str]] = []
    for _, rs in chosen:
        rules.extend(rs)
    return rules


def _pattern_match(pattern: str, path: str) -> bool:
    anchored = pattern.endswith("$")
    core = pattern[:-1] if anchored else pattern
    rx = "".join(".*" if c == "*" else re.escape(c) for c in core)
    return re.match("^" + rx + ("$" if anchored else ""), path) is not None


def _is_allowed(rules: list[tuple[str, str]], path: str) -> bool:
    # Regle la plus longue gagne ; a egalite de longueur, Allow l'emporte.
    best = None
    for kind, pattern in rules:
        if _pattern_match(pattern, path):
            cand = (len(pattern), kind == "allow")
            if best is None or cand > best:
                best = cand
    return best is None or best[1]


def _robots_rules(session: requests.Session) -> list[tuple[str, str]]:
    url = BASE + ROBOTS_PATH
    try:
        r = session.get(url, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT), allow_redirects=True)
    except requests.RequestException as exc:
        raise BearingPointError(f"robots.txt injoignable ({exc}): exception levee") from exc
    if 400 <= r.status_code < 500:
        LOG.info("robots.txt HTTP %s : pas de restriction (RFC 9309)", r.status_code)
        return []
    if r.status_code >= 500:
        raise BearingPointError(f"robots.txt HTTP {r.status_code}: exception levee (RFC 9309)")
    if r.status_code != 200:
        raise BearingPointError(f"robots.txt HTTP {r.status_code} inattendu")
    return _effective_rules(_parse_robots(r.text))


# ---------- feed + parsing ----------

def _get_feed(session: requests.Session) -> list:
    rules = _robots_rules(session)
    if not _is_allowed(rules, FEED_PATH):
        raise BearingPointBlocked(f"BLOQUE: {FEED_PATH} interdit par robots.txt de {HOST}")
    try:
        r = session.get(
            BASE + FEED_PATH,
            timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
            headers={"Accept": "application/feed+json, application/json;q=0.9"},
        )
    except requests.RequestException as exc:
        raise BearingPointError(f"requete feed echouee: {exc}") from exc
    if r.status_code != 200:
        raise BearingPointError(f"feed HTTP {r.status_code}")
    if urlsplit(r.url).hostname != HOST:
        raise BearingPointError(f"redirection hors host: {r.url}")
    ctype = r.headers.get("Content-Type", "")
    if "json" not in ctype:
        raise BearingPointError(f"content-type inattendu: {ctype!r}")
    try:
        data = json.loads(r.content.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise BearingPointError("JSON invalide") from exc
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise BearingPointError("feed sans items: anomalie")
    return items


def _is_lu(posting: dict) -> bool:
    locs = posting.get("jobLocation")
    if isinstance(locs, dict):
        locs = [locs]
    if not isinstance(locs, list) or not locs:
        raise BearingPointError("jobLocation manquant")
    for loc in locs:
        addr = loc.get("address", {}) if isinstance(loc, dict) else {}
        if str(addr.get("addressCountry", "")).strip().upper() in ("LU", "LUX", "LUXEMBOURG"):
            return True
    return False


def _collect() -> tuple[list[dict], int]:
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    session.max_redirects = MAX_REDIRECTS
    items = _get_feed(session)

    stages: list[dict] = []
    seen: set[str] = set()
    lu_total = bad = 0
    for idx, item in enumerate(items):
        try:
            if not isinstance(item, dict):
                raise BearingPointError(f"item {idx} non objet")
            title = str(item.get("title") or "").strip()
            url = str(item.get("url") or "").strip()
            posting = item.get("_jobposting") or {}
            if not title or not url or not isinstance(posting, dict):
                raise BearingPointError(f"item {idx} incomplet")
            m = JOB_URL_RE.match(url)
            if not m:
                raise BearingPointError(f"URL de poste inattendue: {url}")
            job_id = f"bearingpoint-lu-{m.group(1)}"
            if job_id in seen:
                raise BearingPointError(f"id duplique: {job_id}")
            lu = _is_lu(posting)
        except BearingPointError as exc:
            bad += 1  # un item atypique n'invalide pas la source (majorite en echec : leve plus bas)
            LOG.warning("item ignore: %s", exc)
            continue
        seen.add(job_id)
        if not lu:
            continue
        lu_total += 1
        if keep_internship(title):
            stages.append({"id": job_id, "title": title, "location": "Luxembourg", "url": url})

    if bad * 2 > len(items):
        raise BearingPointError(f"{bad} items illisibles sur {len(items)}: structure changee ?")
    if lu_total == 0:
        raise BearingPointError("0 offre LU dans le flux: anomalie (verifier le flux)")
    stages.sort(key=lambda d: d["id"])
    _last_stats.update(lu_total=lu_total, stages=len(stages))
    LOG.info("%d stage(s) LU sur %d offre(s) LU (toutes categories)", len(stages), lu_total)
    return stages, lu_total


def fetch_bearingpoint() -> list[dict]:
    """Renvoie les stages LU : dicts {id, title, location, url}.

    Leve BearingPointBlocked si robots.txt interdit le feed, BearingPointError
    sur toute anomalie. Le nombre total d'offres LU est dans _last_stats["lu_total"].
    """
    stages, _ = _collect()
    return stages


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        first = fetch_bearingpoint()
        total = _last_stats["lu_total"]
        second = fetch_bearingpoint()
    except BearingPointBlocked as exc:
        print(exc)
        return 2
    if [d["id"] for d in first] != [d["id"] for d in second]:
        raise BearingPointError("ids differents entre deux appels")
    print(f"Stages LU : {len(first)}")
    print(f"Offres LU toutes categories : {total}")
    for d in first[:3]:
        print(f"  - {d['id']} | {d['title']} | {d['url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
