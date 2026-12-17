"""Langham Hall - stages au Luxembourg (ATS Pinpoint, flux JSON public).

Source : https://careers.langhamhall.com/postings.json (feed public Pinpoint).
robots.txt : applique selon RFC 9309 (moteur propre, pas urllib.robotparser).
"""
import logging
import re
import sys
from urllib.parse import urlsplit

import requests
from internship_filter import is_internship, not_internship  # noqa: E402

log = logging.getLogger("langhamhall")

API_URL = "https://careers.langhamhall.com/postings.json"
PUBLIC_PREFIX = "https://careers.langhamhall.com/"
UA_TOKEN = "LanghamHallStageCheck"
HEADERS = {"User-Agent": f"{UA_TOKEN}/1.0", "Accept": "application/json, text/plain"}
TIMEOUT = (10, 30)

# (d) type d'emploi du site (champ API), pas le titre
EXCLUDED_EMPLOYMENT = {"apprenticeship", "temporary", "contract"}
LU_RE = re.compile(
    r"\b(luxembourg|kirchberg|munsbach|leudelange|belval|esch-sur-alzette|strassen|bertrange|howald"
    r"|senningerberg|findel|windhof|bettembourg|gasperich|contern|mamer|capellen|lu|lux)\b",
    re.IGNORECASE,
)

LAST_RUN: dict = {}
_ROBOTS_CACHE: dict = {}


# ---------- robots.txt (RFC 9309) ----------

def _parse_robots(text):
    """Retourne une liste de groupes (agents_lower, [(allow_bool, pattern)])."""
    groups = []
    cur_agents, cur_rules, last_was_agent = None, None, False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = line.split(":", 1)
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if not last_was_agent or cur_agents is None:
                cur_agents, cur_rules = [], []
                groups.append((cur_agents, cur_rules))
            cur_agents.append(value.lower())
            last_was_agent = True
            continue
        last_was_agent = False
        if field in ("allow", "disallow") and cur_agents is not None and value:
            cur_rules.append((field == "allow", value))
    return groups


def _select_rules(groups):
    """Groupe le plus spécifique pour notre token ; sinon groupe '*'."""
    best_len, chosen, star = 0, [], []
    token = UA_TOKEN.lower()
    for agents, rules in groups:
        for a in agents:
            if a == "*":
                star.extend(rules)
            elif a and a in token:
                if len(a) > best_len:
                    best_len, chosen = len(a), list(rules)
                elif len(a) == best_len:
                    chosen.extend(rules)
    return chosen if best_len else star


def _rule_matches(pattern, path):
    anchored = pattern.endswith("$")
    core = pattern[:-1] if anchored else pattern
    regex = "^" + "".join(".*" if c == "*" else re.escape(c) for c in core)
    if anchored:
        regex += "$"
    return re.match(regex, path) is not None


def _is_allowed(rules, path):
    """Règle la plus longue gagne ; Allow l'emporte à égalité ; aucune règle = autorisé."""
    best = None  # (longueur, allow)
    for allow, pattern in rules:
        if _rule_matches(pattern, path):
            length = len(pattern)
            if best is None or length > best[0] or (length == best[0] and allow):
                best = (length, allow)
    return True if best is None else best[1]


def _robots_groups(origin):
    if origin in _ROBOTS_CACHE:
        return _ROBOTS_CACHE[origin]
    url = origin + "/robots.txt"
    try:
        resp = requests.get(url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
    except requests.RequestException as exc:
        raise RuntimeError(f"robots.txt injoignable ({origin}): {exc}") from exc
    if 400 <= resp.status_code < 500:
        groups = []  # RFC 9309 : 4xx = pas de restriction
    elif resp.status_code == 200:
        groups = _parse_robots(resp.text)
    else:
        raise RuntimeError(f"robots.txt {origin}: HTTP {resp.status_code} (anomalie)")
    _ROBOTS_CACHE[origin] = groups
    return groups


def _check_robots(url):
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    if not _is_allowed(_select_rules(_robots_groups(origin)), path):
        raise PermissionError(f"BLOQUÉ: robots.txt de {origin} interdit {path}")


# ---------- fetch / filtre ----------

def _get_postings():
    _check_robots(API_URL)  # avant tout appel de l'endpoint
    try:
        resp = requests.get(API_URL, headers=HEADERS, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"Requête échouée {API_URL}: {exc}") from exc
    if resp.status_code == 403:
        raise PermissionError(f"BLOQUÉ: HTTP 403 sur {API_URL} (anti-bot probable)")
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} sur {API_URL}")
    if "json" not in resp.headers.get("Content-Type", ""):
        raise RuntimeError(f"Réponse non JSON: {resp.headers.get('Content-Type')}")
    try:
        payload = resp.json()
    except ValueError as exc:
        raise RuntimeError("JSON invalide") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise RuntimeError("Schéma inattendu: clé 'data' absente")
    return payload["data"]


def _location_name(posting):
    loc = posting.get("location")
    if not isinstance(loc, dict):
        return None  # offre sans lieu lisible : ignorée par l'appelant (log), pas de panne de la source
    return loc.get("name") or loc.get("city") or ""


def _is_lu_stage(posting, title, location):
    if not LU_RE.search(location):
        return False
    if posting.get("employment_type") in EXCLUDED_EMPLOYMENT or not_internship(title):
        return False
    return posting.get("employment_type") == "internship" or is_internship(title)  # employment_type : champ API du site


def fetch_langhamhall() -> list[dict]:
    data = _get_postings()
    if not data:
        raise RuntimeError("Flux vide: 0 offre au total, anomalie")

    seen_ids, seen_urls, stages = set(), set(), []
    located = 0
    for p in data:
        if not isinstance(p, dict):
            raise RuntimeError("Offre au format inattendu")
        pid, title, url = p.get("id"), p.get("title"), p.get("url")
        if pid in (None, "") or not isinstance(title, str) or not title.strip():
            raise RuntimeError(f"Offre incomplète: id={pid!r} title={title!r}")
        if not isinstance(url, str) or not url.startswith(PUBLIC_PREFIX):
            raise RuntimeError(f"Offre {pid}: URL inattendue {url!r}")
        if str(pid) in seen_ids or url in seen_urls:
            log.warning("Langham Hall: doublon ignoré id=%s url=%s", pid, url)
            continue
        seen_ids.add(str(pid))
        seen_urls.add(url)
        location = _location_name(p)
        if location is None:
            log.warning("Langham Hall: offre %s sans location lisible, ignorée", pid)
            continue
        title = title.strip()
        located += bool(location.strip())
        if _is_lu_stage(p, title, location):
            stages.append({
                "id": f"langhamhall-{pid}",
                "title": title,
                "location": "Luxembourg",
                "url": url,
            })

    # 0 offre au Luxembourg est legitime (bureaux dans plusieurs pays) : on ne leve que si aucun lieu n'est lu
    if located == 0:
        raise RuntimeError(f"aucun lieu renseigne sur {len(data)} offres: champ location change ?")
    stages.sort(key=lambda d: d["id"])
    LAST_RUN.clear()
    LAST_RUN.update({"total": len(data), "lux_stages": len(stages), "source": API_URL})
    if not stages:
        # Zéro prouvé : le total d'offres est consigné ci-dessous.
        # pas de sys.stderr.write : sous pythonw sys.stderr vaut None (AttributeError -> source en panne)
        log.info("0 stage LU sur %d offres totales (flux %s)", len(data), API_URL)
    return stages


if __name__ == "__main__":
    first = fetch_langhamhall()
    total = LAST_RUN["total"]
    second = fetch_langhamhall()
    if [d["id"] for d in first] != [d["id"] for d in second]:
        raise RuntimeError("Ids instables entre deux appels")
    print(f"Stages LU: {len(first)} | Offres totales: {total} | Ids stables: oui")
    for i, d in enumerate(first[:3], 1):
        print(f"{i}. {d['id']} | {d['title']} | {d['location']} | {d['url']}")
