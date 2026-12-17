"""Vague 3 « associations » (ACA, LPEA) : membres sur Workday (lecteur générique ats_workday, un tenant par entreprise).

Tenants repérés sur le lien carrières du site du membre (annuaire ACA / LPEA, 15/12/2026) ; robots.txt vérifié à chaque requête par http_util
(aucune interdiction rencontrée à la lecture réelle du 15/12/2026). Ce module est classé « Workday » : cadence et limiteur sériel de http_util s'appliquent."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.ats_workday import fetch_workday  # noqa: E402


def fetch_eisneramper() -> list[dict]:
    return fetch_workday("eisneramper.wd1.myworkdayjobs.com", "eisneramper", ["EisnerAmper_External"], "EisnerAmper Luxembourg")


def fetch_aig() -> list[dict]:
    return fetch_workday("aig.wd1.myworkdayjobs.com", "aig", ["aig"], "AIG Europe Luxembourg")


def fetch_sompo() -> list[dict]:
    return fetch_workday("endurance.wd103.myworkdayjobs.com", "endurance", ["SompoInternational"], "SI Insurance (Europe) / Sompo International")


def fetch_lloydseurope() -> list[dict]:
    return fetch_workday("lloyds.wd3.myworkdayjobs.com", "lloyds", ["Lloyds-of-London"], "Lloyd's Insurance Company (Lloyd's Europe)")


def fetch_broadridge() -> list[dict]:
    return fetch_workday("broadridge.wd5.myworkdayjobs.com", "broadridge", ["Careers"], "Acolin Luxembourg (Broadridge)")


def fetch_icg() -> list[dict]:
    return fetch_workday("icg.wd3.myworkdayjobs.com", "icg", ["external_careers"], "ICG Luxembourg")


def fetch_hoganlovells() -> list[dict]:
    return fetch_workday("hoganlovells.wd3.myworkdayjobs.com", "hoganlovells", ["Search"], "Hogan Lovells Luxembourg")


def fetch_mourant() -> list[dict]:
    return fetch_workday("mourant.wd103.myworkdayjobs.com", "mourant", ["mourantcareers"], "Mourant Luxembourg")


def fetch_nortonrose() -> list[dict]:
    return fetch_workday("nrf.wd3.myworkdayjobs.com", "nrf", ["External"], "Norton Rose Fulbright Luxembourg")


def fetch_sei() -> list[dict]:
    return fetch_workday("seic.wd1.myworkdayjobs.com", "seic", ["SEI_Global_Services"], "SEI Investments Luxembourg")


def fetch_triton() -> list[dict]:
    return fetch_workday("tritonpartners.wd3.myworkdayjobs.com", "tritonpartners", ["External"], "Triton Luxembourg")


def fetch_goodwin() -> list[dict]:
    return fetch_workday("goodwinprocter.wd5.myworkdayjobs.com", "goodwinprocter", ["External_Careers"], "Goodwin Procter Luxembourg")


def fetch_corpay() -> list[dict]:
    return fetch_workday("corpay.wd103.myworkdayjobs.com", "corpay", ["Ext_001"], "Corpay Luxembourg")


def fetch_simpsonthacher() -> list[dict]:
    return fetch_workday("stblaw.wd1.myworkdayjobs.com", "stblaw", ["careers"], "Simpson Thacher Luxembourg")
