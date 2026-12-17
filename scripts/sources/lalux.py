"""Veille stages LALUX Assurances via lalux.lu/fr/jobs.

HTML TYPO3 : cartes article.lax-newsCard, lien a[href*="/jobs/detail/"], titre h3, badge de contrat .badge.
Id : la liste n'expose pas d'uid ; la fiche detail porte l'uid TYPO3 numerique de la page (<main data-uid="2525">).
On le lit sur la fiche des seuls stages retenus (1 requete + pause 1 s par stage) ; repli sur le slug si absent.
robots.txt (lu le 2026-11-12) : Disallow sdk/* et /typo3/ ; /fr/jobs n'est pas concerne.
Lieu : LALUX = Leudelange / Luxembourg.
"""

from __future__ import annotations

import os
import re
import sys
import time

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

LIST_URL = "https://www.lalux.lu/fr/jobs"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
LOCATION = "Leudelange, Luxembourg"


def _get(s: requests.Session, url: str) -> BeautifulSoup:
    r = s.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = "utf-8"
    return BeautifulSoup(r.text, "html.parser")


def fetch_lalux() -> list[dict]:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT})
    soup = _get(s, LIST_URL)
    cards = soup.select("article.lax-newsCard")
    if not cards:
        raise RuntimeError("LALUX: aucune carte article.lax-newsCard (structure changée ?)")
    stages, parsed = [], 0
    for c in cards:
        a = c.select_one('a[href*="/jobs/detail/"]')
        h = c.select_one("h3")
        if not (a and h):
            continue
        parsed += 1
        title = re.sub(r"\s+", " ", h.get_text(" ", strip=True))
        txt = title + " " + " ".join(b.get_text(" ", strip=True) for b in c.select(".badge"))
        if keep_internship(txt):
            stages.append((title, a["href"]))
    if not parsed:
        raise RuntimeError("LALUX: aucune carte exploitable (titre h3 / lien /jobs/detail/ absents)")
    out = []
    for title, url in stages:
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        time.sleep(1)
        main = _get(s, url).select_one("main[data-uid]")
        uid = (main.get("data-uid") or "").strip() if main else ""
        if is_luxembourg(LOCATION):
            out.append({"id": uid if uid.isdigit() else slug, "title": title, "location": LOCATION, "url": url})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_lalux():
        print(job)
