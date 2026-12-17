"""Veille stages Elvinger Hoss Prussen via elvingerhoss.lu/join-us/opportunities.

Drupal : liste = liens a[href*="/join-us/opportunities/<slug>"] (id = slug) avec h3 (titre) et puces li (« for our
Luxembourg office » / « for our Hong Kong office »). Une offre sans bureau nomme est lue comme Luxembourg (cabinet
luxembourgeois) ; un bureau nomme hors Luxembourg est ecarte. Une seule page.
robots.txt (lu le 2026-11-13) : /search/, /admin/, /core/ interdits ; /join-us/opportunities n'est pas concerne.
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

URL = "https://www.elvingerhoss.lu/join-us/opportunities"


def fetch_elvingerhoss() -> list[dict]:
    soup = _get(_session(), URL)
    links = soup.select('a[href*="/join-us/opportunities/"]')
    if not links:
        raise RuntimeError("Elvinger Hoss: aucun lien /join-us/opportunities/<slug> (structure changée ?)")
    out, parsed = [], 0
    for a in links:
        h = a.select_one("h3")
        slug = a["href"].rstrip("/").rsplit("/", 1)[-1]
        if not (h and slug):
            continue
        parsed += 1
        title = _clean(h)
        office = " ".join(_clean(li) for li in a.select("li") if "office" in li.get_text().lower())
        loc = office or "Luxembourg"
        if _is_stage(title) and is_luxembourg(loc):
            out.append({"id": slug, "title": title, "location": loc, "url": urljoin(URL, a["href"])})
    if not parsed:
        raise RuntimeError("Elvinger Hoss: liens présents mais aucun titre h3 exploitable (structure changée ?)")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_elvingerhoss():
        print(job)
