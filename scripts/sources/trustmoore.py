"""Veille stages Trustmoore (Luxembourg) via le flux RSS Teamtailor https://careers.trustmoore.com/jobs.rss.

robots.txt (lu le 2026-11-13) : Disallow /app/ /messages/ /messenger/ /facebook/tab/ /jobs/internal/ ; /jobs.rss autorise.
Lieu = champs tt:location (city / country) de chaque item, jamais la description. id = identifiant numerique de /jobs/<id>-slug.
parse_teamtailor_rss() est reutilise par mangopay.py. Requetes par passage : 1.
"""

from __future__ import annotations

import os
import re
import sys
import xml.etree.ElementTree as ET

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

URL = "https://careers.trustmoore.com/jobs.rss"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
TT = "{https://teamtailor.com/locations}"
JOB_ID_RE = re.compile(r"/jobs/(\d+)(?:-|$)")


def parse_teamtailor_rss(content: bytes, prefix: str, name: str) -> list[dict]:
    """Stages situes au Luxembourg d'un flux Teamtailor ; leve RuntimeError si la structure change."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise RuntimeError(f"{name}: RSS illisible ({exc})") from exc
    items = list(root.iter("item"))
    if root.tag != "rss" or not items:
        raise RuntimeError(f"{name}: flux RSS sans item (structure changée ?)")
    out, with_loc = [], 0
    for it in items:
        title = re.sub(r"\s+", " ", it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        m = JOB_ID_RE.search(link)
        if not (title and m):
            raise RuntimeError(f"{name}: item sans titre ou lien /jobs/<id> (structure changée ?)")
        locs = []
        for loc in it.iter(TT + "location"):
            with_loc += 1
            locs.append((loc.findtext(TT + "city") or "", loc.findtext(TT + "country") or ""))
        if keep_internship(title):
            for city, country in locs:
                if is_luxembourg(f"{city} {country}"):
                    out.append({"id": f"{prefix}-{m.group(1)}", "title": title, "location": city or country, "url": link})
                    break
    if not with_loc:
        raise RuntimeError(f"{name}: aucun tt:location dans le flux (structure changée ?)")
    return out


def fetch_trustmoore() -> list[dict]:
    r = requests.get(URL, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    r.raise_for_status()
    return parse_teamtailor_rss(r.content, "trustmoore", "Trustmoore")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_trustmoore():
        print(job)
