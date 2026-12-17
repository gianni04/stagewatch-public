"""Vague 3 « employeurs » (classement STATEC des principaux employeurs) : lecteurs génériques existants, un compte par entreprise.

robots.txt vérifié le 15/12/2026 : careers.smartrecruiters.com, apply.workable.com et jobs.issworld.com (SuccessFactors : seuls /applybutton/, /talentcommunity/... interdits) n'interdisent pas les pages lues."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.ats_smartrecruiters import fetch_smartrecruiters  # noqa: E402
from sources.ats_successfactors import fetch_successfactors  # noqa: E402
from sources.ats_workable import fetch_workable  # noqa: E402


def fetch_averydennison() -> list[dict]:
    return fetch_smartrecruiters("AveryDennison", "Avery Dennison Luxembourg")  # usine de Rodange : 6 offres LU au test


def fetch_arhs() -> list[dict]:
    return fetch_smartrecruiters("ARHS", "ARHS Luxembourg")  # ARHS Developments + ARHS Cube (même compte) : 9 offres LU au test


def fetch_sword() -> list[dict]:
    return fetch_workable("sword-group", "Sword Technologies Luxembourg")


def fetch_iss() -> list[dict]:
    return fetch_successfactors("jobs.issworld.com", "", "ISS Luxembourg")  # 0 offre LU au test (« currently no open positions »)


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    for fn in (fetch_averydennison, fetch_arhs, fetch_sword, fetch_iss):
        print(fn.__name__, fn())
