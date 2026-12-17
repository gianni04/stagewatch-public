"""Veille stages JTC Group Luxembourg via jtcgroup.com/jobs/?location=280 (280 = Luxembourg - Bijou).

WordPress : filtre applique cote serveur ; conteneur #posts-wrapper, cartes a.card--job (lien /jobs/<slug>-<id>/,
titre .card__title, lieu b). robots.txt (lu le 2026-11-13) : Crawl-delay 10 -> UNE requete par passage ; si la liste
compte plusieurs pages (data-total-pages > 1, pagination en JS) on leve plutot que de rendre une liste incomplete.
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

URL = "https://www.jtcgroup.com/jobs/?location=280"
ID_RE = re.compile(r"-(\d+)/?$")


def fetch_jtc() -> list[dict]:
    soup = _get(_session(), URL)
    box = soup.select_one("#posts-wrapper")
    if box is None:
        raise RuntimeError("JTC: conteneur #posts-wrapper absent (structure changée ?)")
    pag = soup.select_one(".js-pagination[data-total-pages]")
    if pag and pag["data-total-pages"].isdigit() and int(pag["data-total-pages"]) > 1:
        raise RuntimeError("JTC: plus d'une page de résultats (pagination JS non gérée, Crawl-delay 10)")
    out = []
    for a in box.select('a.card--job[href*="/jobs/"]'):
        t = a.select_one(".card__title")
        if not t:
            raise RuntimeError("JTC: carte sans .card__title (structure changée ?)")
        title = _clean(t)
        b = a.select_one(".card__job-info b")
        loc = _clean(b) if b else ""
        m = ID_RE.search(a["href"])
        slug = a["href"].rstrip("/").rsplit("/", 1)[-1]
        if _is_stage(title) and is_luxembourg(loc):
            out.append({"id": m.group(1) if m else slug, "title": title, "location": loc, "url": a["href"]})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_jtc():
        print(job)
