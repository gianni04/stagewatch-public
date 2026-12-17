"""Veille stages ArcelorMittal au Luxembourg via l'ATS Oracle HCM Candidate Experience (site CX_4001).

Page carrière officielle : corporate.arcelormittal.com/careers/search-our-jobs (robots.txt : Allow: /).
La liste est servie par emfg.fa.em4.oraclecloud.com (robots.txt : 404, donc aucune restriction).
Requêtes : API REST recruitingCEJobRequisitions en lecture seule, mots-clés Luxembourg / stage / stagiaire /
internship / trainee, sans login ni contournement. Filtre LU + FR sur le pays (PrimaryLocationCountry) ou le lieu.
"""
import os
import re
import sys
import time
from urllib.parse import quote

import requests
from internship_filter import keep_internship  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402

HOST = "https://emfg.fa.em4.oraclecloud.com"
SITE = "CX_4001"
API = HOST + "/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
JOB_URL = HOST + "/hcmUI/CandidateExperience/en/sites/CX_4001/job/{}"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
      "Accept": "application/json"}
QUERIES = ("Luxembourg", "stage", "stagiaire", "internship", "trainee")  # les stages FR sortent déjà de « stage »/« stagiaire »/« internship »
LIMIT = 24
MAX_PAGES = 3
PAUSE = 1.0


def _search(keyword: str, offset: int) -> tuple[int, list]:
    finder = (f"findReqs;siteNumber={SITE},keyword={quote(keyword)},"
              f"facetsList=LOCATIONS%3BWORK_LOCATIONS%3BTITLES%3BCATEGORIES%3BORGANIZATIONS%3BPOSTING_DATES%3BFLEX_FIELDS,"
              f"limit={LIMIT},offset={offset},sortBy=POSTING_DATES_DESC")
    r = requests.get(API, params={"onlyData": "true", "expand": "requisitionList.secondaryLocations",
                                  "finder": finder}, headers=UA, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"ArcelorMittal Oracle HTTP {r.status_code} (mot-clé {keyword!r})")
    try:
        item = r.json()["items"][0]
        return int(item["TotalJobsCount"]), item["requisitionList"]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise RuntimeError(f"ArcelorMittal: schéma JSON inattendu (mot-clé {keyword!r})") from exc


FR = re.compile(r"\bFrance\b|\bParis\b|La D[ée]fense|Puteaux|Courbevoie|Nanterre|Neuilly|Levallois|Boulogne-Billancourt|Issy-les-Moulineaux|Montrouge|Saint-Denis|Lyon|Marseille|Lille|Bordeaux|Toulouse|Nantes|Strasbourg|Rennes|Nice\b|Montpellier|Grenoble|Rueil|V[ée]lizy", re.I)


def _is_lu(req: dict) -> bool:
    if is_luxembourg(req.get("PrimaryLocation") or "", req.get("PrimaryLocationCountry")):
        return True
    sec = req.get("secondaryLocations")
    return isinstance(sec, list) and any(
        isinstance(loc, dict) and is_luxembourg(loc.get("Name") or "", loc.get("CountryCode")) for loc in sec)


def _is_fr(req: dict) -> bool:
    return req.get("PrimaryLocationCountry") == "FR" or bool(FR.search(req.get("PrimaryLocation") or ""))


# (d) perimetre metier propre a la source : stages finance uniquement (pas production/HSE)
FINANCE = re.compile(r"financ|treasur|trésor|tresor|comptab|accounting|controll|contrôle de gestion"
                     r"|audit|\btax|fiscal|risk|risque|reporting|fp&a|credit", re.I)


def _is_stage(title: str) -> bool:
    """Stage finance uniquement (les stages production/maintenance/HSE ne sont pas visés)."""
    return keep_internship(title) and bool(FINANCE.search(title))


def fetch_arcelormittal() -> list:
    reqs, total_seen, first = {}, 0, True
    for kw in QUERIES:
        offset = 0
        for _ in range(MAX_PAGES):
            if not first:
                time.sleep(PAUSE)
            first = False
            total, page = _search(kw, offset)
            if kw == "Luxembourg" and offset == 0:
                total_seen = total
                if total == 0:
                    raise RuntimeError("ArcelorMittal: 0 offre au total sur l'ATS (structure changée ?)")
            for r in page:
                reqs[r["Id"]] = r
            offset += LIMIT
            if offset >= total or not page:
                break
        else:
            raise RuntimeError(f"ArcelorMittal: MAX_PAGES={MAX_PAGES} atteint (mot-clé {kw!r}, total={total})")
    if reqs and not any(_is_lu(r) for r in reqs.values()):
        raise RuntimeError("ArcelorMittal: aucune offre reconnue comme LU (champ lieu changé ?)")
    out = []
    for rid, r in reqs.items():
        if (_is_lu(r) or _is_fr(r)) and _is_stage(r.get("Title", "")):  # FR : filtre métier global (banks_scanner)
            out.append({"id": rid, "title": r["Title"].strip(),
                        "location": r.get("PrimaryLocation") or "Luxembourg",
                        "country": r.get("PrimaryLocationCountry") or "", "url": JOB_URL.format(rid)})
    return out


if __name__ == "__main__":
    for j in fetch_arcelormittal():
        print(j)
