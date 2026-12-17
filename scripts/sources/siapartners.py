"""Veille stages Sia Partners Luxembourg via sia-partners.com/en/opportunities?country=lu&page=N (Drupal, 10 par page).

Liste : li.item_result, titre p.title_result, lieu p.adress, lien a[href*="/career/"] (id = slug). Pagination : lien
« Next page » suivi, 5 pages max, 1 s entre deux requetes (page=0 est la premiere).
robots.txt (lu le 2026-11-13) : /search interdit ; /en/opportunities n'est pas concerne.
"""

from __future__ import annotations

import os
import re
import sys
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)


def _get(s: requests.Session, url: str) -> BeautifulSoup:
    r = s.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = "utf-8"
    return BeautifulSoup(r.text, "html.parser")


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT})
    return s


def _clean(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True))


def _is_stage(txt: str) -> bool:
    return keep_internship(txt)

URL = "https://www.sia-partners.com/en/opportunities?country=lu&page=0"
MAX_PAGES = 5


def fetch_siapartners() -> list[dict]:
    s = _session()
    url, out, parsed = URL, [], 0
    for page in range(MAX_PAGES):
        if page:
            time.sleep(1)
        soup = _get(s, url)
        for li in soup.select("li.item_result"):
            a = li.select_one('a[href*="/career/"]')
            t = li.select_one(".title_result")
            if not (a and t):
                continue
            parsed += 1
            title = _clean(t)
            adr = li.select_one(".adress")
            loc = _clean(adr) if adr else ""
            if _is_stage(title) and is_luxembourg(loc):
                out.append({"id": a["href"].rstrip("/").rsplit("/", 1)[-1], "title": title, "location": loc, "url": urljoin(URL, a["href"])})
        nxt = next((a for a in soup.select('a[href*="page="]') if "next" in a.get_text(" ", strip=True).lower()), None)
        if not nxt:
            break
        url = urljoin(URL, nxt["href"])
    else:  # MAX_PAGES atteint alors qu'une page suivante existe : liste partielle -> erreur
        raise RuntimeError(f"Sia Partners: MAX_PAGES={MAX_PAGES} atteint, page suivante encore presente")
    if not parsed:
        raise RuntimeError("Sia Partners: aucune offre li.item_result (structure changée ?)")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_siapartners():
        print(job)
