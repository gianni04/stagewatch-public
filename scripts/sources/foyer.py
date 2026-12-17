"""Foyer (Luxembourg) internship offers, read from the public jobs list.

Source: https://groupe.foyer.lu/fr/api/jobsList/{cat}/{activity}/{company}/{page}
  - JSON endpoint used by the public vacancies page (no login).
  - Cumulative pagination: page N returns the first N*10 cards.
  - ATS behind the "Envoyer mon CV" links: Skeeled (app.skeeled.com), not called here.

Robots: only groupe.foyer.lu is called. robots.txt is parsed per RFC 9309
(longest match wins, Allow wins ties, 4xx = no restriction, 5xx = error).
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
API_TEMPLATE = BASE + "/fr/api/jobsList/0/0/0/{page}"  # category/activity/company = all
UA = "foyer-stage-fetch/1.0"
TIMEOUT = (10, 30)  # (connect, read) seconds
MAX_PAGES = 30
MAX_REDIRECTS = 5

EXCLUDE_RX = re.compile(
    r"\b(alternan\w*|apprenti\w*|cdi|cdd)\b|duree (in)?determinee|job etudiant|student job"
)
LU_LOCALITIES = {
    "leudelange", "luxembourg", "luxembourg-ville", "strassen", "bertrange",
    "esch-sur-alzette", "kirchberg", "findel", "howald", "hesperange", "contern",
    "munsbach", "niederanven", "dudelange", "differdange", "mamer", "sandweiler",
    "capellen", "steinsel", "kopstal", "belval", "senningerberg", "windhof",
    "bettembourg", "gasperich", "lu", "lux",
}


class FoyerError(RuntimeError):
    """Anomaly: source changed, HTTP error, or zero result without proof."""


class RobotsBlockedError(FoyerError):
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
    specific = [(len(a), r) for ag, r in groups for a in ag if a != "*" and token.lower().startswith(a)]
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
            raise FoyerError(f"robots.txt injoignable sur {origin}: {exc}") from exc
        if resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location")
            if not location:
                raise FoyerError(f"redirection robots.txt sans Location sur {origin}")
            url = urllib.parse.urljoin(url, location)
            continue
        break
    else:
        raise FoyerError(f"trop de redirections robots.txt sur {origin}")
    if 400 <= resp.status_code < 500:
        return []  # RFC 9309: unavailable robots.txt = no restriction
    if resp.status_code != 200:
        raise FoyerError(f"robots.txt HTTP {resp.status_code} sur {origin}")
    if urllib.parse.urlsplit(url).path != "/robots.txt":
        raise FoyerError(f"robots.txt redirige vers {url}, pas un robots.txt")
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
        raise FoyerError(f"requete echouee {url}: {exc}") from exc
    if resp.status_code != 200:
        raise FoyerError(f"HTTP {resp.status_code} sur {url} (redirection ou erreur inattendue)")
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
        wealins = card.select_one('img[src*="logo-wealins"]') is not None
        if not (cid and title_el and city_el and type_el and link):
            raise FoyerError(f"carte incomplete (id={cid!r})")
        if not re.fullmatch(r"[0-9a-f]{24}", cid):
            raise FoyerError(f"id inattendu: {cid!r}")
        url = urllib.parse.urljoin(BASE, link["href"])
        if url.rstrip("/").rsplit("/", 1)[-1] != cid:
            raise FoyerError(f"url {url} ne correspond pas a l'id {cid}")
        cards.append({
            "id": cid,
            "title": _clean(title_el.get_text(" ")),
            "location": _clean(city_el.get_text(" ")),
            "type": _clean(type_el.get_text(" ")),
            "url": url,
            "wealins": wealins,
        })
    return cards


def _is_internship(job: dict) -> bool:
    title, kind = _fold(job["title"]), _fold(job["type"])
    if job["wealins"] or "candidatures spontanees" in title:
        return False  # Wealins -> wealins.py ; annonce generique
    if not_internship(job["title"]) or EXCLUDE_RX.search(kind):  # EXCLUDE_RX : type de contrat du site (CDI, duree determinee...)
        return False
    return kind == "stage" or is_internship(job["title"])


def _is_luxembourg(location: str) -> bool:
    folded = _fold(location)
    return is_luxembourg(location) or "luxembourg" in folded or folded in LU_LOCALITIES


# ---------- public API ----------

def _scrape() -> tuple[list[dict], int]:
    """Return (sorted internship offers in Luxembourg, total offers reported by the source)."""
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept": "application/json"})
    gates: dict = {}
    prev_ids: list[str] = []
    cards: list[dict] = []
    total = -1
    for page in range(1, MAX_PAGES + 1):
        resp = _get(session, API_TEMPLATE.format(page=page), gates)
        try:
            data = resp.json()
        except ValueError as exc:
            raise FoyerError(f"JSON invalide page {page}") from exc
        if (not isinstance(data, dict) or not isinstance(data.get("html"), str)
                or not isinstance(data.get("jobsCount"), int)
                or not isinstance(data.get("nothingMoreToDisplay"), bool)):
            raise FoyerError(f"schema JSON inattendu page {page}")
        total = data["jobsCount"]
        cards = _parse_cards(data["html"])
        ids = [c["id"] for c in cards]
        if len(set(ids)) != len(ids):
            raise FoyerError(f"ids dupliques page {page}")
        if not set(prev_ids) <= set(ids):
            raise FoyerError(f"pagination non cumulative page {page}: format change ?")
        prev_ids = ids
        if data["nothingMoreToDisplay"]:
            break
    else:
        raise FoyerError(f"plus de {MAX_PAGES} pages, abandon")

    if len(cards) != total:
        raise FoyerError(f"{len(cards)} cartes parsees pour {total} offres annoncees")

    if total > 0 and not any(_is_luxembourg(c["location"]) for c in cards):
        raise FoyerError("aucune carte avec un lieu luxembourgeois reconnu: format du lieu change ?")
    stages = [
        {k: c[k] for k in ("id", "title", "location", "url")}
        for c in cards if _is_internship(c) and _is_luxembourg(c["location"])
    ]
    if total <= 0:
        raise FoyerError("jobsCount=0: zero non prouve")
    stages.sort(key=lambda j: j["id"])
    return stages, total


def fetch_foyer() -> list[dict]:
    """Return Foyer internship offers in Luxembourg as {"id","title","location","url"} dicts."""
    return _scrape()[0]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    first, total = _scrape()
    second = fetch_foyer()
    if [j["id"] for j in first] != [j["id"] for j in second]:
        raise FoyerError("ids differents entre deux appels")
    print(f"stages: {len(first)}")
    print(f"offres totales: {total}")
    for job in first[:3]:
        print(f"{job['title']} | {job['url']}")
