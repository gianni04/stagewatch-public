"""Vague 2 « autres » : employeurs non bancaires sur Workday (lecteur générique ats_workday, un tenant par entreprise).

robots.txt de chaque hôte (2026-12-15) : seulement « Disallow: /refreshFacet/ » (et /External-Schroder-Internal/ pour TIAA/Nuveen).
Ce module est classé « Workday » (hôtes myworkdayjobs.com ci-dessous) : cadence et limiteur sériel de http_util s'appliquent."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.ats_workday import fetch_workday  # noqa: E402


def fetch_ares() -> list[dict]:
    return fetch_workday("aresmgmt.wd1.myworkdayjobs.com", "aresmgmt", ["External"], "Ares Luxembourg")


def fetch_troweprice() -> list[dict]:
    return fetch_workday("troweprice.wd5.myworkdayjobs.com", "troweprice", ["TRowePrice", "TRowePriceInternational"], "T. Rowe Price Luxembourg")


def fetch_alliancebernstein() -> list[dict]:
    return fetch_workday("abglobal.wd1.myworkdayjobs.com", "abglobal", ["alliancebernsteincareers"], "AllianceBernstein Luxembourg")


def fetch_nuveen() -> list[dict]:
    return fetch_workday("tiaa.wd1.myworkdayjobs.com", "tiaa", ["Search"], "Nuveen Luxembourg")


def fetch_goodyear() -> list[dict]:
    return fetch_workday("goodyear.wd1.myworkdayjobs.com", "goodyear", ["GoodyearCareers"], "Goodyear Luxembourg")


def fetch_cibc() -> list[dict]:
    return fetch_workday("cibc.wd3.myworkdayjobs.com", "cibc", ["search", "campus"], "CIBC Capital Markets Luxembourg")


def fetch_robeco() -> list[dict]:
    return fetch_workday("robeco.wd3.myworkdayjobs.com", "robeco", ["robecoexternalcareers"], "Robeco Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for fn in (fetch_ares, fetch_troweprice, fetch_alliancebernstein, fetch_nuveen, fetch_goodyear, fetch_cibc, fetch_robeco):
        print(fn.__name__, fn())
