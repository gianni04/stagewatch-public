"""Veille stages Ocorian Luxembourg via ocorian.com/careers/search?job_location_=240 (240 = Luxembourg).

Drupal : cartes article.c-job-card, lien a[href^="/job/"] (id = slug), titre = texte du lien, chips u-chip (departement,
lieu, contrat). Pagination Drupal (lien rel=next) suivie, 5 pages max, 1 s entre deux requetes.
robots.txt (lu le 2026-11-13) : Disallow /search/ seulement ; /careers/search n'est pas concerne.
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

URL = "https://www.ocorian.com/careers/search?keyword=&job_location_=240"
MAX_PAGES = 5


def fetch_ocorian() -> list[dict]:
    s = _session()
    url, out, parsed = URL, [], 0
    for page in range(MAX_PAGES):
        if page:
            time.sleep(1)
        soup = _get(s, url)
        for c in soup.select("article.c-job-card"):
            a = c.select_one('a[href^="/job/"]')
            if not a:
                continue
            parsed += 1
            title = _clean(a)
            chips = [_clean(x) for x in c.select(".u-chip")]
            loc = next((x for x in chips if is_luxembourg(x)), "")
            if loc and _is_stage(title):
                out.append({"id": a["href"].rstrip("/").rsplit("/", 1)[-1], "title": title, "location": loc, "url": urljoin(URL, a["href"])})
        nxt = soup.select_one('a[rel="next"], li.pager__item--next a')
        if not nxt:
            break
        url = urljoin(URL, nxt["href"])
    else:  # MAX_PAGES atteint alors qu'une page suivante existe : liste partielle -> erreur
        raise RuntimeError(f"Ocorian: MAX_PAGES={MAX_PAGES} atteint, page suivante encore presente")
    if not parsed:
        raise RuntimeError("Ocorian: aucune carte article.c-job-card avec lien /job/ (structure changée ?)")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_ocorian():
        print(job)
