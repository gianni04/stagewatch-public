"""Veille ABBL (association des banques luxembourgeoises) : agrégateur des offres des banques / cabinets membres.

Sitemap WordPress/Yoast : https://www.abbl.lu/job-offer-sitemap.xml (7 offres le 2026-12-15) ; les fiches https://www.abbl.lu/job-offers/<slug>/
sont rendues serveur. Fiche : <h1> = titre ; juste après, <p> avec <span class="font-bold">lieu</span><br><span>employeur</span>
(lieu optionnel : absent sur certaines fiches -> « Luxembourg » ; employeur parfois en &amp;amp; double-encodé).
Id = slug de l'URL. Seuls les stages (internship_filter.keep_internship) au Luxembourg sont gardés.
robots.txt (lu le 2026-12-15) : « User-agent: * / Disallow: » (rien d'interdit pour les robots hors /wp/wp-admin/), pas de Crawl-delay.
Politesse : 1 requête sitemap + 1 par fiche, PAUSE entre fiches, timeouts. Sitemap volumineux : on ne lit que les MAX_PAGES fiches
les plus récentes d'après <lastmod> (pas de fichier d'état). L'employeur sert d'entité : dedup.key() rapproche ces offres de celles
des sites d'entreprise (agrégateur : dedup.AGGREGATORS).
"""
from __future__ import annotations

import html
import logging
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from internship_filter import keep_internship  # noqa: E402
from scope import is_luxembourg  # noqa: E402

SITEMAP = "https://www.abbl.lu/job-offer-sitemap.xml"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
PAUSE = 2  # s entre deux fiches
MAX_PAGES = 60
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
SLUG_RE = re.compile(r"^/job-offers/([^/]+)/?$")
log = logging.getLogger("abbl")


def _clean(s: str) -> str:
    return " ".join(html.unescape(html.unescape(s or "")).split())


def parse_sitemap(xml_text: str) -> list[tuple[str, str]]:
    """[(url, lastmod)] des fiches /job-offers/<slug>/, plus récentes d'abord. Lève si le XML est illisible."""
    try:
        root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    except ET.ParseError as e:
        raise RuntimeError(f"ABBL: sitemap illisible ({e})") from e
    out = []
    for u in root.iter(NS + "url"):
        loc = (u.findtext(NS + "loc") or "").strip()
        if SLUG_RE.match(urlparse(loc).path):
            out.append((loc, (u.findtext(NS + "lastmod") or "").strip()))
    return sorted(out, key=lambda t: t[1], reverse=True)


def parse_offer(page: str, url: str) -> dict:
    """Fiche -> offre brute {id, title, location, url, entity}. Lève si <h1> absent (structure changée ?)."""
    soup = BeautifulSoup(page, "html.parser")
    h1 = soup.find("h1")
    if not h1:
        raise RuntimeError(f"ABBL: <h1> absent sur {url} (structure changée ?)")
    p = h1.find_next("p")
    spans = [_clean(s.get_text(" ")) for s in p.find_all("span")] if p else []
    spans = [s for s in spans if s]
    bold = p.select_one("span.font-bold") if p else None
    location = _clean(bold.get_text(" ")) if bold else ""
    entity = spans[-1] if spans and (len(spans) > 1 or not bold) else ""
    return {"id": SLUG_RE.match(urlparse(url).path).group(1), "title": _clean(h1.get_text(" ")),
            "location": location or "Luxembourg", "url": url, "entity": entity}


def keep(job: dict) -> bool:
    return keep_internship(job["title"]) and is_luxembourg(job["location"])


def fetch_abbl() -> list[dict]:
    r = requests.get(SITEMAP, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = "utf-8"
    urls = parse_sitemap(r.text)
    if len(urls) > MAX_PAGES:
        log.warning("ABBL : %d offres au sitemap, seules les %d plus récentes sont lues", len(urls), MAX_PAGES)
    out = []
    for i, (url, _) in enumerate(urls[:MAX_PAGES]):
        if i:
            time.sleep(PAUSE)
        r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        r.raise_for_status()
        r.encoding = "utf-8"
        job = parse_offer(r.text, url)
        if keep(job):
            out.append(job)
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    import http_util
    http_util.install()
    for j in fetch_abbl():
        print(j)
