"""Vague 2 « autres » (hors banques) : une fonction par entreprise sur les lecteurs génériques existants (aucune requête Workday ici).

robots.txt vérifiés le 15/12/2026 : Workable (aucune interdiction), SmartRecruiters (careers.smartrecruiters.com/Avaloq1 : aucune interdiction), Pinpoint (cinven.pinpointhq.com : /wp-admin ignoré, postings.json libre),
Oracle HCM (fa-errt-saasfaprod1 : 404), SuccessFactors (career.fanuc.eu : /applybutton/, /talentcommunity/, /services/...), Phenom (/search-results
non interdit : seuls */apply, */jobcart, */chatbot, */iauth...), Personio (aucune interdiction)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.ats_oracle import fetch_oracle_lu  # noqa: E402
from sources.ats_personio import fetch_personio  # noqa: E402
from sources.ats_phenom import fetch_phenom  # noqa: E402
from sources.ats_smartrecruiters import fetch_smartrecruiters  # noqa: E402
from sources.ats_successfactors import fetch_successfactors  # noqa: E402
from sources.ats_workable import fetch_workable  # noqa: E402
from sources.pinpoint import fetch_pinpoint  # noqa: E402


def fetch_dentons() -> list[dict]:
    return fetch_workable("dentons-europe", "Dentons Luxembourg")


def fetch_cinven() -> list[dict]:
    return fetch_pinpoint("https://cinven.pinpointhq.com", "Cinven")


def fetch_scor() -> list[dict]:
    host = "fa-errt-saasfaprod1.fa.ocs.oraclecloud.com"
    return fetch_oracle_lu(host, "CX_2001", lambda i: f"https://{host}/hcmUI/CandidateExperience/en/sites/CX_2001/job/{i}", "SCOR Luxembourg")


def fetch_fanuc() -> list[dict]:
    return fetch_successfactors("career.fanuc.eu", "", "Fanuc Europe (Luxembourg)")


def fetch_partnersgroup() -> list[dict]:
    return fetch_successfactors("jobs.partnersgroup.com", "", "Partners Group Luxembourg")


def fetch_avaloq() -> list[dict]:
    return fetch_smartrecruiters("Avaloq1", "Avaloq Luxembourg")


def fetch_kuehnenagel() -> list[dict]:
    return fetch_phenom("https://jobs.kuehne-nagel.com", "/global/en", "Kuehne+Nagel Luxembourg")


def fetch_nttdata() -> list[dict]:
    return fetch_phenom("https://careers.nttdata.com", "/global/en", "NTT DATA Luxembourg")


def fetch_dupont() -> list[dict]:
    return fetch_phenom("https://careers.dupont.com", "/us/en", "DuPont Luxembourg")


def fetch_mooretk() -> list[dict]:
    return fetch_personio("moore-tk", "Moore TK Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for fn in (fetch_dentons, fetch_cinven, fetch_scor, fetch_fanuc, fetch_partnersgroup, fetch_avaloq, fetch_kuehnenagel, fetch_nttdata, fetch_dupont, fetch_mooretk):
        print(fn.__name__, fn())
