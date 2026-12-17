"""Vague 3 « associations » (ACA, LPEA) : membres hors Workday, sur les lecteurs génériques existants (Workable, Personio, Ashby, Lever, Greenhouse, Pinpoint, Recruitee).

Ids repérés sur le lien carrières du site du membre (annuaire ACA / LPEA, 15/12/2026). robots.txt vérifié à chaque requête par http_util à la lecture réelle du
15/12/2026 (Workable, Personio, Ashby, Lever, Greenhouse : aucune interdiction sur l'API ; Pinpoint convexin : /mydata, /admin, /companies seulement ;
Recruitee : /v/ seulement)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.ats_ashby import fetch_ashby  # noqa: E402
from sources.ats_greenhouse import fetch_greenhouse  # noqa: E402
from sources.ats_lever import fetch_lever  # noqa: E402
from sources.ats_personio import fetch_personio  # noqa: E402
from sources.ats_recruitee import fetch_recruitee  # noqa: E402
from sources.ats_workable import fetch_workable  # noqa: E402
from sources.pinpoint import fetch_pinpoint  # noqa: E402


def fetch_fefundinfo() -> list[dict]:
    return fetch_workable("fe-fundinfo", "FE fundinfo Luxembourg")


def fetch_avega() -> list[dict]:
    return fetch_personio("avega", "Avega Luxembourg")


def fetch_primeaifm() -> list[dict]:
    return fetch_personio("primecapital-ag", "Prime AIFM Luxembourg")


def fetch_dmfinancial() -> list[dict]:
    return fetch_personio("dm-financial", "DM Financial Luxembourg")


def fetch_norvestor() -> list[dict]:
    return fetch_personio("norvestor", "Norvestor Luxembourg")


def fetch_pemberton() -> list[dict]:
    return fetch_ashby("Pemberton", "Pemberton Luxembourg")


def fetch_rfa() -> list[dict]:
    return fetch_lever("api.lever.co", "rfa-2", "RFA Luxembourg")


def fetch_tpg() -> list[dict]:
    return fetch_greenhouse("tpgcareers", "TPG Luxembourg")


def fetch_convex() -> list[dict]:
    return fetch_pinpoint("https://convexin.pinpointhq.com", "Convex Europe")


def fetch_finologee() -> list[dict]:
    return fetch_recruitee("apply.finologee.com", "Finologee")


def fetch_ikpartners() -> list[dict]:
    return fetch_recruitee("ikpartners.recruitee.com", "IK Partners Luxembourg")


def fetch_carta() -> list[dict]:
    return fetch_greenhouse("carta", "Carta Luxembourg")
