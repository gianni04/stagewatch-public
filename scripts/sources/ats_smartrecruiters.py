"""SmartRecruiters : page carrières publique careers.smartrecruiters.com/<société>/?search=Luxembourg (HTML rendu côté serveur).

robots.txt : l'hôte careers.smartrecruiters.com redirige robots.txt vers la page d'accueil (aucune règle) ; l'API
api.smartrecruiters.com (robots.txt « Disallow: / ») n'est PAS utilisée. La recherche filtre côté serveur ; chaque bloc
« lieu » (section.openings-section) porte son lieu en titre, on ne garde que les lieux luxembourgeois."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, lu_or_fr, pause, stages  # noqa: E402

PAGE = "https://careers.smartrecruiters.com/{company}/"
GROUP_RE = re.compile(r'<section data-qty="\d+" class="openings-section.*?</section>', re.S)
LOC_RE = re.compile(r'class="opening-title[^>]*>([^<]+)</h3>')
JOB_RE = re.compile(r'<a href="(https://jobs\.smartrecruiters\.com/(?P<co>[^/"]+)/(?P<id>\d+)-[^"]*)"[^>]*>\s*<h4[^>]*>(?P<title>.*?)</h4>', re.S)
EMPTY = "No jobs found matching your search criteria"
MAX_PAGES = 4


def parse_smartrecruiters(text: str, company: str, entity: str) -> list[dict]:
    """Offres des blocs-lieu luxembourgeois d'une page. Lève si ni offres ni message « aucune offre »."""
    groups = GROUP_RE.findall(text)
    if not groups:
        if EMPTY in text:
            return []
        raise RuntimeError(f"SmartRecruiters {company}: ni blocs d'offres ni message « aucune offre » (structure changée ?)")
    out = []
    for g in groups:
        loc = LOC_RE.search(g)
        if not loc:
            raise RuntimeError(f"SmartRecruiters {company}: bloc sans lieu (structure changée ?)")
        place = clean(loc.group(1))
        if not lu_or_fr(place):
            continue
        for m in JOB_RE.finditer(g):
            out.append({"id": m.group("id"), "title": clean(m.group("title")), "location": place, "url": m.group(1), "entity": entity})
    return out


def list_smartrecruiters(company: str, entity: str, search: str = "Luxembourg") -> list[dict]:
    """`search` autre que « Luxembourg » (ex. « Paris ») : recherche serveur idem, blocs LU et FR gardés (scope tranche ensuite)."""
    url, params = PAGE.format(company=company), {"search": search}
    text = get(url, f"SmartRecruiters {company}", params=params).text
    jobs = parse_smartrecruiters(text, company, entity)
    pages = re.search(r'data-groups-pages="(\d+)"', text)
    n = min(int(pages.group(1)), MAX_PAGES) if pages else 1
    if n > 1 and len(GROUP_RE.findall(text)) >= 5:  # page de blocs pleine : il peut y en avoir d'autres
        for i in range(1, n):
            pause()
            more = get(f"{url}api/groups", f"SmartRecruiters {company} p{i}", params={"page": i, "search": search}).text
            jobs += parse_smartrecruiters(more, company, entity)
    return [j for k, j in {j["id"]: j for j in jobs}.items()]


def fetch_smartrecruiters(company: str, entity: str, search: str = "Luxembourg") -> list[dict]:
    return stages(list_smartrecruiters(company, entity, search))


def fetch_wavestone() -> list[dict]:
    return fetch_smartrecruiters("Wavestone1", "Wavestone Luxembourg")


def fetch_mirabaud() -> list[dict]:
    return fetch_smartrecruiters("MirabaudCieSA", "Mirabaud Luxembourg")


def fetch_bankofchina() -> list[dict]:
    return fetch_smartrecruiters("BankOfChinaLuxembourg", "Bank of China Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for fn in (fetch_wavestone, fetch_mirabaud):
        print(fn.__name__, fn())
