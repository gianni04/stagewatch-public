"""Fetch Indosuez Wealth Management internship offers located in Luxembourg.

Source: jobs.ca-indosuez.com (Talentsoft "offre-de-emploi/liste-offres.aspx").
Server-rendered HTML, no JavaScript needed. Filters are applied server-side
with the site's own facet ids, read from its home-page search form (2026-10-14):
  facet_Contract=579    "Internship/Trainee"
  facet_JobCountry=119,79  "Luxembourg" + "France" (79 ; filtre métier FR : banks_scanner)
The same conditions are re-checked client-side as a guard.

Raises on robots.txt refusal, network failure, missing results container,
unparseable card, a counter that disagrees with the cards parsed, or facets not
echoed in the page <title> ("Pays : ...Luxembourg / Type de contrat : Stage").
Returns [] only when the site itself reports zero results AND the unfiltered
listing still shows offers (real zero vs broken facet / dead site).
"""
from __future__ import annotations

import logging
import re
import sys
import urllib.robotparser
from urllib.parse import urljoin

import os

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_france, is_luxembourg  # noqa: E402

# (d) type de contrat de la carte (facette serveur contrat 579), pas un titre : reste local
CONTRACT_RE = re.compile(r"(stage|intern|praktik)", re.I)

BASE = "https://jobs.ca-indosuez.com"
LIST_PATH = "/offre-de-emploi/liste-offres.aspx"
LIST_URL = BASE + LIST_PATH
LIST_PARAMS = {"changefacet": "1", "facet_Contract": "579", "facet_JobCountry": "119,79"}  # 119 Luxembourg, 79 France (liste multi-valeurs, 0 requête de plus)
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) internship-watch/1.0"
HEADERS = {"User-Agent": USER_AGENT, "Accept-Language": "fr,en;q=0.8"}
TIMEOUT = (10, 30)  # (connect, read) seconds
MAX_PAGES = 30
CONTAINER_SELECTORS = ("#listing-resultat", ".ts-ol-container-list-results")
NEXT_TEXTS = {"suivant", "next", ">", "»", "›"}

LU_RE = re.compile(
    r"luxembourg|kirchberg|munsbach|leudelange|belval|esch-sur-alzette|strassen|"
    r"bertrange|howald|senningerberg|findel|windhof|bettembourg|gasperich|contern|"
    r"mamer|capellen",
    re.I,
)

FR_RE = re.compile(r"\bFrance\b|\bParis\b|La D[ée]fense|Lyon|Marseille|Lille|Bordeaux|Toulouse|Nantes|Strasbourg|Nice\b|Courbevoie|Puteaux", re.I)
log = logging.getLogger("indosuez")


def _clean(text: str) -> str:
    return " ".join(text.split())


def _robots(session: requests.Session) -> urllib.robotparser.RobotFileParser:
    """Load robots.txt. Raises if it cannot be read (no silent 'allowed')."""
    try:
        resp = session.get(BASE + "/robots.txt", timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"Indosuez: robots.txt unreachable: {exc}") from exc
    if resp.status_code in (401, 403, 429) or resp.status_code >= 500:
        raise RuntimeError(f"Indosuez: robots.txt inaccessible (HTTP {resp.status_code})")
    rp = urllib.robotparser.RobotFileParser()
    if resp.status_code >= 400:  # 404: no robots.txt published, no restrictions
        rp.parse([])
    else:
        rp.parse(resp.text.splitlines())
    return rp


def _get_page(session: requests.Session, rp: urllib.robotparser.RobotFileParser,
              url: str, params: dict | None) -> BeautifulSoup:
    if not rp.can_fetch("*", url):
        raise PermissionError(f"Indosuez: BLOQUE robots.txt: {url}")
    resp = session.get(url, params=params, timeout=TIMEOUT)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "html.parser")


def _results_container(soup: BeautifulSoup):
    for selector in CONTAINER_SELECTORS:
        el = soup.select_one(selector)
        if el is not None:
            return el
    raise RuntimeError("Indosuez: results container absent, markup changed?")


def _announced_total(soup: BeautifulSoup) -> int | None:
    """'Nombre de resultats : N offre(s)' counter. The empty-result block counts as 0."""
    box = soup.select_one(".ts-ol-pagination__title")
    if box is not None:
        m = re.search(r"(\d+)\s*offre", box.get_text(" ", strip=True))
        if m:
            return int(m.group(1))
    if soup.select_one(".listing-offres-sansresultat") is not None:
        return 0
    return None


def _check_facets_echoed(soup: BeautifulSoup) -> None:
    """The page <title> repeats the applied facets; if they are missing the filter is broken."""
    title = _clean(soup.title.get_text(" ", strip=True)).casefold() if soup.title else ""
    if "luxembourg" not in title or "stage" not in title:
        raise RuntimeError(f"Indosuez: facets Luxembourg/Stage not applied (title={title!r})")


def _next_url(soup: BeautifulSoup, current: str) -> str | None:
    """Absolute URL of the next results page, or None on the last page."""
    for a in soup.select("a[href]"):
        href = a["href"].strip()
        if not href or href.lower().startswith("javascript:"):
            continue  # postback-only links cannot be followed; the count check catches gaps
        rel = a.get("rel") or []
        in_pager = a.find_parent(class_=re.compile(r"ts-ol-pagination")) is not None
        text = _clean(a.get_text(" ", strip=True)).lower()
        if "next" in rel or (in_pager and text in NEXT_TEXTS):
            url = urljoin(current, href)
            return None if url == current else url
    return None


def _parse_card(li) -> dict:
    link = li.select_one("a.ts-offer-list-item__title-link")
    if link is None or not link.get("href"):
        raise RuntimeError("Indosuez: offer card without title link, markup changed?")
    m = re.search(r"_(\d+)\.aspx", link["href"])
    if m is None:
        raise RuntimeError(f"Indosuez: offer id not found in {link['href']!r}")
    # Description list order on the page: contract, then location(s).
    parts = [_clean(x.get_text(" ", strip=True))
             for x in li.select("ul.ts-offer-list-item__description li")]
    parts = [p for p in parts if p]
    contract = next((p for p in parts if CONTRACT_RE.match(p)), parts[0] if parts else "")
    places = list(parts)
    if contract in places:
        places.remove(contract)  # ne pas dépendre de la position du contrat
    return {
        "id": "indosuez-" + m.group(1),
        "title": _clean(link.get_text(" ", strip=True)),
        "url": urljoin(BASE, link["href"]),
        "contract": contract,
        "places": places,
    }


def _is_target(offer: dict) -> bool:
    """Les facettes serveur (contrat 579, pays LU+FR) font foi : on garde toute carte renvoyée
    (la lecture positionnelle du contrat/lieu ne doit jamais faire rater une offre). Garde-fou : warning si divergence."""
    is_internship = bool(CONTRACT_RE.match(offer["contract"]))
    in_scope_place = any(
        LU_RE.search(p) or FR_RE.search(p) or is_luxembourg(p) or is_france(p)
        or p.strip().upper() in ("LU", "LUX", "FR", "FRA")
        for p in offer["places"]
    )
    if not (is_internship and in_scope_place):
        log.warning("Indosuez: carte hors heuristique locale mais retenue (facettes serveur): %s", offer["id"])
    return True


def fetch_indosuez() -> list[dict]:
    """Return Indosuez internship offers in Luxembourg, all result pages.

    Each dict: {"id": "indosuez-<numeric id>", "title", "location", "url"}.
    Raises on robots refusal, network failure, missing container, unparseable
    card or counter/cards mismatch. Never exits the process.
    """
    collected: list[dict] = []
    announced: int | None = None
    with requests.Session() as session:
        session.headers.update(HEADERS)
        rp = _robots(session)
        url, params = LIST_URL, LIST_PARAMS
        visited = {LIST_URL}
        for _ in range(MAX_PAGES):
            soup = _get_page(session, rp, url, params)
            params = None  # next-page links carry their own query string
            _results_container(soup)
            if url == LIST_URL and announced is None:
                _check_facets_echoed(soup)
            total = _announced_total(soup)
            if total is None:
                raise RuntimeError("Indosuez: result counter not found and no empty-result block")
            if announced is None:
                announced = total
            elif total != announced:
                raise RuntimeError(f"Indosuez: counter changed between pages ({announced} -> {total})")
            cards = soup.select("li.ts-offer-list-item")
            collected.extend(_parse_card(li) for li in cards)
            nxt = _next_url(soup, url)
            if nxt is None:
                break
            if nxt in visited:
                raise RuntimeError(f"Indosuez: pagination loops on {nxt}")
            visited.add(nxt)
            url = nxt
        else:
            raise RuntimeError(f"Indosuez: more than {MAX_PAGES} result pages")
        if announced == 0:
            # Cross-check a real zero: the unfiltered listing must still have offers.
            # Fresh session: the site keeps the last search (facets) in the session cookie.
            with requests.Session() as fresh:
                fresh.headers.update(HEADERS)
                unfiltered_soup = _get_page(fresh, rp, LIST_URL, None)
            _results_container(unfiltered_soup)
            if not _announced_total(unfiltered_soup):
                raise RuntimeError("Indosuez: 0 filtered offers and 0 (or unreadable) unfiltered: site broken?")

    if len(collected) != announced:
        raise RuntimeError(
            f"Indosuez: listing announces {announced} offers but {len(collected)} parsed")
    ids = [o["id"] for o in collected]
    if len(set(ids)) != len(ids):
        raise RuntimeError("Indosuez: duplicate offer ids across result pages")

    offers: list[dict] = []
    for o in collected:
        if not _is_target(o):
            continue
        offers.append({
            "id": o["id"],
            "title": o["title"],
            "location": ", ".join(dict.fromkeys(o["places"])),
            "url": o["url"],
        })
    log.info("Indosuez: %d offers announced, %d parsed, %d kept", announced, len(collected), len(offers))
    return offers


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    result = fetch_indosuez()
    print(f"Indosuez Luxembourg stages: {len(result)}")
    for offer in result[:3]:
        print(f"- {offer['title']} | {offer['url']}")
