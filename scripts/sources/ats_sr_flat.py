"""SmartRecruiters, mise en page « liste plate » (careers.smartrecruiters.com/<société>/?search=Luxembourg, sans blocs par lieu).

Complète ats_smartrecruiters (mise en page par groupes de lieux). robots.txt : l'hôte careers.smartrecruiters.com n'impose
aucune règle ; l'API api.smartrecruiters.com (« Disallow: / ») n'est PAS utilisée. Pagination : <page>/api/more?page=N.
Chaque ligne porte son lieu (premier « job-desc ») ; seuls les lieux LU/FR sont gardés."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, lu_or_fr, pause, stages  # noqa: E402

PAGE = "https://careers.smartrecruiters.com/{company}/"
MORE = "https://careers.smartrecruiters.com/{company}/api/more"
MAX_PAGES = 6
JOB_RE = re.compile(r'<a href="(?P<url>https://jobs\.smartrecruiters\.com/[^/"]+/(?P<id>\d+)-[^"]*)"[^>]*>\s*<h4[^>]*>(?P<title>.*?)</h4>'
                    r'.*?<li class="job-desc">(?P<loc>[^<]*)</li>', re.S)
MARK = "opening-job"


def parse_sr_flat(text: str) -> list[dict]:
    """Offres (tous lieux) d'une page ou d'un fragment « more ». Lève si des lignes existent sans être lisibles."""
    rows = len(re.findall(r'<li class="opening-job job[^"]*"><a href="https://jobs\.smartrecruiters\.com/', text))
    jobs = [{"id": m.group("id"), "title": clean(m.group("title")), "location": clean(m.group("loc")), "url": m.group("url")}
            for m in JOB_RE.finditer(text)]
    if rows and len(jobs) != rows:
        raise RuntimeError(f"SmartRecruiters (liste plate): {rows} lignes mais {len(jobs)} lues (structure changée ?)")
    return jobs


def list_sr_flat(company: str, entity: str, search: str = "Luxembourg") -> list[dict]:
    what = f"SmartRecruiters {company}"
    first = get(PAGE.format(company=company), what, params={"search": search}).text
    if MARK not in first and "No jobs found" not in first and "openings" not in first:
        raise RuntimeError(f"{what}: page carrières non reconnue (structure changée ?)")
    jobs = parse_sr_flat(first)
    more = re.search(r'data-more="([^"]+)"', first)
    page = 1
    while more and jobs and page < MAX_PAGES:
        pause()
        frag = get(MORE.format(company=company), f"{what} p{page}", params={"page": page, "search": search}).text
        part = parse_sr_flat(frag)
        if not part:
            break
        jobs += part
        page += 1
    out, seen = [], set()
    for j in jobs:
        if j["id"] not in seen and lu_or_fr(j["location"]):
            seen.add(j["id"])
            out.append({**j, "entity": entity})
    return out


def fetch_sr_flat(company: str, entity: str) -> list[dict]:
    return stages(list_sr_flat(company, entity))


def fetch_riverbank() -> list[dict]:
    return fetch_sr_flat("RiverBank", "RiverBank Luxembourg")


def fetch_mufg() -> list[dict]:
    return fetch_sr_flat("MUFGInvestorServices", "MUFG Investor Services Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for c, e in (("RiverBank", "RiverBank"), ("MUFGInvestorServices", "MUFG")):
        j = list_sr_flat(c, e)
        print(c, len(j), [(x["title"], x["location"]) for x in j])
        print(fetch_sr_flat(c, e))
