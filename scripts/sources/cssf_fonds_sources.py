"""Vague 5 « CSSF fonds » 2026-12 (docs/catalogue_cssf_fonds.csv) : sociétés de gestion (ManCos chapitres 15/16) et gestionnaires de FIA (AIFM) des listes CSSF
https://www.cssf.lu/wp-content/uploads/NUMERO_SIGNALETIQUE_SOCIETE_DE_GESTION.zip et IDENTIFIANTS_AIFM.zip (fichiers du 2026-12-17).
Lecteurs génériques existants : Lever (Harrison Street) et BambooHR (nouveau lecteur ats_bamboohr : BlueOrchard).
robots.txt contrôlé à chaque requête par http_util.install() ; lectures réelles du 2026-12-17."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.ats_bamboohr import fetch_bamboohr  # noqa: E402
from sources.ats_lever import fetch_lever  # noqa: E402


def fetch_harrison_street() -> list[dict]:
    return fetch_lever("api.lever.co", "harrisonst", "Harrison Street Luxembourg")


def fetch_blueorchard() -> list[dict]:
    return fetch_bamboohr("blueorchard", "BlueOrchard Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for fn in (fetch_harrison_street, fetch_blueorchard):
        print(fn.__name__, [(j["title"], j["location"]) for j in fn()])
