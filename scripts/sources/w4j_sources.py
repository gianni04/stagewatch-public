"""Vague 4 « repasse JS » (associations ACA / LPEA) : membres dont le lien carrières n'était pas dans le HTML statique de l'accueil.

Lecteurs génériques existants uniquement ; ids repérés le 16/12/2026 sur la page carrières du site du membre.
robots.txt (lecture réelle 16/12/2026) : Personio embankment.jobs.personio.com et Recruitee (careers.paipartners.com : « Disallow: /v/ » seulement ;
legalfly.recruitee.com) n'interdisent pas l'API ; http_util le revérifie à chaque requête."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.ats_personio import fetch_personio  # noqa: E402
from sources.ats_recruitee import fetch_recruitee  # noqa: E402


def fetch_embankment() -> list[dict]:
    return fetch_personio("embankment", "Embankment Luxembourg")


def fetch_legalfly() -> list[dict]:
    return fetch_recruitee("legalfly.recruitee.com", "Legalfly Luxembourg")


def fetch_paipartners() -> list[dict]:
    return fetch_recruitee("careers.paipartners.com", "PAI Partners Luxembourg")
