"""Wealins S.A. (Luxembourg) internship offers, read from the Foyer group public jobs list.

Source: https://groupe.foyer.lu/fr/jobs/postes-vacants
  - Official careers site of the Foyer group (Wealins is a Foyer group company).
    wealins.com has no careers page (no link, no sitemap entry).
  - JSON endpoint behind the public vacancies page (no login):
    https://groupe.foyer.lu/fr/api/jobsList/0/0/{WEALINS_COMPANY_ID}/{page}
    The company id is the Wealins value of the page's company filter.
  - Cumulative pagination: page N returns the first N*10 cards;
    "nothingMoreToDisplay" marks the last page.
  - Apply links are public offer pages on groupe.foyer.lu (not the ATS).

Robots: only groupe.foyer.lu is called. robots.txt is parsed per RFC 9309
(longest match wins, Allow wins ties, 4xx = no restriction, 5xx = error).
urllib.robotparser is not used.
"""
from __future__ import annotations

import os
import re
import sys
import unicodedata
import urllib.parse

import requests
from bs4 import BeautifulSoup
from internship_filter import is_internship, not_internship  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402

BASE = "https://groupe.foyer.lu"
WEALINS_COMPANY_ID = "5d0b4ef8b0ecf4000bf87a42"
LIST_TEMPLATE = BASE + "/fr/api/jobsList/0/0/" + WEALINS_COMPANY_ID + "/{page}"
UA = "wealins-stage-fetch/1.0"
TIMEOUT = (10, 30)  # (connect, read) seconds
MAX_PAGES = 30
MAX_REDIRECTS = 5

EXCLUDE_RX = re.compile(
    r"\b(alternan\w*|apprenti\w*|cdi|cdd)\b|duree (in)?determinee|job etudiant"
)
LU_LOCALITIES = {
    "leudelange", "luxembourg", "luxembourg-ville", "strassen", "bertrange",
    "esch-sur-alzette", "kirchberg", "findel", "howald", "hesperange", "contern",
    "munsbach", "niederanven", "dudelange", "differdange", "mamer", "sandweiler",
    "capellen", "steinsel", "kopstal", "belval", "senningerberg", "windhof",
    "bettembourg", "gasperich", "lu", "lux",
}


class WealinsError(RuntimeError):
    """Anomaly: source changed, HTTP error, or zero result without proof."""


class RobotsBlockedError(WealinsError):
    """Path disallowed by robots.txt. Endpoint is not called."""


# ---------- robots.txt (RFC 9309) ----------

def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _clean(text: str) -> str:
    return " ".join(text.split())


def _norm_path(path: str) -> str:
    return urllib.parse.quote(urllib.parse.unquote(path), safe="/?=&%:@!$'()*+,;~[]")


def _parse_robots(text: str) -> list[tuple[list[str], list[tuple[str, str]]]]:
    groups: list[tuple[list[str], list[tuple[str, str]]]] = []
    agents: list[str] = []
    rules: list[tuple[str, str]] = []
    seen_rule = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = line.split(":", 1)
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if seen_rule:
                groups.append((agents, rules))
                agents, rules, seen_rule = [], [], False
            agents.append(value.lower())
        elif field in ("allow", "disallow") and agents:
            seen_rule = True
            rules.append((field, value))
    if agents:
        groups.append((agents, rules))
    return groups


def _rules_for(groups, token: str) -> list[tuple[str, str]]:
    specific = [(len(a), r) for ag, r in groups for a in ag
                if a != "*" and token.lower().startswith(a)]
    if specific:
        best = max(n for n, _ in specific)
        return [rule for n, r in specific if n == best for rule in r]
    return [rule for ag, r in groups if "*" in ag for rule in r]


def _pattern_matches(pattern: str, path: str) -> bool:
    anchored = pattern.endswith("$")
    body = _norm_path(pattern[:-1] if anchored else pattern)
    regex = ".*".join(re.escape(part) for part in body.split("*"))
    return re.match(regex + ("$" if anchored else ""), path) is not None


def _is_allowed(rules: list[tuple[str, str]], path: str) -> bool:
    best_len, allowed = -1, True
    for kind, pattern in rules:
        if not pattern:  # empty Disallow/Allow = no rule
            continue
        if _pattern_matches(pattern, path):
            n = len(pattern)
            if n > best_len or (n == best_len and kind == "allow"):
                best_len, allowed = n, kind == "allow"
    return allowed


def _load_robots(session: requests.Session, origin: str):
    url = origin + "/robots.txt"
    for _ in range(MAX_REDIRECTS + 1):
        try:
            resp = session.get(url, timeout=TIMEOUT, allow_redirects=False)
        except requests.RequestException as exc:
            raise WealinsError(f"robots.txt injoignable sur {origin}: {exc}") from exc
        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location")
            if not location:
                raise WealinsError(f"redirection robots.txt sans Location sur {origin}")
            url = urllib.parse.urljoin(url, location)
            continue
        break
    else:
        raise WealinsError(f"trop de redirections robots.txt sur {origin}")
    if 400 <= resp.status_code < 500:
        return []  # RFC 9309: unavailable robots.txt = no restriction
    if resp.status_code != 200:
        raise WealinsError(f"robots.txt HTTP {resp.status_code} sur {origin}")
    if urllib.parse.urlsplit(url).path != "/robots.txt":
        raise WealinsError(f"robots.txt redirige vers {url}, pas un robots.txt")
    return _parse_robots(resp.content.decode("utf-8", errors="replace"))


def _get(session: requests.Session, url: str, gates: dict) -> requests.Response:
    parts = urllib.parse.urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    if origin not in gates:
        gates[origin] = _load_robots(session, origin)
    path = parts.path + (("?" + parts.query) if parts.query else "")
    if not _is_allowed(_rules_for(gates[origin], UA), _norm_path(path)):
        raise RobotsBlockedError(f"BLOQUE: {url} interdit par robots.txt ({origin})")
    try:
        resp = session.get(url, timeout=TIMEOUT, allow_redirects=False)
    except requests.RequestException as exc:
        raise WealinsError(f"requete echouee {url}: {exc}") from exc
    if resp.status_code != 200:
        raise WealinsError(f"HTTP {resp.status_code} sur {url} (redirection ou erreur inattendue)")
    return resp


# ---------- parsing ----------

def _parse_cards(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    cards = []
    for card in soup.select("div.job-card"):
        cid = (card.get("id") or "").strip()
        title_el = card.select_one(".job-card-title")
        city_el = card.select_one(".icon.city")
        type_el = card.select_one(".icon.employment-type")
        link = card.select_one('a[href*="/fr/jobs/postes-vacants/"]')
        logo = card.select_one('img[src*="logo-wealins"]')
        if not (cid and title_el and city_el and type_el and link):
            raise WealinsError(f"carte incomplete (id={cid!r})")
        if not re.fullmatch(r"[0-9a-f]{24}", cid):
            raise WealinsError(f"id inattendu: {cid!r}")
        if logo is None:
            raise WealinsError(f"carte sans logo Wealins malgre le filtre entreprise (id={cid})")
        url = urllib.parse.urljoin(BASE, link["href"])
        if url.rstrip("/").rsplit("/", 1)[-1] != cid:
            raise WealinsError(f"url {url} ne correspond pas a l'id {cid}")
        cards.append({
            "id": cid,
            "title": _clean(title_el.get_text(" ")),
            "location": _clean(city_el.get_text(" ")),
            "type": _clean(type_el.get_text(" ")),
            "url": url,
        })
    return cards


def _is_internship(job: dict) -> bool:
    title, kind = _fold(job["title"]), _fold(job["type"])
    if "candidatures spontanees" in title:
        return False  # annonce generique
    if not_internship(job["title"]) or EXCLUDE_RX.search(kind):  # EXCLUDE_RX : type de contrat du site (CDI, duree determinee...)
        return False
    return kind == "stage" or is_internship(job["title"])


def _is_luxembourg(location: str) -> bool:
    folded = _fold(location)
    return is_luxembourg(location) or "luxembourg" in folded or folded in LU_LOCALITIES


# ---------- public API ----------

def _scrape() -> tuple[list[dict], int]:
    """Return (sorted Wealins internship offers in Luxembourg, total Wealins offers reported)."""
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept": "application/json"})
    gates: dict = {}
    prev_ids: list[str] = []
    cards: list[dict] = []
    total = -1
    for page in range(1, MAX_PAGES + 1):
        resp = _get(session, LIST_TEMPLATE.format(page=page), gates)
        try:
            data = resp.json()
        except ValueError as exc:
            raise WealinsError(f"JSON invalide page {page}") from exc
        if (not isinstance(data, dict) or not isinstance(data.get("html"), str)
                or not isinstance(data.get("jobsCount"), int)
                or not isinstance(data.get("nothingMoreToDisplay"), bool)):
            raise WealinsError(f"schema JSON inattendu page {page}")
        total = data["jobsCount"]
        cards = _parse_cards(data["html"])
        ids = [c["id"] for c in cards]
        if len(set(ids)) != len(ids):
            raise WealinsError(f"ids dupliques page {page}")
        if not set(prev_ids) <= set(ids):
            raise WealinsError(f"pagination non cumulative page {page}: format change ?")
        prev_ids = ids
        if data["nothingMoreToDisplay"]:
            break
    else:
        raise WealinsError(f"plus de {MAX_PAGES} pages, abandon")

    if len(cards) != total:
        raise WealinsError(f"{len(cards)} cartes parsees pour {total} offres annoncees")

    if total <= 0:
        # 0 offre Wealins est frequent: on verifie que la liste globale Foyer n'est pas vide
        gdata = _get(session, BASE + "/fr/api/jobsList/0/0/0/1", gates)
        try:
            gtotal = gdata.json().get("jobsCount")
        except (ValueError, AttributeError) as exc:
            raise WealinsError("liste globale Foyer illisible") from exc
        if not isinstance(gtotal, int) or gtotal <= 0:
            raise WealinsError("jobsCount=0 pour Wealins et pour la liste globale: zero non prouve")
        return [], total
    if cards and not any(_is_luxembourg(c["location"]) for c in cards):
        raise WealinsError("aucune carte avec un lieu luxembourgeois reconnu: format du lieu change ?")
    stages = [
        {k: c[k] for k in ("id", "title", "location", "url")}
        for c in cards if _is_internship(c) and _is_luxembourg(c["location"])
    ]
    stages.sort(key=lambda j: j["id"])
    return stages, total


def fetch_wealins() -> list[dict]:
    """Return Wealins internship offers in Luxembourg as {"id","title","location","url"} dicts."""
    return _scrape()[0]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    first, total = _scrape()
    second = fetch_wealins()
    if [j["id"] for j in first] != [j["id"] for j in second]:
        raise WealinsError("ids differents entre deux appels")
    print(f"stages: {len(first)}")
    print(f"offres totales: {total}")
    for job in first[:3]:
        print(f"{job['title']} | {job['location']} | {job['url']}")
