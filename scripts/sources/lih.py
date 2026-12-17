"""Veille stages LIH (Luxembourg Institute of Health) via lih.lu/en/jobs.

Liste HTML WordPress : li.ia-block-jobs__list-item a.ia-block-jobs__title (href .../en/job/?value=<ref>, id = ref) ;
pagination ?numpage=N (liens a.page-numbers). Tout est au Luxembourg (Strassen / Dudelange / Luxembourg).
robots.txt (lu le 2026-11-13) : Disallow vide. Requetes par passage : 1 par page (2 aujourd'hui), pause 1 s, borne MAX_PAGES.
"""

from __future__ import annotations

import os
import re
import sys
import time
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

URL = "https://lih.lu/en/jobs"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
LOCATION = "Luxembourg"
MAX_PAGES = 5


def _page(url: str) -> BeautifulSoup:
    r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = "utf-8"
    return BeautifulSoup(r.text, "html.parser")


def fetch_lih() -> list[dict]:
    out, parsed, seen = [], 0, set()
    url = URL
    for n in range(MAX_PAGES):
        if n:
            time.sleep(1)
        soup = _page(url)
        links = soup.select("li.ia-block-jobs__list-item a.ia-block-jobs__title")
        if not links and n == 0:
            raise RuntimeError("LIH: aucune offre li.ia-block-jobs__list-item a.ia-block-jobs__title (structure changée ?)")
        for a in links:
            ref = (parse_qs(urlparse(a.get("href", "")).query).get("value") or [""])[0]
            if not ref:
                continue
            parsed += 1
            title = re.sub(r"\s+", " ", a.get_text(" ", strip=True))
            # ref = code de programme réutilisé (CT, IPSP, TBALL) : id = ref|titre, ancien id (ref) migré sans ré-alerte
            jid = f"{ref}|{' '.join(title.lower().split())}"
            if jid not in seen and keep_internship(title) and is_luxembourg(LOCATION):
                seen.add(jid)
                out.append({"id": jid, "title": title, "location": LOCATION, "url": a["href"], "legacy_ids": [ref]})
        nxt = next((urljoin(URL, p["href"]) for p in soup.select("a.page-numbers[href]")
                    if parse_qs(urlparse(p["href"]).query).get("numpage") == [str(n + 2)]), None)
        if not nxt:
            break
        url = nxt
    else:  # MAX_PAGES atteint alors qu'une page suivante existe : liste partielle -> erreur, pas de perte silencieuse
        raise RuntimeError(f"LIH: MAX_PAGES={MAX_PAGES} atteint, page suivante encore presente")
    if not parsed:
        raise RuntimeError("LIH: offres sans lien ?value=<ref> exploitable (structure changée ?)")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_lih():
        print(job)
