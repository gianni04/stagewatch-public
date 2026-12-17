"""Stages Citco au Luxembourg : API REST publique Oracle HCM Candidate Experience (site CX_1).

robots.txt : https://www.citco.com/robots.txt autorise tout sauf /cpresources/ et /uploads/documents/.
Hote de l'API fa-euxc-saasfaprod1.fa.ocs.oraclecloud.com/robots.txt : HTTP 404, donc pas de restriction
(RFC 9309 : 4xx = aucune restriction). Seul le GET en lecture de recruitingCEJobRequisitions est appele
(mot-cle "intern", pagination offset/limit), aucun POST, aucun login. 1 s de pause, 10 pages au maximum.
"""
import re
import time

import requests
from internship_filter import keep_internship  # noqa: E402

HOST = "https://fa-euxc-saasfaprod1.fa.ocs.oraclecloud.com"
API = HOST + "/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
SITE_URL = HOST + "/hcmUI/CandidateExperience/en/sites/CX_1/job/"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
      "Accept": "application/json"}
PAGE = 50
DELAY_S = 1.0
MAX_PAGES = 20  # le mot-clé « intern » ramène aussi « International » : ~355 résultats
KEYWORDS = ("intern", "stage")  # 2e requete : offres FR « stage » sans « intern »
LU = re.compile(r"Luxembourg|Kirchberg|Munsbach|Leudelange|Belval|\bEsch\b|Strassen|Bertrange|Howald|Senningerberg|Findel|Windhof|Bettembourg|Gasperich|Contern|Mamer|Capellen|\bLUX?\b", re.I)


FR = re.compile(r"\bFrance\b|\bParis\b|La D[ée]fense|Puteaux|Courbevoie|Nanterre|Neuilly|Levallois|Boulogne-Billancourt|Issy-les-Moulineaux|Montrouge|Saint-Denis|Lyon|Marseille|Lille|Bordeaux|Toulouse|Nantes|Strasbourg|Rennes|Nice\b|Montpellier|Grenoble|Rueil|V[ée]lizy", re.I)


def _page(offset: int, keyword: str = KEYWORDS[0]) -> dict:
    finder = f"findReqs;siteNumber=CX_1,keyword=%22{keyword}%22,limit={PAGE},offset={offset}"
    url = f"{API}?onlyData=true&expand=requisitionList.secondaryLocations&finder={finder}"  # finder deja encode
    r = requests.get(url, headers=UA, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"Citco/Oracle HTTP {r.status_code} (offset={offset})")
    try:
        data = r.json()
    except ValueError as exc:
        raise RuntimeError("Citco: réponse Oracle non JSON") from exc
    items = data.get("items") if isinstance(data, dict) else None
    if not items or "requisitionList" not in items[0] or not isinstance(items[0].get("TotalJobsCount"), int):
        raise RuntimeError("Citco: schema Oracle inattendu (structure changee ?)")
    return items[0]


def _collect(keyword: str, seen: dict) -> None:
    offset, reqs = 0, 0
    while True:
        if reqs >= MAX_PAGES:
            raise RuntimeError(f"Citco: MAX_PAGES={MAX_PAGES} atteint sans fin de liste")
        item = _page(offset, keyword)
        reqs += 1
        total = item["TotalJobsCount"]
        rows = item["requisitionList"] or []
        if not rows:
            if offset < total:
                raise RuntimeError(f"Citco: page vide a offset={offset} alors que total={total}")
            break
        for r in rows:
            seen.setdefault(str(r["Id"]), r)
        offset += len(rows)
        if offset >= total:
            break
        time.sleep(DELAY_S)


def fetch_citco() -> list:
    seen: dict = {}
    for i, kw in enumerate(KEYWORDS):
        if i:
            time.sleep(DELAY_S)
        _collect(kw, seen)
    if seen and not any(r.get("PrimaryLocation") or r.get("PrimaryLocationCountry") for r in seen.values()):
        raise RuntimeError("Citco: aucun lieu dans les offres (champ renommé ?)")
    stages = []
    for rid, r in seen.items():
        title, loc = r.get("Title", ""), r.get("PrimaryLocation") or ""
        cc = r.get("PrimaryLocationCountry") or ""
        in_zone = LU.search(loc) or cc in ("LU", "FR") or FR.search(loc)  # LU + FR (filtre métier FR : banks_scanner)
        if in_zone and keep_internship(title):
            stages.append({"id": rid, "title": title.strip(), "location": loc.strip() or "Luxembourg",
                           "country": cc, "url": SITE_URL + rid})
    return stages


if __name__ == "__main__":
    for j in fetch_citco():
        print(j)
