"""Veille stages Generali Luxembourg via generali.lu/fr/rejoignez-nous.

Offres = ul.download-files li a.download : <span> = titre, href = PDF /media/<guid>/<slug>.pdf (id = guid).
Lieu fixe « Howald, Luxembourg ». robots.txt (lu le 2026-11-13) : Disallow vide. Requetes par passage : 1.
"""

from __future__ import annotations

import os
import re
import sys
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

URL = "https://www.generali.lu/fr/rejoignez-nous"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
LOCATION = "Howald, Luxembourg"
GUID_RE = re.compile(r"/media/([0-9a-f-]{36})/", re.I)


def fetch_generali() -> list[dict]:
    r = requests.get(URL, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = "utf-8"
    ul = BeautifulSoup(r.text, "html.parser").select_one("ul.download-files")
    if ul is None:
        raise RuntimeError("Generali: conteneur ul.download-files absent (structure changée ?)")
    out, parsed = [], 0
    for a in ul.select("li a.download"):
        span, href = a.select_one("span"), a.get("href") or ""
        m = GUID_RE.search(href)
        if not (span and m):
            continue
        parsed += 1
        title = re.sub(r"\s+", " ", span.get_text(" ", strip=True))
        if keep_internship(title) and is_luxembourg(LOCATION):
            out.append({"id": m.group(1), "title": title, "location": LOCATION, "url": urljoin(URL, href)})
    if not parsed:
        raise RuntimeError("Generali: ul.download-files sans offre exploitable (structure changée ?)")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_generali():
        print(job)
