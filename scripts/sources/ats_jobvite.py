"""Jobvite : page publique jobs.jobvite.com/<société>/search?l=Luxembourg (HTML serveur ; robots.txt de l'hôte : 404, aucune restriction).

Un lieu inconnu de Jobvite ferait afficher TOUTES les offres : le lieu de chaque offre est donc revérifié."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, stages  # noqa: E402
from scope import is_luxembourg  # noqa: E402

PAGE = "https://jobs.jobvite.com/{company}/search"
ITEM_RE = re.compile(
    r'<li class="job-item">\s*<a href="(?P<href>/[^"/]+/job/(?P<id>[^"/?]+))"[^>]*>.*?'
    r'class="jv-job-list-name[^"]*">(?P<title>.*?)</div>.*?class="jv-job-list-location">(?P<loc>.*?)</div>', re.S)


def parse_jobvite(text: str, company: str, entity: str) -> list[dict]:
    items = list(ITEM_RE.finditer(text))
    if not items and "jv-job-list" not in text and "Showing only" not in text:
        raise RuntimeError(f"Jobvite {company}: ni liste d'offres ni filtre de lieu (structure changée ?)")
    out = []
    for m in items:
        loc = clean(m.group("loc"))
        if is_luxembourg(loc):
            out.append({"id": m.group("id"), "title": clean(m.group("title")), "location": loc,
                        "url": f"https://jobs.jobvite.com{m.group('href')}", "entity": entity})
    return out


def list_jobvite(company: str, entity: str) -> list[dict]:
    text = get(PAGE.format(company=company), f"Jobvite {company}", params={"l": "Luxembourg", "r": "", "c": "", "q": ""}).text
    return parse_jobvite(text, company, entity)


def fetch_jobvite(company: str, entity: str) -> list[dict]:
    return stages(list_jobvite(company, entity))


def fetch_maples() -> list[dict]:
    return fetch_jobvite("maplesgroup", "Maples Group Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(fetch_maples())
