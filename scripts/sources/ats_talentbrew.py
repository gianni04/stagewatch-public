"""Radancy / TalentBrew : page de résultats serveur <site>/search-jobs?alrpm=<GeoNames Luxembourg>&p=N (liste ul#search-results-jobs).

robots.txt (A&O Shearman) : « Disallow:/search-jobs/ » seulement. On requiert directement /en/search-jobs (le préfixe interdit
est /search-jobs/ à la racine) ; l'endpoint AJAX /search-jobs/results, lui, est sous le préfixe interdit : jamais utilisé."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, pause, stages  # noqa: E402
from scope import is_luxembourg  # noqa: E402

LUXEMBOURG_GEONAMES = "2960313"
LIST_RE = re.compile(r'<ul id="search-results-jobs"[^>]*>(.*?)(?=<nav id="pagination-bottom"|$)', re.S)
COUNT_RE = re.compile(r'<ul id="search-results-jobs"[^>]*data-results-count="(\d+)"')
ITEM_RE = re.compile(
    r'<a class="search-results-list__job-link" href="(?P<href>[^"]+)" data-job-id="(?P<id>\d+)"[^>]*>(?P<title>.*?)</a>'
    r'.*?class="search-results-list__job-info job-location">(?P<loc>.*?)</li>', re.S)
MAX_PAGES = 6


def parse_talentbrew(text: str, base: str, entity: str, lu_only: bool = True) -> tuple[list[dict], int, int]:
    """(offres LU de la page, total attendu, nb de pages) ; total attendu = data-results-count de la liste si présent."""
    tot, pages = re.search(r'data-total-results="(\d+)"', text), re.search(r'data-total-pages="(\d+)"', text)
    if not tot or not pages:
        raise RuntimeError(f"TalentBrew {entity}: compteurs de résultats absents (structure changée ?)")
    ul = LIST_RE.search(text)
    if not ul:
        if int(tot.group(1)) == 0:
            return [], 0, int(pages.group(1))
        raise RuntimeError(f"TalentBrew {entity}: liste de résultats absente alors que total={tot.group(1)}")
    cnt = COUNT_RE.search(text)
    expected = int(cnt.group(1) if cnt else tot.group(1))
    out = []
    for m in ITEM_RE.finditer(ul.group(1)):
        loc = clean(m.group("loc"))  # la page est déjà filtrée Luxembourg côté serveur (« Multiple locations » inclus)
        if lu_only and not is_luxembourg(loc):
            loc = f"Luxembourg ({loc})"
        out.append({"id": m.group("id"), "title": clean(m.group("title")), "location": loc, "url": base + m.group("href"), "entity": entity})
    return out, expected, int(pages.group(1))


def list_talentbrew(base: str, path: str, entity: str, geonames: str = LUXEMBOURG_GEONAMES) -> list[dict]:
    """`geonames` autre que Luxembourg (ex. 2988507 = Paris) : lieux renvoyés tels quels, scope tranche ensuite."""
    jobs, seen_total = [], 0
    for page in range(1, MAX_PAGES + 1):
        params = {"acm": "ALL", "alrpm": geonames, "ascf": '[{"key":"ALL","value":""}]', "p": page}
        part, total, pages = parse_talentbrew(get(base + path, f"TalentBrew {entity}", params=params).text, base, entity, geonames == LUXEMBOURG_GEONAMES)
        jobs += part
        if page >= pages:
            if len({j["id"] for j in jobs}) != total:
                raise RuntimeError(f"TalentBrew {entity}: {len({j['id'] for j in jobs})} offres lues sur {total} annoncées")
            return jobs
        pause()
    raise RuntimeError(f"TalentBrew {entity}: pagination non terminée après {MAX_PAGES} pages")


def fetch_talentbrew(base: str, path: str, entity: str, geonames: str = LUXEMBOURG_GEONAMES) -> list[dict]:
    return stages(list_talentbrew(base, path, entity, geonames))


def fetch_aoshearman() -> list[dict]:
    return fetch_talentbrew("https://careers.aoshearman.com", "/en/search-jobs", "A&O Shearman Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(fetch_aoshearman())
