"""Veille stages LuxSE (Luxembourg Stock Exchange).

Source: page carriere https://www.luxse.com/about-us/careers
Les offres sont rendues cote serveur (Next.js RSC) : chaque offre est un
composant "CurrentOffersCard" avec les champs title / role / buttonLink.
Pas d'ATS pour les offres listees. Skeeled (app.skeeled.com) ne sert qu'a la
candidature spontanee "Spontaneous application" (Full-Time), exclue ici.
"""

from __future__ import annotations

import json
import logging
import re
import sys
import urllib.robotparser
from urllib.parse import urljoin, urlparse

import requests
import internship_filter  # noqa: E402

log = logging.getLogger("luxse")

BASE_URL = "https://www.luxse.com"
CAREERS_URL = f"{BASE_URL}/about-us/careers"
ROBOTS_URL = f"{BASE_URL}/robots.txt"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) veille-stages-bot/1.0"
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 30
# Page de LuxSE : "Located in the heart of Luxembourg city" (offre du 17/06/2026).
LOCATION = "Luxembourg"

CARD_MARKER = '"componentName":"CurrentOffersCard"'
COMPONENT_MARKER = '"componentName":'
FIELD_RE = {
    key: re.compile(r'"' + key + r'":\{"value":"((?:[^"\\]|\\.)*)"')
    for key in ("title", "role", "buttonLink")
}


def _check_robots(session: requests.Session) -> None:
    """Leve PermissionError si robots.txt interdit la page carriere au bot."""
    resp = session.get(ROBOTS_URL, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
    rp = urllib.robotparser.RobotFileParser()
    if resp.status_code == 200:
        rp.parse(resp.text.splitlines())
    elif resp.status_code in (404, 410):
        rp.parse([])  # pas de robots.txt : tout est autorise
    else:
        raise RuntimeError(f"robots.txt inaccessible (HTTP {resp.status_code})")
    if not rp.can_fetch(USER_AGENT, CAREERS_URL):
        raise PermissionError("BLOQUE robots.txt")


def _decode(raw: str) -> str:
    """Decode une valeur JSON (escapes \\uXXXX, \\n, \\\") sans casser le texte."""
    try:
        return json.loads('"' + raw + '"')
    except ValueError as exc:
        raise RuntimeError(f"LuxSE: valeur JSON illisible, format change ? ({exc})") from exc


def _parse_cards(html: str) -> list[dict]:
    """Extrait les cartes d'offres du payload RSC de la page carriere."""
    # Le payload est inclus dans des chaines JS : les guillemets sont echappes.
    text = html.replace('\\"', '"')
    cards: list[dict] = []
    seen: set[str] = set()
    for segment in text.split(CARD_MARKER)[1:]:
        # Ne pas deborder sur le composant suivant.
        end = segment.find(COMPONENT_MARKER)
        if end != -1:
            segment = segment[:end]
        fields = {}
        for key, rx in FIELD_RE.items():
            m = rx.search(segment)
            fields[key] = _decode(m.group(1)) if m else ""
        if not fields["title"]:
            continue
        url = urljoin(CAREERS_URL, fields["buttonLink"]) if fields["buttonLink"] else CAREERS_URL
        if fields["buttonLink"]:
            slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1] or url
        else:  # carte sans lien : id de repli distinct (titre normalise) pour que la dedup ne perde pas de carte
            slug = "card-" + (re.sub(r"[^a-z0-9]+", "-", fields["title"].lower()).strip("-") or "untitled")
            log.warning("LuxSE: carte sans buttonLink (%s), id de repli %s", fields["title"], slug)
        if slug in seen:
            continue
        seen.add(slug)
        cards.append(
            {
                "id": slug,
                "title": fields["title"].strip(),
                "role": fields["role"].strip(),
                "url": url,
            }
        )
    return cards


def is_internship(card: dict) -> bool:
    """Garde stages/internships/trainee ; exclut CDI, CDD, alternance, permanent."""
    text = f"{card['title']} {card['role']} {card['id']}"
    return internship_filter.keep_internship(text)


def fetch_luxse_all() -> list[dict]:
    """Toutes les offres de la page carriere (non filtrees). Timeouts inclus."""
    try:
        with requests.Session() as session:
            session.headers.update(
                {"User-Agent": USER_AGENT, "Accept-Language": "en,fr;q=0.8"}
            )
            _check_robots(session)
            resp = session.get(CAREERS_URL, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
            resp.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(f"LuxSE: page carriere illisible: {exc}") from exc
    text = resp.text.replace('\\"', '"')
    # Le conteneur "Current Offers" existe meme sans offre : son absence = page changee.
    if '"componentName":"CurrentOffersContainer"' not in text:
        raise RuntimeError("LuxSE: bloc CurrentOffersContainer introuvable, page changee ?")
    # Les cartes vivent dans le placeholder "jss-current-offers" (vide = 0 offre, absent = page changee).
    if '"jss-current-offers"' not in text:
        raise RuntimeError("LuxSE: placeholder jss-current-offers introuvable, page changee ?")
    if '"jss-current-offers":[{' in text and CARD_MARKER not in text:
        raise RuntimeError("LuxSE: offres presentes mais composant CurrentOffersCard renomme, page changee ?")
    cards = _parse_cards(resp.text)
    if CARD_MARKER in text and not cards:
        raise RuntimeError("LuxSE: cartes d'offres presentes mais illisibles, format change ?")
    return cards


def fetch_luxse() -> list[dict]:
    """Stages LuxSE deja filtres : {"id", "title", "location", "url"}."""
    return [
        {"id": c["id"], "title": c["title"], "location": LOCATION, "url": c["url"]}
        for c in fetch_luxse_all()
        if is_internship(c)
    ]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        everything = fetch_luxse_all()
    except (requests.RequestException, PermissionError, RuntimeError) as exc:
        print(f"ERREUR: {exc}")
        raise SystemExit(1)
    stages = [
        {"id": c["id"], "title": c["title"], "location": LOCATION, "url": c["url"]}
        for c in everything
        if is_internship(c)
    ]
    print(f"Offres totales sur la page: {len(everything)}")
    print(f"Stages retenus: {len(stages)}")
    for item in stages[:3]:
        print(f"- {item['title']} | {item['url']}")
