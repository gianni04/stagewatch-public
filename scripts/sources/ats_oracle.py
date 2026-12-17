"""Oracle HCM Candidate Experience, recherche par mot-clé « Luxembourg » puis filtre pays LU côté client.

Goldman Sachs : tenant hdpc.fa.us2.oraclecloud.com (robots.txt 404 : aucune restriction), site LateralHiring (« University »
renvoie le même catalogue de 907 offres) ; lien public higher.gs.com/roles/<Id> (robots.txt : « Allow: /roles/ »).
Un second appel sans mot-clé prouve que le catalogue n'est pas vide (un 0 filtré n'est alors pas une panne)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import get, json_of, pause, stages  # noqa: E402

PAGE = 50
MAX_PAGES = 10


def _page(host: str, site: str, keyword: str, offset: int, limit: int) -> dict:
    kw = f"keyword={keyword}," if keyword else ""
    finder = f"findReqs;siteNumber={site},{kw}limit={limit},offset={offset},sortBy=POSTING_DATES_DESC"
    what = f"Oracle {host} offset={offset}"
    data = json_of(get(f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions", what,
                       params={"onlyData": "true", "expand": "requisitionList", "finder": finder}, headers={"Accept": "application/json"}), what)
    try:
        item = data["items"][0]
        if not isinstance(item["TotalJobsCount"], int) or not isinstance(item["requisitionList"], list):
            raise TypeError
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"{what}: schéma inattendu (TotalJobsCount/requisitionList)") from exc
    if item.get("SiteNumber") != site:
        raise RuntimeError(f"{what}: site inattendu {item.get('SiteNumber')!r}")
    return item


def list_oracle_lu(host: str, site: str, url_of, entity: str) -> list[dict]:
    if _page(host, site, "", 0, 1)["TotalJobsCount"] == 0:
        raise RuntimeError(f"Oracle {host}: catalogue vide (0 offre) : site renommé ?")
    out, offset = [], 0
    for _ in range(MAX_PAGES):
        item = _page(host, site, "Luxembourg", offset, PAGE)
        rows = item["requisitionList"]
        for x in rows:
            if x.get("PrimaryLocationCountry") == "LU":
                out.append({"id": str(x["Id"]), "title": x["Title"].strip(), "location": x.get("PrimaryLocation") or "Luxembourg",
                            "country": "LU", "url": url_of(x["Id"]), "entity": entity})
        offset += len(rows)
        if not rows or offset >= item["TotalJobsCount"]:
            return out
        pause()
    raise RuntimeError(f"Oracle {host}: pagination non terminée après {MAX_PAGES} pages")


def fetch_oracle_lu(host: str, site: str, url_of, entity: str) -> list[dict]:
    return stages(list_oracle_lu(host, site, url_of, entity))


def fetch_goldmansachs() -> list[dict]:
    return fetch_oracle_lu("hdpc.fa.us2.oraclecloud.com", "LateralHiring", lambda i: f"https://higher.gs.com/roles/{i}", "Goldman Sachs Luxembourg")


def fetch_efg() -> list[dict]:
    """EFG (tenant fa-eqai-saasfaprod1, site CX_1001, robots.txt 404) : offres LU = EFG Bank (Luxembourg), 56 Grand-Rue ; pas d'offre FR."""
    host = "fa-eqai-saasfaprod1.fa.ocs.oraclecloud.com"
    return fetch_oracle_lu(host, "CX_1001", lambda i: f"https://{host}/hcmUI/CandidateExperience/en/sites/CX_1001/job/{i}", "EFG Bank Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(fetch_goldmansachs())
