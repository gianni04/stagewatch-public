"""Veille stages BCL (Banque centrale du Luxembourg).

Source: liste des postes vacants PERSIS (jobs.bcl.lu), embarquee en iframe sur
https://www.bcl.lu/fr/apropos/carrieres/Vacances/index.html
Pas de page stages dediee sur bcl.lu : les stages sont dans cette liste
(titre "STAGIAIRE ...", code "ST-xx/...").
Listing = HTML statique (pas de JavaScript requis). Aucun login.
"""

from __future__ import annotations

import re
import sys
import urllib.robotparser
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from internship_filter import keep_internship  # noqa: E402

LIST_URL = (
    "https://jobs.bcl.lu/persis/public?fn=bm.ausschreibungsuebersicht"
    "&cfg_kbez=Internet&__rdf=1&__nav=0&__rdf=1"
)
ROBOTS_URL = "https://jobs.bcl.lu/robots.txt"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) bcl-watch/1.0"
TIMEOUT = (10, 30)  # (connect, read) en secondes

# (d) code de poste ST-n du site BCL (les stages n'ont pas toujours le mot stage dans le titre)
STAGE_CODE_RE = re.compile(r"^ST-\d", re.IGNORECASE)
PROJECT_RE = re.compile(r"projectID=(\d+)")
CODE_RE = re.compile(r"(?:Code|Kennziffer|R[ée]f[ée]rence)\s*:\s*(\S+)", re.IGNORECASE)  # libelle du code : « Code » ou « Kennziffer » (constate le 2026-12-07)
LOCATION_RE = re.compile(
    r"(?:Standort|Location|Lieu)\s*:\s*(.+?)\s*(?:Aufgabengebiet|Drucken|Jetzt bewerben|$)"
)

_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT
_robots: urllib.robotparser.RobotFileParser | None = None


def _check_robots(url: str) -> None:
    """Leve PermissionError si robots.txt interdit l'URL. Cache le fichier."""
    global _robots
    if _robots is None:
        try:
            resp = _session.get(ROBOTS_URL, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise RuntimeError(f"BCL: robots.txt injoignable: {exc}") from exc
        if resp.status_code in (401, 403) or resp.status_code >= 500:
            raise RuntimeError(f"robots.txt inaccessible (HTTP {resp.status_code})")
        rp = urllib.robotparser.RobotFileParser()
        # 4xx (ex. 404) = pas de restriction, cf. RFC 9309
        rp.parse(resp.text.splitlines() if resp.status_code == 200 else [])
        _robots = rp
    if not _robots.can_fetch(USER_AGENT, url):
        raise PermissionError(f"BLOQUE robots.txt: {url}")


def _get(url: str) -> BeautifulSoup:
    _check_robots(url)
    resp = _session.get(url, timeout=TIMEOUT, allow_redirects=True)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "html.parser")


def _parse_listing(soup: BeautifulSoup) -> list[dict]:
    """Extrait tous les postes de la liste (titre, code, id projet, URL detail)."""
    postings: list[dict] = []
    cards = bad = 0
    for li in soup.select("li.list-group-item"):
        cards += 1
        lead = li.select_one("div.lead")
        link = li.select_one('a[href*="fn=bm.jobs.details"]')
        match = PROJECT_RE.search(link["href"]) if link is not None else None
        if lead is None or link is None or match is None:
            bad += 1  # carte illisible : ignoree, comptee
            continue
        code_match = CODE_RE.search(" ".join(li.get_text(" ").split()))
        postings.append(
            {
                "project_id": match.group(1),
                "title": " ".join(lead.get_text(" ").split()),
                "code": code_match.group(1) if code_match else "",
                "detail_url": urljoin(LIST_URL, link["href"]),
            }
        )
    if bad * 2 > cards:
        raise RuntimeError(f"BCL: {bad} cartes illisibles sur {cards}, markup change ?")
    return postings


def _is_empty_listing(soup: BeautifulSoup) -> bool:
    """Liste vide LEGITIME (constatee le 2026-12-15) : PERSIS affiche « Keine Eintraege gefunden » (cle XSL...NoResult,
    compteur anzDatensaetze = 0) quand aucun poste n'est ouvert. Les deux marqueurs sont exiges : sans eux, 0 carte = markup change."""
    count = soup.select_one('input[name="anzDatensaetze"]')
    return soup.select_one('lang[persis-key$="NoResult"]') is not None and count is not None and count.get("value") == "0"


def _is_stage(posting: dict) -> bool:
    return bool(keep_internship(posting["title"]) or STAGE_CODE_RE.match(posting["code"]))


def _fetch_location(detail_url: str) -> str:
    """Lit 'Standort' sur la page detail. Chaine vide si absent ou erreur reseau."""
    try:
        soup = _get(detail_url)
    except requests.RequestException as exc:
        print(f"[bcl] detail KO {detail_url}: {exc}", file=sys.stderr)
        return ""
    text = " ".join(soup.get_text(" ").split())
    match = LOCATION_RE.search(text)
    return match.group(1).strip() if match else ""


def _collect() -> tuple[int, list[dict]]:
    """Renvoie (nb total de postes vacants, liste des stages filtres)."""
    global _robots
    _robots = None  # re-lire robots.txt a chaque passage (module importe par un bot long-vivant)
    try:
        soup = _get(LIST_URL)
        postings = _parse_listing(soup)
    except requests.RequestException as exc:
        raise RuntimeError(f"BCL: liste des postes illisible: {exc}") from exc
    if not postings and _is_empty_listing(soup):  # aucun poste ouvert, message explicite du site : rien a signaler
        return 0, []
    if not postings:  # 0 carte sans le message « aucun resultat » : markup change
        raise RuntimeError("BCL: aucun poste trouve dans la liste, markup change ?")
    stages = []
    for posting in postings:
        if not _is_stage(posting):
            continue
        stages.append(
            {
                "id": f"bcl-{posting['project_id']}",
                "title": posting["title"],
                "location": _fetch_location(posting["detail_url"]),
                "url": posting["detail_url"],
            }
        )
    return len(postings), stages


def fetch_bcl() -> list[dict]:
    """Stages BCL actuellement ouverts: [{"id", "title", "location", "url"}, ...]."""
    return _collect()[1]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    total, stages = _collect()
    print(f"postes vacants: {total} | stages: {len(stages)}")
    for item in stages[:3]:
        print(item)
