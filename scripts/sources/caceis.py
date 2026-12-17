"""Fetch CACEIS internship offers located in Luxembourg and France.

Source: jobs.caceis.com (Talentsoft "offre-de-emploi/liste-offres.aspx").
Server-rendered HTML, no JavaScript needed. Filters are applied server-side
through the facets facet_Contract=579 (Stage) and facet_JobCountry=79,119
(79 = France, 119 = Luxembourg; comma-separated list works, ~100 offers = 2 pages of 50);
the same conditions are re-checked client-side as a guard. The finance-only filter
for France is applied by banks_scanner (scope.py), not here.
"""
from __future__ import annotations

import logging
import re
import ssl
import sys
import time
import urllib.robotparser
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://jobs.caceis.com"
LIST_PATH = "/offre-de-emploi/liste-offres.aspx"
LIST_URL = BASE + LIST_PATH
LIST_PARAMS = {"changefacet": "1", "facet_Contract": "579", "facet_JobCountry": "79,119"}
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) internship-watch/1.0"
HEADERS = {"User-Agent": USER_AGENT, "Accept-Language": "fr,en;q=0.8"}
TIMEOUT = (10, 30)  # (connect, read) seconds
MAX_PAGES = 10

log = logging.getLogger("caceis")


class _SystemCAAdapter(requests.adapters.HTTPAdapter):
    """Verification TLS conservee, mais via le magasin de certificats du systeme : jobs.caceis.com n'envoie pas son
    certificat intermediaire (Sectigo OV R36) et le bundle certifi de requests ne le connait pas
    (« unable to get local issuer certificate », constate le 2026-12-07) alors que le systeme le resout."""

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = ssl.create_default_context()
        super().init_poolmanager(*args, **kwargs)


def _robots_allows(session: requests.Session, url: str) -> bool:
    """Return True if robots.txt allows fetching url. Raises if robots.txt cannot be read."""
    try:
        resp = session.get(BASE + "/robots.txt", timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"robots.txt unreachable: {exc}") from exc
    if resp.status_code in (401, 403, 429) or resp.status_code >= 500:
        raise RuntimeError(f"robots.txt inaccessible (HTTP {resp.status_code})")
    rp = urllib.robotparser.RobotFileParser()
    if resp.status_code >= 400:  # 404 etc.: no restrictions published
        rp.parse([])
    else:
        rp.parse(resp.text.splitlines())
    return rp.can_fetch("*", url)


def _clean(text: str) -> str:
    return " ".join(text.split())


def _announced_total(soup: BeautifulSoup) -> int | None:
    """Parse the 'N offre(s)' counter shown above the results, if present."""
    box = soup.select_one(".ts-ol-pagination__title")
    if box is None:
        return None
    m = re.search(r"(\d+)\s*offre", box.get_text(" ", strip=True))
    return int(m.group(1)) if m else None


def fetch_caceis() -> list[dict]:
    """Return CACEIS internship offers in Luxembourg and France as dicts.

    Each dict: {"id": "caceis-<numeric id>", "title", "location", "url"}.
    Raises (PermissionError / RuntimeError / requests exceptions) on robots.txt
    refusal, network failure or unexpected markup; never returns [] silently.
    """
    items: list = []
    seen_hrefs: set[str] = set()
    announced = None
    with requests.Session() as session:
        session.headers.update(HEADERS)
        session.mount("https://", _SystemCAAdapter())
        if not _robots_allows(session, LIST_URL):
            raise PermissionError(f"BLOQUE robots.txt: {LIST_PATH}")
        for page in range(1, MAX_PAGES + 1):
            params = LIST_PARAMS if page == 1 else {**LIST_PARAMS, "page": str(page)}
            try:
                resp = session.get(LIST_URL, params=params, timeout=TIMEOUT)
                resp.raise_for_status()
            except requests.RequestException as exc:
                raise RuntimeError(f"CACEIS: page {page} illisible: {exc}") from exc
            soup = BeautifulSoup(resp.text, "html.parser")
            if announced is None:
                announced = _announced_total(soup)
                if announced is None:
                    raise RuntimeError("CACEIS: result counter not found, markup changed?")
            new = []
            for li in soup.select("li.ts-offer-list-item"):
                link = li.select_one("a.ts-offer-list-item__title-link")
                key = link.get("href") if link is not None else None
                if key and key in seen_hrefs:
                    continue
                if key:
                    seen_hrefs.add(key)
                new.append(li)
            if not new:
                break
            items.extend(new)
            if len(items) >= announced:
                break
            time.sleep(1)
    if announced != len(items):
        # facets ignored or pagination broken: never return a silently partial list
        raise RuntimeError(f"CACEIS: listing announces {announced} offers but {len(items)} parsed")

    offers: list[dict] = []
    seen: set[str] = set()
    for li in items:
        link = li.select_one("a.ts-offer-list-item__title-link")
        if link is None or not link.get("href"):
            continue
        m = re.search(r"_(\d+)\.aspx", link["href"])
        if m is None:
            continue
        offer_id = m.group(1)
        if offer_id in seen:
            continue
        # Description list order on the page: contract, country, city.
        parts = [_clean(x.get_text(" ", strip=True))
                 for x in li.select("ul.ts-offer-list-item__description li")]
        parts = [p for p in parts if p]
        if not parts or not parts[0].lower().startswith("stage"):
            continue
        if not {"Luxembourg", "France"} & set(parts[1:]):
            continue
        seen.add(offer_id)
        offers.append({
            "id": "caceis-" + offer_id,
            "title": _clean(link.get_text(" ", strip=True)),
            "location": ", ".join(dict.fromkeys(parts[1:])),
            "url": urljoin(BASE, link["href"]),
        })
    if items and not offers:  # le serveur filtre deja Stage + Luxembourg : tout ecarter = libelles changes
        raise RuntimeError(f"CACEIS: {len(items)} offres listees, 0 retenue (markup change ?)")
    return offers


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    result = fetch_caceis()
    print(f"CACEIS Luxembourg + France stages: {len(result)}")
    for offer in result[:3]:
        print(f"- {offer['title']} | {offer['url']}")
