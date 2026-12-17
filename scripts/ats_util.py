"""Outils communs des lecteurs ATS génériques (sources/ats_*.py) : GET poli, filtres LU/FR et titre de stage.

Le contrôle robots.txt et le User-Agent honnête sont imposés globalement par http_util.install() (appelé au démarrage du scanner)."""
from __future__ import annotations

import html
import re
import time

import requests

from internship_filter import keep_internship
from scope import is_france, is_luxembourg

TIMEOUT = (10, 30)
PAUSE = 1.2  # s entre deux pages d'un même site
HEADERS = {"User-Agent": "StageWatch/1.0 (personal internship watch; robots-aware)"}


def get(url: str, what: str, *, params=None, headers=None, json_body=None, encoding="utf-8") -> requests.Response:
    """GET (ou POST si json_body) ; lève RuntimeError sur toute réponse autre que 200 (jamais de liste vide sur erreur)."""
    h = {**HEADERS, **(headers or {})}
    try:
        r = (requests.post(url, json=json_body, headers=h, timeout=TIMEOUT) if json_body is not None
             else requests.get(url, params=params, headers=h, timeout=TIMEOUT))
    except requests.RequestException as exc:
        raise RuntimeError(f"{what}: requête échouée ({type(exc).__name__}: {exc})") from exc
    if r.status_code != 200:
        raise RuntimeError(f"{what}: HTTP {r.status_code}")
    if encoding:
        r.encoding = encoding
    return r


def json_of(r: requests.Response, what: str):
    try:
        return r.json()
    except ValueError as exc:
        raise RuntimeError(f"{what}: JSON invalide (structure changée ?)") from exc


def clean(text: str) -> str:
    """Texte HTML -> texte brut (balises retirées, entités décodées, espaces normalisés)."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text or "")).split())


def lu_or_fr(location: str, country: str = "") -> bool:
    return is_luxembourg(location, country) or is_france(location, country)


def stages(jobs: list) -> list:
    """Garde les titres de stage (règle unique internship_filter), sans doublon d'id."""
    seen, out = set(), []
    for j in jobs:
        if j["id"] not in seen and keep_internship(j["title"]):
            seen.add(j["id"])
            out.append(j)
    return out


def pause() -> None:
    time.sleep(PAUSE)
