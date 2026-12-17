"""Franklin Templeton : stages au Luxembourg via l'API Phenom publique du site carrières (filtre pays côté serveur).

robots.txt (careers.franklintempleton.com, vérifié le 2026-10-29) : « User-agent: * » avec Disallow uniquement sur
*/phenomtrack.min.js, */socialAut, */iauth, */chatbot, */jobcart, */apply, */applythankyou, */px-widgets, */lifeatphenom,
*/workingatphenom, */pxhome*, */glassdoor. Ni /widgets (endpoint POST utilisé) ni /us/en/search-results ne sont interdits.
Le module n'appelle JAMAIS franklintempleton.wd5.myworkdayjobs.com (candidature Workday interdite par robots) et construit
l'URL de l'offre sur careers.franklintempleton.com (sans /apply).

Requêtes par passage : 1 (POST /widgets, ddoKey=refineSearch, selected_fields.country=["Luxembourg"], size 100).
"""
import logging

import requests
from internship_filter import keep_internship  # noqa: E402

log = logging.getLogger("franklintempleton")

HOST = "https://careers.franklintempleton.com"
UA = {"User-Agent": "Mozilla/5.0 (compatible; StageWatch/1.0; veille de stages etudiants Luxembourg; respecte robots.txt)",
      "Content-Type": "application/json"}
SIZE = 100


def _body(selected: dict, size: int, fields: list) -> dict:
    return {"lang": "en_us", "deviceType": "desktop", "country": "us", "pageName": "search-results", "ddoKey": "refineSearch",
            "sortBy": "", "subsearch": "", "from": 0, "jobs": True, "counts": True, "all_fields": fields,
            "size": size, "clearAll": False, "jdsource": "facets", "isSliderEnable": False, "pageId": "page3", "siteType": "external",
            "keywords": "", "global": True, "selected_fields": selected,
            "sort": {"order": "desc", "field": "postedDate"}, "locationData": {}}


def _luxembourg_absent_from_site() -> bool:
    """Controle d'un 0 offre LU : requete SANS filtre pays ; la facette « country » (offres par pays de tout le site) doit
    etre lisible et non vide, et ne pas contenir Luxembourg. True = 0 offre LU legitime (aucune offre LU actuellement)."""
    r = requests.post(HOST + "/widgets", json=_body({}, 1, ["country"]), headers=UA, timeout=25)
    if r.status_code != 200:
        return False
    try:
        rs = r.json()["refineSearch"]
        aggs = {a.get("field"): a.get("value") for a in rs["data"].get("aggregations") or []}
        countries = aggs.get("country")
        return rs["totalHits"] > 0 and isinstance(countries, dict) and len(countries) >= 3 and "Luxembourg" not in countries
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def fetch_franklintempleton() -> list:
    body = _body({"country": ["Luxembourg"]}, SIZE, ["country", "city", "category", "type"])
    r = requests.post(HOST + "/widgets", json=body, headers=UA, timeout=25)
    if r.status_code != 200:
        raise RuntimeError(f"Franklin Templeton: HTTP {r.status_code}")
    try:
        rs = r.json()["refineSearch"]
        jobs, total = rs["data"]["jobs"], rs["totalHits"]
    except (ValueError, KeyError, TypeError):
        raise RuntimeError("Franklin Templeton: réponse Phenom inattendue (structure changée ?)")
    if not isinstance(total, int) or not isinstance(jobs, list):
        raise RuntimeError("Franklin Templeton: totalHits/jobs de type inattendu (structure changée ?)")
    if total > SIZE:
        raise RuntimeError(f"Franklin Templeton: {total} offres LU > {SIZE}, pagination à ajouter")
    if total == 0 or not jobs:
        # 0 offre LU : legitime seulement si la facette pays du site entier (sans filtre) est lisible et sans Luxembourg
        # (constate le 2026-12-07 : 264 offres, 14 pays, aucune au Luxembourg) ; sinon filtre cassé.
        if _luxembourg_absent_from_site():
            return []
        raise RuntimeError("Franklin Templeton: 0 offre pour le filtre pays Luxembourg (filtre cassé ?)")
    out = []
    usable = 0
    for j in jobs:
        seq = str(j.get("jobSeqNo") or "").strip()
        jid = str(j.get("jobId") or j.get("reqId") or "").strip()
        if not seq or not jid or jid == "None":
            log.warning("Franklin Templeton: offre sans jobSeqNo/jobId ignorée: %s", str(j.get("title"))[:80])
            continue
        usable += 1
        title = (j.get("title") or "").strip()
        if (j.get("country") or "") != "Luxembourg" or not keep_internship(title):
            continue
        out.append({"id": jid, "title": title, "location": j.get("city") or "Luxembourg",
                    "url": f"{HOST}/us/en/job/{seq}"})
    if usable == 0:
        raise RuntimeError(f"Franklin Templeton: {len(jobs)} offres sans jobSeqNo/jobId exploitables (structure changée ?)")
    return out


if __name__ == "__main__":
    for j in fetch_franklintempleton():
        print(j)
