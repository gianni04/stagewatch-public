"""Guidecom (portails jobs.guidecom.de/jobportal/<portail>/) : page liste viewAusschreibungen.html (HTML serveur).

robots.txt de l'hôte : « Disallow: / » sauf /jobportal/*/viewAusschreibungen.html, viewAusschreibung/*.html, rss, sitemap.xml
et alleAusschreibungen : seule la page liste autorisée est lue (jamais la racine du portail, qui répond 401).
Chaque carte porte son titre, son lien (id = 2026-047) et son lieu (<standorte>) ; on ne garde que les lieux LU/FR."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, lu_or_fr, stages  # noqa: E402

PAGE = "https://jobs.guidecom.de/jobportal/{portal}/viewAusschreibungen.html"
CARD_RE = re.compile(r'<div class="row overviewRow[^"]*"[^>]*>(.*?)(?=<div class="row overviewRow|<footer|</body>)', re.S)
LINK_RE = re.compile(r'<a class="card-title-a"\s+href="(?P<url>[^"]*/viewAusschreibung/(?P<id>[^"/]+)\.html)"\s*>\s*<h5[^>]*>(?P<title>.*?)</h5>', re.S)
LOC_RE = re.compile(r"<standorte[^>]*>(.*?)</standorte>", re.S)


def parse_guidecom(text: str, portal: str, entity: str) -> list[dict]:
    """Offres LU/FR de la page liste. Lève si la structure est inconnue (ni cartes ni conteneur de liste vide)."""
    if 'id="container-ausschreibungen"' not in text:
        raise RuntimeError(f"Guidecom {portal}: conteneur de liste absent (structure changée ?)")
    out = []
    for card in CARD_RE.findall(text):
        link, loc = LINK_RE.search(card), LOC_RE.search(card)
        if not link or not loc:
            raise RuntimeError(f"Guidecom {portal}: carte sans titre/lieu (structure changée ?)")
        place = clean(loc.group(1))
        if lu_or_fr(place):
            out.append({"id": link.group("id"), "title": clean(link.group("title")), "location": place, "url": link.group("url"), "entity": entity})
    return out


def list_guidecom(portal: str, entity: str) -> list[dict]:
    return parse_guidecom(get(PAGE.format(portal=portal), f"Guidecom {portal}").text, portal, entity)


def fetch_guidecom(portal: str, entity: str) -> list[dict]:
    return stages(list_guidecom(portal, entity))


def fetch_hauck() -> list[dict]:
    return fetch_guidecom("hal-administration", "Hauck Aufhäuser Lampe Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print([(j["id"], j["title"], j["location"]) for j in list_guidecom("hal-administration", "HAL")])
    print(fetch_hauck())
