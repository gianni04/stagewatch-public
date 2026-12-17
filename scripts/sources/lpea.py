"""Veille LPEA (Luxembourg Private Equity & Venture Capital Association) : agrégateur des offres des membres (private equity, avocats, auditeurs, banques).

Sitemap WordPress/Yoast : https://lpea.lu/careers-sitemap.xml (16 fiches le 2026-12-15, en cache : 5 offres récentes absentes) réuni à la page liste https://lpea.lu/careers/ (21) ; fiches https://lpea.lu/careers/<slug>/ rendues serveur.
Fiche : <h1> = titre ; bloc theme-post-content : texte libre de l'employeur (« carrières chez X » / « About X »), « Lieu : » facultatif (absent -> « Luxembourg » :
le tableau ne publie que des offres de la place). Id = slug. Seuls les stages (internship_filter.keep_internship) au Luxembourg sont gardés.
robots.txt (lu le 2026-12-15) : « User-agent: * / Disallow: /wp-admin/ / Allow: /wp-admin/admin-ajax.php » -> /careers/ libre ; pas de défi anti-robot ni de connexion.
Politesse : 1 requête sitemap + 1 par fiche (MAX_PAGES plus récentes), PAUSE entre fiches. Entité = employeur déduit du texte, sinon « LPEA (offres des membres) » ;
agrégateur : dedup.AGGREGATORS (offres déjà vues sur un site d'entreprise = mémorisées sans alerte).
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

SITEMAP = "https://lpea.lu/careers-sitemap.xml"
LISTING = "https://lpea.lu/careers/"  # le sitemap est mis en cache (5 offres récentes absentes le 15/12/2026) : on réunit sitemap et page liste
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
PAUSE = 2  # s entre deux fiches
MAX_PAGES = 60
DEFAULT_ENTITY = "LPEA (offres des membres)"
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
SLUG_RE = re.compile(r"^/careers/([^/]+)/?$")
_ENTITY_RES = (re.compile(r"(?:carri[eè]res|careers|jobs|karriere)\s+(?:chez|at|bei)\s+([A-Z][\w&.\- ]{1,40}?)(?:[.,;:)]|\s*$)", re.I),
               re.compile(r"\b(?:About|Find your purpose at)\s+([A-Z][\w&.\-]*(?: (?:Luxembourg|Lux))?)"))
_LOC_RE = re.compile(r"(?:Lieu|Location|Standort|Place of work)\s*:\s*([^\n|]{2,60})", re.I)
log = logging.getLogger("lpea")


def _clean(s: str) -> str:
    return " ".join(html.unescape(html.unescape(s or "")).split())


def parse_sitemap(xml_text: str) -> list[tuple[str, str]]:
    """[(url, lastmod)] des fiches /careers/<slug>/ (la page index /careers/ est exclue), plus récentes d'abord. Lève si le XML est illisible."""
    try:
        root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    except ET.ParseError as e:
        raise RuntimeError(f"LPEA: sitemap illisible ({e})") from e
    out = []
    for u in root.iter(NS + "url"):
        loc = (u.findtext(NS + "loc") or "").strip()
        if SLUG_RE.match(urlparse(loc).path):
            out.append((loc, (u.findtext(NS + "lastmod") or "").strip()))
    return sorted(out, key=lambda t: t[1], reverse=True)


def parse_listing(page: str) -> list[str]:
    """URLs des fiches /careers/<slug>/ de la page liste (titres h3 .elementor-post__title), dans l'ordre. Lève si aucun article n'est reconnu."""
    soup = BeautifulSoup(page, "html.parser")
    if not soup.select("article.elementor-post"):
        raise RuntimeError("LPEA: page liste sans article (structure changée ?)")
    urls = []
    for a in soup.select("h3.elementor-post__title a[href]"):
        if SLUG_RE.match(urlparse(a["href"]).path) and a["href"] not in urls:
            urls.append(a["href"])
    return urls


def parse_offer(page: str, url: str) -> dict:
    """Fiche -> offre brute {id, title, location, url, entity}. Lève si <h1> absent (structure changée ?)."""
    soup = BeautifulSoup(page, "html.parser")
    h1 = soup.find("h1")
    if not h1:
        raise RuntimeError(f"LPEA: <h1> absent sur {url} (structure changée ?)")
    body = soup.select_one('[data-widget_type="theme-post-content.default"]')
    text = body.get_text("\n") if body else ""
    entity = DEFAULT_ENTITY
    for rx in _ENTITY_RES:
        m = rx.search(_clean(text[:1500]))
        if m:
            entity = m.group(1).strip(" .,-")
            break
    loc = _LOC_RE.search(text)
    return {"id": SLUG_RE.match(urlparse(url).path).group(1), "title": _clean(h1.get_text(" ")),
            "location": _clean(loc.group(1)) if loc else "Luxembourg", "url": url, "entity": entity}


def keep(job: dict) -> bool:
    return keep_internship(job["title"]) and is_luxembourg(job["location"])


def fetch_lpea() -> list[dict]:
    r = requests.get(SITEMAP, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = "utf-8"
    urls = parse_sitemap(r.text)
    time.sleep(PAUSE)
    r = requests.get(LISTING, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = "utf-8"
    known = {u for u, _ in urls}
    urls = [(u, "9") for u in parse_listing(r.text) if u not in known] + urls  # offres de la liste absentes du sitemap d'abord (plus récentes)
    if len(urls) > MAX_PAGES:
        log.warning("LPEA : %d offres au sitemap, seules les %d plus récentes sont lues", len(urls), MAX_PAGES)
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
    for j in fetch_lpea():
        print(j)
