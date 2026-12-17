"""Veille stages Baker Tilly Luxembourg via bakertilly.lu/en/careers/vacancies.

Site Craft CMS : liste = liens a[href*="/vacancies/"] avec h2 (titre) ; fiche /en/vacancies/<slug>. La page ne montre
ni lieu ni id d'entree Craft : id = slug normalise (stable_id ; ancien slug brut en legacy_ids), lieu = Luxembourg (cabinet
luxembourgeois, site .lu). La fiche « Trainee » a ete lue le 2026-11-12 : c'est un stage (« a large part of our interns... »,
Bachelor ou Master), pas un CDI graduate.
robots.txt (lu le 2026-11-12) : Disallow /cpresources/ /vendor/ /.env /cache/ ; /en/careers/vacancies n'est pas concerne.
Requetes par passage : 1.
"""

from __future__ import annotations

import os
import re
import sys
import unicodedata
from urllib.parse import unquote, urljoin

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

URL = "https://www.bakertilly.lu/en/careers/vacancies"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
LOCATION = "Luxembourg"


def stable_id(slug: str) -> str:
    """Le site n'expose ni reference ni id d'entree (verifie 2026-12-09 : fiche, og/canonical, formulaire) : seul le slug.
    Il varie sans que l'offre change : casse, accents, %-encodage. id = slug en minuscules ASCII decode ; le slug brut
    reste en legacy_ids s'il differe. Le suffixe numerique (trainee-2) est CONSERVE : sur Craft c'est une NOUVELLE entree
    (nouvelle cohorte), la fusionner ferait rater une vraie offre."""
    return unicodedata.normalize("NFKD", unquote(slug)).encode("ascii", "ignore").decode().lower().strip("-") or slug


def fetch_bakertilly() -> list[dict]:
    r = requests.get(URL, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = "utf-8"
    links = BeautifulSoup(r.text, "html.parser").select('a[href*="/vacancies/"]')
    if not links:
        raise RuntimeError("Baker Tilly: aucun lien /vacancies/ (structure changée ?)")
    out, parsed = [], 0
    for a in links:
        h = a.select_one("h2")
        slug = unquote(a["href"].rstrip("/").rsplit("/", 1)[-1])
        if not (h and slug):
            continue
        parsed += 1
        title = re.sub(r"\s+", " ", h.get_text(" ", strip=True))
        if keep_internship(title) and is_luxembourg(LOCATION):
            sid = stable_id(slug)
            out.append({"id": sid, "title": title, "location": LOCATION, "url": urljoin(URL, a["href"]),
                        "legacy_ids": [slug] if slug != sid else []})  # migration des anciens ids deja memorises
    if not parsed:
        raise RuntimeError("Baker Tilly: liens présents mais aucun titre h2 exploitable (structure changée ?)")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_bakertilly():
        print(job)
