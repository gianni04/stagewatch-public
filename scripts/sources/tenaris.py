"""Veille stages Tenaris (Luxembourg) via la liste HTML SuccessFactors Career Site Builder (meme HTML que zurich.py).

Site recruitment.tenaris.com ; robots.txt n'interdit que /applybutton/ et /services/ (non utilises) : /search/ et
/job/ sont autorises. Liste : /search/?q=&locationsearch=Luxembourg&startrow=N. Pas de resultat = <div id="noresults">
(cas legitime : []) ; ni lignes ni noresults = structure cassee (leve).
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

BASE = "https://recruitment.tenaris.com"
LIST = BASE + "/search/"
HEADERS = {"User-Agent": "StageWatch/1.0 (personal internship watch; robots-aware)", "Accept-Language": "en"}
TIMEOUT = (10, 30)
PAGE = 25
MAX_PAGES = 10
ROW = re.compile(r'<tr class="data-row">(.*?)</tr>', re.S)
LINK = re.compile(r'<a href="(/job/[^"]+/(\d+)/)" class="jobTitle-link">([^<]+)</a>')
LOC = re.compile(r'<span class="jobLocation">\s*([^<]*?)\s*</span>', re.S)
TOTAL = re.compile(r"of\s*<b>(\d+)</b>")
NORESULTS = re.compile(r'id="noresults"')


def _page(session: requests.Session, start: int) -> tuple[list, int]:
    r = session.get(LIST, params={"q": "", "locationsearch": "Luxembourg", "startrow": start}, timeout=TIMEOUT)
    if r.status_code != 200:
        raise RuntimeError(f"Tenaris HTTP {r.status_code} (startrow={start})")
    text = r.text
    blocks = ROW.findall(text)
    if not blocks:
        if NORESULTS.search(text):
            return [], 0
        raise RuntimeError("Tenaris: ni lignes d'offre ni message noresults (structure changee ?)")
    m = TOTAL.search(text)
    if m is None:
        raise RuntimeError("Tenaris: libelle de pagination introuvable (structure changee ?)")
    rows = []
    for block in blocks:
        link = LINK.search(block)
        if link is None:
            raise RuntimeError("Tenaris: ligne sans lien d'offre (structure changee ?)")
        loc = LOC.search(block)
        rows.append((link.group(2), html.unescape(link.group(3)).strip(),
                     html.unescape(loc.group(1)) if loc else "", link.group(1)))
    return rows, int(m.group(1))


def fetch_tenaris() -> list[dict]:
    session = requests.Session()
    session.headers.update(HEADERS)
    seen, total = {}, None
    for page in range(MAX_PAGES):
        if page:
            time.sleep(1)
        rows, total_now = _page(session, page * PAGE)
        if not rows:
            if page == 0:
                return []  # noresults explicite : aucune offre Luxembourg
            raise RuntimeError(f"Tenaris: page {page} vide alors que total={total}")
        total = total_now if total is None else total
        for oid, title, loc, href in rows:
            seen.setdefault(oid, (title, loc, href))
        if len(seen) >= total:
            break
    else:
        raise RuntimeError(f"Tenaris: MAX_PAGES={MAX_PAGES} atteint sans fin de liste")
    if not any(loc for _, loc, _ in seen.values()):
        raise RuntimeError("Tenaris: aucun lieu dans les offres (structure changee ?)")
    out = []
    for oid, (title, loc, href) in seen.items():
        if loc and not is_luxembourg(loc):
            continue
        if keep_internship(title):
            out.append({"id": oid, "title": title, "location": loc or "Luxembourg", "url": BASE + html.unescape(href)})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for j in fetch_tenaris():
        print(j)
