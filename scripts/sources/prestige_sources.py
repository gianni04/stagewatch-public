"""Vague « Prestige » 2026-12 (docs/catalogue_prestige.csv) : employeurs prestigieux de la finance avec bureau à Paris (et/ou Luxembourg),
lecteurs génériques existants + tal.net et Teamtailor. robots.txt contrôlé à chaque requête par http_util.install() (lectures réelles du 2026-12-17).
Lecteurs à lieu paramétré (Paris) : Phenom (BCG), SuccessFactors (CFM, Fitch), TalentBrew (Moody's, GeoNames Paris 2988507),
SmartRecruiters (Roland Berger, Sycomore). Workday (Kearney, Freshfields) : module séparé prestige_workday.py (limiteur sériel de http_util).
tal.net (Jefferies, Moelis, Perella Weinberg, L.E.K.) : seules les listes d'offres jobboard sont lues (jamais /agent/, /ats/, /channel/), pause 10 s (Crawl-delay)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.ats_greenhouse import fetch_greenhouse  # noqa: E402
from sources.ats_phenom import fetch_phenom  # noqa: E402
from sources.ats_smartrecruiters import fetch_smartrecruiters  # noqa: E402
from sources.ats_successfactors import fetch_successfactors  # noqa: E402
from sources.ats_talentbrew import fetch_talentbrew  # noqa: E402
from sources.ats_talnet import fetch_talnet  # noqa: E402
from sources.ats_teamtailor import fetch_teamtailor  # noqa: E402

PARIS_GEONAMES = "2988507"


def _talnet(host: str, app: str, board: int) -> str:
    return f"https://{host}.tal.net/vx/lang-en-GB/mobile-0/{app}/brand-4/candidate/jobboard/vacancy/{board}/adv/"


def fetch_jefferies() -> list[dict]:
    return fetch_talnet([_talnet("jefferies", "appcentre-ext", 2)], "Jefferies Paris")


def fetch_moelis() -> list[dict]:
    return fetch_talnet([_talnet("moelis-careers", "appcentre-ext", 2)], "Moelis Paris")


def fetch_pwp() -> list[dict]:
    return fetch_talnet([_talnet("pwpcareers", "appcentre-pwpext", 2)], "Perella Weinberg Partners Paris")


def fetch_lek() -> list[dict]:
    return fetch_talnet(["https://lek.tal.net/vx/lang-en-GB/mobile-0/system-42/appcentre-1/brand-2/candidate/jobboard/vacancy/1/adv/"], "L.E.K. Consulting Paris")


def fetch_kepler() -> list[dict]:
    return fetch_teamtailor("keplercheuvreux", "Kepler Cheuvreux Paris")


def fetch_bcg() -> list[dict]:
    return fetch_phenom("https://careers.bcg.com", "/global/en", "BCG Paris", "Paris")


def fetch_cfm() -> list[dict]:
    return fetch_successfactors("jobs.cfm.com", "", "CFM Paris", "Paris")


def fetch_fitch() -> list[dict]:
    return fetch_successfactors("careers.fitch.group", "", "Fitch Ratings Paris", "Paris")


def fetch_moodys() -> list[dict]:
    return fetch_talentbrew("https://careers.moodys.com", "/en/search-jobs", "Moody's Paris", PARIS_GEONAMES)


def fetch_point72() -> list[dict]:
    return fetch_greenhouse("point72", "Point72 Paris")


def fetch_squarepoint() -> list[dict]:
    return fetch_greenhouse("squarepointcapital", "Squarepoint Capital Paris")


def fetch_jump() -> list[dict]:
    return fetch_greenhouse("jumptrading", "Jump Trading Paris")


def fetch_tower() -> list[dict]:
    return fetch_greenhouse("towerresearchcapital", "Tower Research Capital Paris")


def fetch_rolandberger() -> list[dict]:
    return fetch_smartrecruiters("RolandBerger", "Roland Berger Paris", "Paris")


def fetch_sycomore() -> list[dict]:
    return fetch_smartrecruiters("SycomoreAssetManagement", "Sycomore AM Paris", "Paris")


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    from sources.prestige_sites import fetch_comgest, fetch_euronext
    for fn in (fetch_jefferies, fetch_moelis, fetch_pwp, fetch_lek, fetch_kepler, fetch_bcg, fetch_cfm, fetch_fitch, fetch_moodys, fetch_point72,
               fetch_squarepoint, fetch_jump, fetch_tower, fetch_rolandberger, fetch_sycomore, fetch_euronext, fetch_comgest):
        try:
            print(fn.__name__, [(j["title"][:70], j.get("location", "")[:20]) for j in fn()], flush=True)
        except Exception as exc:  # sonde manuelle : on affiche l'erreur au lieu de s'arrêter
            print(fn.__name__, "ERREUR", exc, flush=True)
