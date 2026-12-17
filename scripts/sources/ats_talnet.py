"""tal.net (Oleeo / TalentLink) : listes publiques <hôte>.tal.net/vx/.../candidate/jobboard/vacancy/<n>/adv/ (HTML serveur, sans connexion).

robots.txt (jefferies, moelis-careers, pwpcareers : identiques) : Disallow seulement /*/agent/, /*/ats/, /*/channel/, Crawl-delay: 10 ;
les listes jobboard ne sont pas visées. Crawl-delay respecté : 10 s entre deux listes d'un même hôte.
Une tuile = <div class="opp_N ... data-title="..."> + <a class="subject" href=".../opp/N-slug/...">. Le lieu est le champ « Location » quand il existe (L.E.K.), sinon il fait
partie du titre (« ... Paris - Consumer Team » : Jefferies, Moelis), donc LU/FR est lu dans les deux. Le nombre de tuiles doit égaler « N results match » (sinon on lève)."""
from __future__ import annotations

import html
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import get, lu_or_fr, stages  # noqa: E402

CRAWL_DELAY = 10
TILE_RE = re.compile(r'<div class="opp_(?P<id>\d+) [^>]*data-title="(?P<title>[^"]*)"(?P<body>.*?)(?=<div class="opp_\d+ |$)', re.S)
HREF_RE = re.compile(r'<a class="subject" href="([^"]+)"')
LOC_RE = re.compile(r'Location:</span>\s*([^<]*)')
COUNT_RE = re.compile(r"(\d+) results?(?:\(s\))? match")


def parse_talnet(text: str, entity: str) -> list[dict]:
    """Offres LU/FR d'une liste. Lève si le compteur manque ou ne correspond pas au nombre de tuiles (pagination, structure changée)."""
    count = COUNT_RE.search(text)
    if not count and 'id="no_results_message"' in text:
        return []
    if not count:
        raise RuntimeError(f"tal.net {entity}: compteur « results match » absent (structure changée ?)")
    tiles = list(TILE_RE.finditer(text))
    if len(tiles) != int(count.group(1)):
        raise RuntimeError(f"tal.net {entity}: {len(tiles)} tuiles lues sur {count.group(1)} annoncées")
    out = []
    for m in tiles:
        title = " ".join(html.unescape(m.group("title")).split())
        href, loc = HREF_RE.search(m.group("body")), LOC_RE.search(m.group("body"))
        if not href:
            raise RuntimeError(f"tal.net {entity}: tuile {m.group('id')} sans lien (structure changée ?)")
        place = " ".join(html.unescape(loc.group(1)).split()) if loc else ""
        if lu_or_fr(place) or lu_or_fr(title):
            out.append({"id": m.group("id"), "title": title, "location": place or title, "url": html.unescape(href.group(1)), "entity": entity})
    return out


def list_talnet(urls: list[str], entity: str) -> list[dict]:
    """Toutes les offres LU/FR des listes `urls` (sans filtre de titre), sans doublon d'id."""
    out: dict[str, dict] = {}
    for i, url in enumerate(urls):
        if i:
            time.sleep(CRAWL_DELAY)
        for j in parse_talnet(get(url, f"tal.net {entity}").text, entity):
            out.setdefault(j["id"], j)
    return list(out.values())


def fetch_talnet(urls: list[str], entity: str) -> list[dict]:
    return stages(list_talnet(urls, entity))


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    u = "https://jefferies.tal.net/vx/lang-en-GB/mobile-0/appcentre-ext/brand-4/candidate/jobboard/vacancy/%d/adv/"
    print([(j["title"], j["url"]) for j in fetch_talnet([u % 1, u % 2], "Jefferies")])
