"""Vague 4 « STATEC » (rangs 201-387 du classement des principaux employeurs, docs/catalogue_employeurs.csv) : lecteurs génériques existants,
un compte par entreprise. robots.txt contrôlé à chaque requête par http_util.install() (lectures réelles du 2026-12-16 sans refus).
Skeeled : SNHBM, INCA (board FR ; le board DE 69d766224547df5ba315b1bf renvoie les mêmes offres) ; Lever : Sfeir (hôte mondial api.lever.co,
l'hôte EU renvoie 404), PM-International (hôte EU) ; SuccessFactors : LISER, Meliá ; Phenom : Thales, DHL ; Breezy : Cronos Europa."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.ats_breezy import fetch_breezy  # noqa: E402
from sources.ats_lever import fetch_lever  # noqa: E402
from sources.ats_phenom import fetch_phenom  # noqa: E402
from sources.ats_skeeled import fetch_skeeled  # noqa: E402
from sources.ats_successfactors import fetch_successfactors  # noqa: E402


def fetch_snhbm() -> list[dict]:
    return fetch_skeeled("668d0b9e19cc935285905586", "SNHBM")


def fetch_inca() -> list[dict]:
    return fetch_skeeled("69d765fa351a7b5f3d3558be", "INCA Ingénieurs Conseils Associés")


def fetch_sfeir() -> list[dict]:
    return fetch_lever("api.lever.co", "sfeir", "Sfeir Benelux")


def fetch_pminternational() -> list[dict]:
    return fetch_lever("api.eu.lever.co", "pm-international", "PM-International")


def fetch_liser() -> list[dict]:
    return fetch_successfactors("jobs.liser.lu", "", "LISER")


def fetch_melia() -> list[dict]:
    return fetch_successfactors("careers.melia.com", "", "Meliá Luxembourg")


def fetch_thales() -> list[dict]:
    return fetch_phenom("https://careers.thalesgroup.com", "/global/en", "Thales Luxembourg")


def fetch_dhl() -> list[dict]:
    return fetch_phenom("https://careers.dhl.com", "/global/en", "DHL Express Luxembourg")


def fetch_cronos() -> list[dict]:
    return fetch_breezy("cronoseuropa", "Cronos Europa Luxembourg")


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    for fn in (fetch_snhbm, fetch_inca, fetch_sfeir, fetch_pminternational, fetch_liser, fetch_melia, fetch_thales, fetch_dhl, fetch_cronos):
        print(fn.__name__, [(j["title"], j.get("kind")) for j in fn()], flush=True)
