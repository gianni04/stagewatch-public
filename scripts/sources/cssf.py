"""Veille de stages CSSF (careers.cssf.lu).

Source : https://careers.cssf.lu/en/all-jobs/?contract=22 (filtre serveur "Internship").
Lecture seule, sans login, sans contournement. robots.txt respecte (RFC 9309).

fetch_cssf() -> [{"id", "title", "location", "url"}, ...]
Leve CssfError si la page a change, si le reseau echoue ou si robots.txt interdit.
"""
from __future__ import annotations

import re
import time
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

try:
    from notify_telegram import detail_cache, save_detail_cache
except ImportError:  # lance seul : pas de cache
    def detail_cache(source, keys): return {}
    def save_detail_cache(source, cache): pass

BASE ="https://careers.cssf.lu"
LIST_URL = f"{BASE}/en/all-jobs/?contract=22"
# Pas d'email dans le UA : il partirait vers un service tiers.
UA = "CSSF-watch-bot/1.0 (veille personnelle de stages)"
ROBOTS_TOKEN = "cssf-watch-bot"
HEADERS = {"User-Agent": UA, "Accept-Language": "en"}
TIMEOUT = (5, 20)  # (connexion, lecture) en secondes
MAX_PAGES = 20
LOCATION = "Luxembourg"  # le site n'expose aucun champ lieu ; siege CSSF
DETAIL_DELAY_S = 0.5
_FULL_TITLES: dict[str, str] = {}  # id -> titre complet (1 requete par offre, une seule fois)


class CssfError(RuntimeError):
    """Page changee, reseau KO ou acces interdit."""


# ---------- robots.txt (RFC 9309 : groupe le plus specifique, regle la plus longue) ----------

def _select_rules(text: str) -> list[tuple[bool, str]]:
    groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
    agents: list[str] = []
    rules: list[tuple[bool, str]] = []
    in_rules = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = (x.strip() for x in line.split(":", 1))
        field = field.lower()
        if field == "user-agent":
            if in_rules:
                groups.append((agents, rules))
                agents, rules, in_rules = [], [], False
            agents.append(value.lower())
        elif field in ("allow", "disallow") and agents:
            in_rules = True
            if value:  # "Disallow:" vide = tout autorise, rien a ajouter
                rules.append((field == "allow", value))
    if agents:
        groups.append((agents, rules))

    specific = [r for a, r in groups if any(x != "*" and x in ROBOTS_TOKEN for x in a)]
    if specific:
        return specific[0]
    for a, r in groups:
        if "*" in a:
            return r
    return []


def _rule_matches(pattern: str, path: str) -> bool:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    rx = re.escape(body).replace(r"\*", ".*")
    return re.match("^" + rx + ("$" if anchored else ""), path) is not None


def _path_allowed(rules: list[tuple[bool, str]], path: str) -> bool:
    best: tuple[int, bool] | None = None
    for allow, pattern in rules:
        if _rule_matches(pattern, path):
            cand = (len(pattern), allow)
            if best is None or cand[0] > best[0] or (cand[0] == best[0] and allow):
                best = cand
    return True if best is None else best[1]


def _robots_rules() -> list[tuple[bool, str]]:
    try:
        r = requests.get(f"{BASE}/robots.txt", headers=HEADERS, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise CssfError(f"robots.txt injoignable : {e}") from e
    if r.status_code == 200:
        return _select_rules(r.text)
    if r.status_code in (401, 403, 429) or r.status_code >= 500:
        # Fail closed : on ne contourne pas un refus / limitation, on s'arrete.
        raise CssfError(f"robots.txt HTTP {r.status_code} : arret (fail closed)")
    return []  # autre 4xx : pas de restriction (RFC 9309 section 2.3.1.3)


def _check_allowed(rules: list[tuple[bool, str]], url: str) -> None:
    parts = urlsplit(url)
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    if not _path_allowed(rules, path):
        raise CssfError(f"interdit par robots.txt : {url}")


# ---------- parsing ----------

def _get(session: requests.Session, url: str) -> str:
    try:
        r = session.get(url, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise CssfError(f"reseau KO sur {url} : {e}") from e
    if r.status_code != 200:
        raise CssfError(f"HTTP {r.status_code} sur {url}")
    return r.text


def _parse_page(html: str, page_url: str) -> tuple[int, int, list[dict], str | None]:
    """Retourne (compteur annonce, nb cartes parsees, cartes stage, url page suivante)."""
    soup = BeautifulSoup(html, "html.parser")
    container = soup.select_one(".job-offers-list")
    if container is None:
        raise CssfError("conteneur .job-offers-list absent : page changee ?")
    counter = soup.select_one(".results-count")
    if counter is None:
        raise CssfError("compteur .results-count absent : page changee ?")
    m = re.search(r"\d+", counter.get_text(" "))
    if m is None:
        raise CssfError(f"compteur illisible : {counter.get_text(' ').strip()!r}")
    count = int(m.group(0))

    cards: list[dict] = []
    parsed = 0
    for a in container.select("a.job-offer"):
        title_el = a.select_one(".job-offer__title h3")
        contract_el = a.select_one(".job-offer__contract-type")
        href = a.get("href")
        if title_el is None or contract_el is None or not href:
            raise CssfError("carte d'offre mal formee : structure changee ?")
        parsed += 1
        url = urljoin(page_url, href)
        slug = urlsplit(url).path.strip("/").split("/")[-1].lower()
        if not slug:
            raise CssfError(f"slug vide pour {url}")
        title = " ".join(title_el.get_text(" ").split())
        contract = " ".join(contract_el.get_text(" ").split())
        if not re.search(r"\b(intern|internship|stage|stagiaire|praktikant\w*|praktikum|praktika)\b", f"{contract} {title}", re.I):
            continue  # hors stage
        cards.append({"id": slug, "title": title, "location": LOCATION, "url": url})

    nxt = soup.select_one('a[rel="next"], .pagination a.next, a.next')
    next_url = urljoin(page_url, nxt["href"]) if nxt is not None and nxt.get("href") else None
    return count, parsed, cards, next_url


def _expand_title(session: requests.Session, rules: list[tuple[bool, str]], offer: dict) -> None:
    """La liste tronque les longs titres (« ... ») : prend le titre complet de la page detail.

    Une requete par offre, mise en cache : en regime stable, zero requete supplementaire.
    Echec = on garde le titre tronque (cosmetique), jamais d'exception.
    """
    if not offer["title"].endswith(("...", "…")):
        return
    if offer["id"] not in _FULL_TITLES:
        try:
            _check_allowed(rules, offer["url"])
            time.sleep(DETAIL_DELAY_S)
            soup = BeautifulSoup(_get(session, offer["url"]), "html.parser")
            h1 = soup.find("h1")
            raw = h1.get_text(" ") if h1 is not None else (soup.title.get_text(" ") if soup.title else "")
            full = " ".join(raw.split()).removesuffix("– CSSF Careers").strip()
        except CssfError:
            return
        if not full:
            return
        _FULL_TITLES[offer["id"]] = full
    offer["title"] = _FULL_TITLES[offer["id"]]


_REF_RX = re.compile(r'<span class="label">Reference:</span>\s*([^<\s][^<]*?)\s*<')


def _add_references(session: requests.Session, rules: list[tuple[bool, str]], offers: list[dict]) -> None:
    """Le slug d'URL est numerote (-2, -3) donc reutilisable apres suppression d'une offre : id = reference|slug.
    La reference (« LM-STAGE-07 ») n'est que sur la fiche : lue une fois par offre (cache disque), ancien id migre."""
    cache = detail_cache("CSSF", [o["id"] for o in offers])
    for o in offers:
        slug = o["id"]
        if slug not in cache:
            _check_allowed(rules, o["url"])
            time.sleep(DETAIL_DELAY_S)
            m = _REF_RX.search(_get(session, o["url"]))
            if m is None:
                raise CssfError(f"reference introuvable sur {o['url']} : fiche changee ?")
            cache[slug] = {"ref": m.group(1).strip()}
        o["id"], o["legacy_ids"] = f"{cache[slug]['ref']}|{slug}", [slug]
    save_detail_cache("CSSF", cache)


# ---------- entree publique ----------

def fetch_cssf() -> list[dict]:
    rules = _robots_rules()
    session = requests.Session()
    session.headers.update(HEADERS)

    offers: list[dict] = []
    seen_pages: set[str] = set()
    url: str | None = LIST_URL
    expected: int | None = None
    parsed_total = 0
    pages = 0
    while url:
        pages += 1
        if pages > MAX_PAGES or url in seen_pages:
            raise CssfError(f"pagination anormale (page {pages}, {url})")
        seen_pages.add(url)
        _check_allowed(rules, url)
        count, parsed, cards, url = _parse_page(_get(session, url), url)
        if expected is None:
            expected = count
        parsed_total += parsed
        offers.extend(cards)

    if expected is None:
        raise CssfError("aucune page lue")
    if expected > 0 and parsed_total == 0:
        raise CssfError(f"compteur={expected} mais 0 carte parsee : page changee ?")
    if parsed_total != expected:
        raise CssfError(f"compteur={expected} != cartes parsees={parsed_total} : parsing partiel ?")

    if expected > 0 and not offers:  # la liste est deja filtree "Internship" cote serveur
        raise CssfError(f"{expected} offres annoncees mais aucune retenue comme stage : filtre casse ?")
    uniq: dict[str, dict] = {}
    for o in offers:
        uniq.setdefault(o["id"], o)
    for o in uniq.values():
        _expand_title(session, rules, o)
    out = list(uniq.values())
    _add_references(session, rules, out)
    return out


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(encoding="utf-8")
    result = fetch_cssf()
    print(f"{len(result)} stage(s) CSSF")
    for o in result[:3]:
        print(f"{o['title']} | {o['url']}")
