"""Veille stages Luxembourg + France - Groupe Credit Agricole (groupecreditagricole.jobs).

Source: liste d'offres rendue cote serveur (HTML). Aucun JSON/XHR utilise par
la page pour la liste: le HTML suffit. Filtres: contrats=579 (Stage),
localisations=79-119 (France + Luxembourg, 79 = France, 119 = Luxembourg ; la liste ne peut pas etre
filtree par metier : le tri finance se fait cote scanner via scope.py), sans filtre "educations".
~307 stages (259 FR + 48 LU) soit ~10 pages de 33 au 09/11/2026 (2 pages avant l'ajout de la France).
Les offres des entites CACEIS, Indosuez et Credit Agricole CIB sont exclues: deja couvertes par caceis.py, indosuez.py et
ats_talentsoft.fetch_cacib (meme offre 105697 vue sous « Credit Agricole (Amundi) » ET « Indosuez Wealth Management » : doublon ;
15/12/2026 : les 40 offres entite « Crédit Agricole CIB » du site sont les memes que jobs.ca-cib.com, ids « 2026-117725 » vs « 117725 »).
Robots.txt verifie avant chaque run (refus -> RuntimeError).
"""
from __future__ import annotations

import html as htmlmod
import logging
import os
import re
import sys
import urllib.robotparser
from urllib.parse import urljoin

import requests
from internship_filter import not_internship  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_france, is_luxembourg  # noqa: E402

SITE = "https://groupecreditagricole.jobs"
LIST_URL = SITE + "/fr/nos-offres/contrats/579/localisations/79-119/"
ROBOTS_URL = SITE + "/robots.txt"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; StageWatchBot/1.0)",
    "Accept-Language": "fr-FR,fr;q=0.9",
}
TIMEOUT = (10, 30)  # (connect, read) en secondes
MAX_PAGES = 12  # ~10 pages utiles (307 offres / 33) + marge ; au-dela : RuntimeError (ecart au compteur)

_CARD_RE = re.compile(r'<article class="card offer detail"([^>]*)>(.*?)</article>', re.S)
_ATTR_RE = re.compile(r'(data-gtm-\w+)="([^"]*)"')
_TITLE_RE = re.compile(r'<h3 class="offer-title">\s*<a href="([^"]+)">(.*?)</a>', re.S)
_REF_RE = re.compile(r'data-reference="([^"]+)"')
_LOC_RE = re.compile(r'<li class="offer-location[^"]*">(.*?)</li>', re.S)
_TOTAL_RE = re.compile(r'data-param-total-offers="(\d+)"')
_TAG_RE = re.compile(r"<[^>]+>")


def _excluded(title: str) -> bool:
    """Alternance/CDI/CDD exclus, sauf « Stagiaire/Alternant » : mot de stage explicite + seul « alternan* » en cause."""
    return not_internship(title)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", htmlmod.unescape(_TAG_RE.sub("", text))).strip()


def _robots_allows(url: str) -> bool:
    try:
        r = requests.get(ROBOTS_URL, headers=HEADERS, timeout=TIMEOUT)
        if r.status_code != 404:  # 404 = pas de robots.txt = tout autorise
            r.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(f"Credit Agricole: robots.txt inaccessible: {exc}") from exc
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(r.text.splitlines() if r.status_code == 200 else [])
    return rp.can_fetch(HEADERS["User-Agent"], url)


def _parse_cards(page_html: str) -> list[dict]:
    """Extrait toutes les cartes d'offres d'une page de liste."""
    out = []
    for attrs, body in _CARD_RE.findall(page_html):
        title_m = _TITLE_RE.search(body)
        if not title_m:
            continue
        data = {k: htmlmod.unescape(v) for k, v in _ATTR_RE.findall(attrs)}
        url = urljoin(SITE, htmlmod.unescape(title_m.group(1)))
        ref_m = _REF_RE.search(body)
        loc_m = _LOC_RE.search(body)
        out.append({
            "id": ref_m.group(1) if ref_m else url,
            "title": _clean(title_m.group(2)),
            "location": _clean(loc_m.group(1)) if loc_m else data.get("data-gtm-jobCity", ""),
            "url": url,
            "country": data.get("data-gtm-jobCountry", ""),
            "contract": data.get("data-gtm-jobContract", ""),
            "entity": data.get("data-gtm-jobEntity", ""),
        })
    return out


def _own_source(entity: str) -> bool:
    """Entites qui ont leur propre source (alerte en double sinon)."""
    e = entity.lower()
    return "caceis" in e or "indosuez" in e or bool(re.search(r"\bcib\b", e))


def _is_scope_stage(offer: dict) -> bool:
    place = offer["country"] + " " + offer["location"]
    return (
        offer["contract"].strip().lower() == "stage"
        and (is_luxembourg(place) or is_france(place, offer["country"]))
        and not _own_source(offer["entity"])  # couvert par caceis.py / indosuez.py
        and not _excluded(offer["title"])
    )


def _place(offer: dict) -> str:
    """Lieu avec le pays (pour que scope.is_france reconnaisse une ville francaise absente de sa liste)."""
    loc, country = offer["location"], offer["country"].strip()
    return f"{loc}, {country}" if country and country.lower() not in loc.lower() else loc


def _fetch_all_cards() -> list[dict]:
    if not _robots_allows(LIST_URL):
        raise RuntimeError("BLOQUE robots.txt")
    cards: list[dict] = []
    seen: set[str] = set()
    total = None
    for page in range(1, MAX_PAGES + 1):
        url = LIST_URL if page == 1 else f"{LIST_URL}page/{page}/"
        try:
            r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
            r.raise_for_status()
        except requests.RequestException as exc:
            raise RuntimeError(f"Credit Agricole: page {page} illisible: {exc}") from exc
        if total is None:
            m = _TOTAL_RE.search(r.text)
            total = int(m.group(1)) if m else None
        new = [c for c in _parse_cards(r.text) if c["url"] not in seen]
        if not new:
            break
        for c in new:
            seen.add(c["url"])
            cards.append(c)
        if total is not None and len(seen) >= total:
            break
    if total is None:
        raise RuntimeError("Credit Agricole: compteur data-param-total-offers introuvable, markup change ?")
    # La liste peut bouger pendant la pagination (offre ajoutée/retirée entre 2 pages) : petit écart toléré.
    if abs(len(seen) - total) > 2:
        raise RuntimeError(f"Credit Agricole: {len(seen)} offres parsees, {total} annoncees")
    if len(seen) != total:
        logging.getLogger(__name__).warning("Credit Agricole: %d offres parsees, %d annoncees (ecart tolere)",
                                            len(seen), total)
    if cards and not any(c["contract"].strip() or c["country"].strip() for c in cards):
        raise RuntimeError("Credit Agricole: attributs data-gtm-jobContract/jobCountry absents, markup change ?")
    return cards


def fetch_creditagricole_full() -> list[dict]:
    """Offres Stage + Luxembourg/France, avec champs supplementaires (entity, contract, country)."""
    return [o for o in _fetch_all_cards() if _is_scope_stage(o)]


def fetch_creditagricole() -> list[dict]:
    """Offres Stage + Luxembourg/France, format {"id","title","location","url"} (filtre metier : scope.py)."""
    return [
        {"id": o["id"], "title": o["title"], "location": _place(o), "url": o["url"],
         "entity": o["entity"].strip()}  # entite reelle du groupe (Amundi, LCL...) : affichee sur la carte
        for o in fetch_creditagricole_full()
    ]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        offers = fetch_creditagricole_full()
    except Exception as exc:  # noqa: BLE001 - affichage CLI
        print(f"ERREUR: {exc}")
        sys.exit(1)
    print(f"Stages Luxembourg + France: {len(offers)}")
    for o in offers[:3]:
        print(f"{o['title']} | {o['url']}")
    print("entites:", sorted({o["entity"] for o in offers}))
