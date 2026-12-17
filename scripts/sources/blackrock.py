"""Veille stages BlackRock (Luxembourg) via le sitemap public careers.blackrock.com.

robots.txt (careers.blackrock.com) n'interdit que /search-jobs/ : /sitemap.xml et les pages /job/<ville>/<slug>/ sont autorisés.
Les pages de liste par lieu sont rendues en JavaScript (postmodule), elles ne sont donc pas scrapées.
Le sitemap donne une URL par offre, la ville figure dans le chemin (/job/luxembourg/...).
"""
import html
import os
import re
import sys

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

BASE = "https://careers.blackrock.com"
SITEMAP = BASE + "/sitemap.xml"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
JOB = re.compile(r"<loc>(https://careers\.blackrock\.com/job/([^/]+)/([^/]+)/\d+/(\d+))</loc>")
FR_CITIES = {"paris", "paris-la-defense", "la-defense", "neuilly-sur-seine", "lyon", "marseille", "lille", "bordeaux",
             "toulouse", "nantes", "strasbourg", "courbevoie", "puteaux", "boulogne-billancourt"}


def _is_lu_city(city: str) -> bool:
    return is_luxembourg(city.replace("-", " "))


def fetch_blackrock() -> list:
    r = requests.get(SITEMAP, headers=UA, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"BlackRock sitemap HTTP {r.status_code}")
    jobs = JOB.findall(r.text)
    if not jobs:
        raise RuntimeError("BlackRock: aucune offre dans le sitemap (structure changée ?)")
    n_loc = len(re.findall(r"<loc>https://careers\.blackrock\.com/job/", r.text))
    # format /job/<ville>/<slug>/<n>/<id> perdu sur la majorité des URL (une URL atypique isolée est tolérée)
    if len(jobs) * 2 < n_loc:
        raise RuntimeError(f"BlackRock: {n_loc - len(jobs)}/{n_loc} URL d'offres illisibles (format changé ?)")
    out = []
    for url, city, slug, jid in jobs:
        if not _is_lu_city(city) and city not in FR_CITIES:  # LU + FR (filtre métier FR : banks_scanner)
            continue
        title = html.unescape(slug.replace("-", " "))
        if keep_internship(title):
            out.append({"id": jid, "title": title, "location": ("Luxembourg" if _is_lu_city(city) else city.replace("-", " ").title() + ", France"), "url": url})
    return out


if __name__ == "__main__":
    for j in fetch_blackrock():
        print(j)
