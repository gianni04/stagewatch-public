"""Veille stages Swissquote (Luxembourg) via la page carrieres SmartRecruiters (HTML rendu cote serveur).

L'API api.smartrecruiters.com est interdite par robots.txt : non utilisee. Page : careers.smartrecruiters.com/Swissquote?search=Luxembourg
(robots.txt de careers.smartrecruiters.com lu le 2026-11-13 : pas de restriction ; les fiches jobs.smartrecruiters.com ne sont pas appelees).
Liste = a.js-job-ad-link (href jobs.smartrecruiters.com/Swissquote/<id>-slug, h4 titre, span lieu). Requetes par passage : 1.
"""

from __future__ import annotations

import os
import re
import sys

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

URL = "https://careers.smartrecruiters.com/Swissquote?search=Luxembourg"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
JOB_RE = re.compile(r"/Swissquote/(\d+)(?:-|$)")


def fetch_swissquote() -> list[dict]:
    r = requests.get(URL, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    if not soup.select_one("section#st-openings"):
        raise RuntimeError("Swissquote: section #st-openings absente (structure changée ?)")
    out = []
    for a in soup.select("a.js-job-ad-link"):
        m = JOB_RE.search(a.get("href", ""))
        h, loc = a.select_one("h4"), a.select_one("p span")
        if not (m and h and loc):
            raise RuntimeError("Swissquote: lien d'offre sans id, h4 ou lieu (structure changée ?)")
        title = re.sub(r"\s+", " ", h.get_text(" ", strip=True))
        location = re.sub(r"\s+", " ", loc.get_text(" ", strip=True))
        if keep_internship(title) and is_luxembourg(location):
            out.append({"id": f"swissquote-{m.group(1)}", "title": title, "location": location, "url": a["href"]})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_swissquote():
        print(job)
