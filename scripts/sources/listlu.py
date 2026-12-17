"""Veille stages LIST (Luxembourg Institute of Science and Technology) via list.lu/career/job-offers.

Page HTML rendue serveur (TYPO3), toutes les offres sur une seule page (pas de pagination constatee, 61 cartes
le 2026-11-12). Carte : div.lt-job-card ; titre p.weight--600 ; lieu .lt-job-card__location ; lien a[href*=skeeled]
-> https://app.skeeled.com/offer/c/<id>?lang=en (id = id Skeeled de l'offre, stable).
robots.txt : list.lu/robots.txt renvoie 404 (RFC 9309 : 4xx = pas de restriction).
Stage = titre commencant par le code « INT- » (code interne des stages LIST) ou mot de stage ; PhD / postdoc / CDI ecartes.
Requetes par passage : 1.
"""

from __future__ import annotations

import os
import re
import sys

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import is_internship, not_internship  # noqa: E402

URL = "https://www.list.lu/career/job-offers"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
# propre a LIST (institut de recherche) : post-doc / doctorat ne sont pas des stages
POSTDOC_RE = re.compile(r"post-?doc\w*|\bph\.?d\b|doctoral", re.I)
INT_CODE = re.compile(r"^\s*INT[-\s]?\d", re.I)
OFFER_ID = re.compile(r"/offer/c/([0-9a-f]{12,})", re.I)


def fetch_listlu() -> list[dict]:
    r = requests.get(URL, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = "utf-8"
    cards = BeautifulSoup(r.text, "html.parser").select("div.lt-job-card")
    if not cards:
        raise RuntimeError("LIST: aucune carte div.lt-job-card (structure changée ?)")
    out, parsed = [], 0
    for c in cards:
        t, loc, a = c.select_one("p.weight--600"), c.select_one(".lt-job-card__location"), c.select_one("a[href*=skeeled]")
        m = OFFER_ID.search(a.get("href", "")) if a else None
        if not (t and a and m):
            continue
        parsed += 1
        title = re.sub(r"\s+", " ", t.get_text(" ", strip=True))
        location = re.sub(r"\s+", " ", loc.get_text(" ", strip=True)) if loc else ""
        if not (INT_CODE.search(title) or is_internship(title)) or not_internship(title) or POSTDOC_RE.search(title):
            continue
        if not (is_luxembourg(location) or "belvaux" in location.lower()):  # Belvaux : absent de scope.py
            continue
        out.append({"id": m.group(1), "title": title, "location": location, "url": a["href"].replace("&show_description=true", "")})
    if not parsed:
        raise RuntimeError(f"LIST: {len(cards)} cartes mais aucune exploitable (titre/lien/id Skeeled absents)")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_listlu():
        print(job)
