"""UniCredit Luxembourg (INVEST Luxembourg / International Bank Luxembourg) : stages via Avature, HTML serveur.

https://careers.unicredit.eu/en_GB/jobsuche/SearchJobs/Luxembourg ; robots.txt (lu le 2026-11-12) : Allow /jobsuche
et /*/jobsuche, Disallow /*/jobsuche/*qtvc= (jamais utilise). Le lieu figure dans la liste (job-info-icon_world) ;
la recherche « Luxembourg » ramene aussi des offres allemandes : filtre is_luxembourg sur ce lieu.
Pages de 6 (jobOffset), 4 resultats le 2026-11-12 ; 1 s de pause entre requetes.
"""
from __future__ import annotations

import html
import os
import re
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

NAME = "UniCredit Luxembourg"
SEARCH = "https://careers.unicredit.eu/en_GB/jobsuche/SearchJobs/Luxembourg"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
MAX_PAGES = 10
TOTAL = re.compile(r'list-controls__text__legend[^>]*>\s*(?:[\d-]+\s+of\s+)?([\d,]+)\s+results?', re.I)
ART = re.compile(r'<article class="article article--result')
JOB = re.compile(r'href="(https://careers\.unicredit\.eu/en_GB/jobsuche/JobDetail/[^"/]+/(\d+))"[^>]*>\s*([^<]+?)\s*</a>', re.S)
LOC = re.compile(r'job-info-icon_world">\s*(.*?)\s*</span>', re.S)


def fetch_unicredit() -> list[dict]:
    rows: dict[str, tuple] = {}
    offset, total, pages = 0, None, 0
    while pages < MAX_PAGES:
        r = requests.get(SEARCH, params={"jobOffset": offset} if offset else None,
                         headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        if r.status_code != 200:
            raise RuntimeError(f"{NAME}: HTTP {r.status_code} (offset={offset})")
        if total is None:
            m = TOTAL.search(r.text)
            if not m:
                raise RuntimeError(f"{NAME}: compteur de resultats introuvable (structure changee ?)")
            total = int(m.group(1).replace(",", ""))
        found = 0
        for a in ART.split(r.text)[1:]:
            j, loc = JOB.search(a), LOC.search(a)
            if not j or not loc:
                raise RuntimeError(f"{NAME}: carte d'offre illisible (structure changee ?)")
            found += 1
            location = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", loc.group(1)))).strip(" ,")
            rows.setdefault(j.group(2), (j.group(1), html.unescape(j.group(3)).strip(), location))
        if not found:
            if offset < total:
                raise RuntimeError(f"{NAME}: page vide a offset={offset} alors que total={total}")
            break
        offset += found
        pages += 1
        if offset >= total:
            break
        time.sleep(1)
    else:
        raise RuntimeError(f"{NAME}: MAX_PAGES={MAX_PAGES} atteint")
    if not rows:
        raise RuntimeError(f"{NAME}: 0 offre au total (structure changee ?)")
    return [{"id": jid, "title": t, "location": loc, "url": url} for jid, (url, t, loc) in rows.items()
            if is_luxembourg(loc) and keep_internship(t)]


if __name__ == "__main__":
    for j in fetch_unicredit():
        print(j)
