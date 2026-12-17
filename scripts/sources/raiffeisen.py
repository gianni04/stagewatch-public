"""Veille stages - Banque Raiffeisen Luxembourg.

Source : https://allaboutyourcareer.raiffeisen.lu (site carrieres Angular ; l'ancienne page www.raiffeisen.lu/en/banque/career
redirige vers ce site depuis la refonte, et la liste y est tronquee a 12 offres cote HTML). Les offres sont lues sur l'API
JSON:API publique que le site appelle lui-meme : /server/en/jsonapi/node/job (hors Disallow du robots.txt, lecture seule).
Chaque offre : title, path.alias (slug), drupal_internal__nid (id stable), field_list_worktime_name (« Stage », « Temps plein »...).
Filtre : type == "Stage" uniquement (alternance / CDI / temps plein exclus).
Robots : RFC 9309 (regle la plus longue gagne, 4xx = acces libre, 5xx = interdit).
"""
from __future__ import annotations

import logging
import re
from urllib.parse import urlsplit

import requests

log =logging.getLogger(__name__)

SITE = "https://allaboutyourcareer.raiffeisen.lu"
CAREER_URL = SITE + "/en/opportunities"
API_URL = SITE + "/server/en/jsonapi/node/job?filter%5Bstatus%5D=1&page%5Blimit%5D=50"
ROBOTS_URL = SITE + "/robots.txt"
USER_AGENT = "StageWatch/1.0 (personal job watch)"
ROBOTS_TOKEN = "stagewatch"
TIMEOUT = (5, 40)  # (connect, read) : le serveur met jusqu'a ~12 s a rendre la page (ReadTimeout a 15 s dans les logs)
COMPANY_LOCATION = "Luxembourg"  # non affiche par offre sur la page


# (d) champ « type de contrat » du site (pas le titre) : reste local
STAGE_TYPE_RX = re.compile(r"\b(stages?|stagiaires?|interns?|internships?|praktikant\w*|praktikum|praktika)\b", re.I)
KNOWN_TYPE_RX = re.compile(
    r"stage|stagiaire|intern|praktik|temps|full|part|cdi|cdd|alternance|apprenti|"
    r"permanent|fixed|contrat|vollzeit|teilzeit",
    re.I,
)


class StructureChanged(RuntimeError):
    """Le HTML ne contient plus le conteneur d'offres attendu."""


class PageTransitoire(requests.ConnectionError):
    """Page d'erreur / rendu degrade servi par le site (404 intermittent, page sans la liste d'offres).
    Sous-classe de ConnectionError : banks_scanner.fetch_with_retry la traite comme une erreur reseau
    (un nouvel essai espace de 5 s) au lieu d'un changement de structure."""




# --- robots.txt (RFC 9309) -------------------------------------------------

def _rule_regex(pattern: str) -> re.Pattern:
    anchored = pattern.endswith("$")
    core = pattern[:-1] if anchored else pattern
    body = ".*".join(re.escape(part) for part in core.split("*"))
    return re.compile("^" + body + ("$" if anchored else ""))


def _parse_robots(text: str, token: str) -> list[tuple[bool, re.Pattern, int]]:
    """Renvoie les regles (allow, regex, longueur) du groupe applicable au token."""
    groups: dict[str, list[tuple[bool, str]]] = {}
    agents: list[str] = []
    last_was_agent = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = (part.strip() for part in line.split(":", 1))
        field = field.lower()
        if field == "user-agent":
            if not last_was_agent:
                agents = []
            agents.append(value.lower())
            for agent in agents:
                groups.setdefault(agent, [])
            last_was_agent = True
            continue
        last_was_agent = False
        if field in ("allow", "disallow") and value:
            for agent in agents:
                groups[agent].append((field == "allow", value))
    chosen = groups.get(token.lower(), groups.get("*", []))
    return [(allow, _rule_regex(path), len(path)) for allow, path in chosen]


def _is_allowed(rules: list[tuple[bool, re.Pattern, int]], url: str) -> bool:
    parts = urlsplit(url)
    target = parts.path or "/"
    if parts.query:
        target += "?" + parts.query
    best_len, allowed = -1, True
    for allow, regex, length in rules:
        if regex.match(target) and (length > best_len or (length == best_len and allow)):
            best_len, allowed = length, allow
    return allowed


def _robots_rules(session: requests.Session) -> list[tuple[bool, re.Pattern, int]]:
    resp = session.get(ROBOTS_URL, timeout=TIMEOUT)
    code = resp.status_code
    if code == 200:
        return _parse_robots(resp.text, ROBOTS_TOKEN)
    if 400 <= code < 500 and code != 429:
        return []  # RFC 9309 2.3.1.3 : robots indisponible en 4xx -> acces non restreint
    raise RuntimeError(f"robots.txt indisponible (HTTP {code}) : crawl annule")


# --- parsing ----------------------------------------------------------------

def _clean(text: str) -> str:
    return " ".join(str(text or "").split())


def _parse_jobs(data: dict) -> list[dict]:
    """Offres Stage de la reponse JSON:API ; id = id de noeud Drupal (stable), ancien id (slug) migre via legacy_ids."""
    items = data.get("data") if isinstance(data, dict) else None
    count = (data.get("meta") or {}).get("count") if isinstance(data, dict) else None
    if not isinstance(items, list) or not isinstance(count, int):
        raise StructureChanged("Raiffeisen: reponse JSON:API inattendue (data/meta.count absents)")
    if count and len(items) != count:
        raise StructureChanged(f"Raiffeisen: {len(items)} offres lues pour meta.count={count} (pagination ?)")
    if not items:
        raise StructureChanged("Raiffeisen: 0 offre dans l'API (liste vide : anomalie)")
    offers: dict[str, dict] = {}
    readable = known = 0
    for it in items:
        title = _clean(it.get("title"))
        type_txt = _clean(it.get("field_list_worktime_name"))
        nid = it.get("drupal_internal__nid")
        alias = ((it.get("path") or {}).get("alias") or "").strip("/")
        if not title or not type_txt or not isinstance(nid, int) or not alias:
            log.warning("offre ignoree (titre, type, nid ou alias absent) : %s", str(it.get("title"))[:80])
            continue
        readable += 1
        if KNOWN_TYPE_RX.search(type_txt):
            known += 1
        if not STAGE_TYPE_RX.search(type_txt):
            continue
        offers.setdefault(str(nid), {"id": str(nid), "title": title, "location": COMPANY_LOCATION,
                                      "url": f"{SITE}/fr/{alias}", "legacy_ids": [alias]})
    if readable == 0:
        raise StructureChanged("aucune offre lisible (title + type + nid + alias)")
    if known == 0:
        raise StructureChanged("Raiffeisen: aucun type de contrat reconnu (libelles changes ?)")
    return list(offers.values())


# --- entree publique --------------------------------------------------------

def fetch_raiffeisen() -> list[dict]:
    with requests.Session() as session:
        session.headers["User-Agent"] = USER_AGENT
        session.headers["Accept"] = "application/vnd.api+json"
        rules = _robots_rules(session)
        if not _is_allowed(rules, API_URL):
            raise PermissionError("robots.txt interdit l'API des offres pour StageWatch")
        resp = session.get(API_URL, timeout=TIMEOUT)
        if resp.status_code == 404 or resp.status_code >= 500:  # rendu degrade / maintenance : transitoire
            raise PageTransitoire(f"Raiffeisen: HTTP {resp.status_code} transitoire sur l'API des offres")
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError:
            raise PageTransitoire("Raiffeisen: page transitoire (reponse non JSON), nouvel essai") from None
        return _parse_jobs(data)


if __name__ == "__main__":
    offers = fetch_raiffeisen()
    print(f"{len(offers)} stage(s)")
    for offer in offers[:3]:
        print(offer)
