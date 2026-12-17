"""M&G (M&G plc / M&G Luxembourg) : stages au Luxembourg.

ATS : Workday, site « mandgprudential » (mgpru.wd3.myworkdayjobs.com), lien depuis group.mandg.com/careers.
Lecture via l'API CXS que le site utilise lui-même : POST /wday/cxs/mgpru/mandgprudential/jobs
et GET .../job/<externalPath> pour les offres multi-sites (« N Locations »).
robots.txt (mgpru.wd3.myworkdayjobs.com) : « Allow: /mandgprudential/ » ; seul /refreshFacet/ est
interdit, non utilisé ici. (group.mandg.com : seuls des bots nommés sont bloqués, pas le nôtre.)
"""
import logging
import re
import time

import requests
from internship_filter import keep_internship  # noqa: E402

log = logging.getLogger("mandg")

HOST = "https://mgpru.wd3.myworkdayjobs.com"
API = HOST + "/wday/cxs/mgpru/mandgprudential"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
      "Accept": "application/json", "Content-Type": "application/json"}
KEYWORDS = ["Luxembourg", "intern", "internship", "trainee"]
LU = re.compile(r"Luxembourg|Kirchberg|Munsbach|Leudelange|Belval|Esch-sur-Alzette|Strassen|Bertrange|Howald"
                r"|Senningerberg|Findel|Windhof|Bettembourg|Gasperich|Contern|Mamer|Capellen|\bLUX?\b", re.I)
MAX_PAGES = 10  # pages de 20 par mot-clé


def _search(keyword: str, offset: int) -> dict:
    body = {"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": keyword}
    r = requests.post(API + "/jobs", json=body, headers=UA, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"M&G: HTTP {r.status_code} sur Workday jobs (keyword={keyword!r})")
    try:
        data = r.json()
    except ValueError as exc:
        raise RuntimeError("M&G: réponse Workday non JSON") from exc
    if not isinstance(data, dict) or "jobPostings" not in data or "total" not in data:
        raise RuntimeError("M&G: structure de réponse Workday inattendue")
    return data


def _json(r) -> dict:
    try:
        d = r.json()
    except ValueError as exc:
        raise RuntimeError("M&G: détail Workday non JSON") from exc
    return d if isinstance(d, dict) else {}


def _is_lu_detail(path: str) -> bool:
    r = requests.get(API + path, headers=UA, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"M&G: HTTP {r.status_code} sur détail {path}")
    info = _json(r).get("jobPostingInfo") or {}
    places = [info.get("location") or ""] + list(info.get("additionalLocations") or [])
    return any(LU.search(p) for p in places)


def fetch_mandg() -> list:
    seen, first = {}, True
    for kw in KEYWORDS:
        total = None  # Workday ne renvoie le total qu'à offset 0 : on garde le 1er
        for page in range(MAX_PAGES):
            offset = page * 20
            if not first:
                time.sleep(1)
            first = False
            data = _search(kw, offset)
            if total is None:
                total = int(data["total"])
            posts = data["jobPostings"]
            for p in posts:
                if p.get("externalPath"):  # Workday renvoie parfois une entrée sans lien
                    seen[p["externalPath"]] = p
            if not posts or offset + 20 >= total:
                break
        else:
            raise RuntimeError(f"M&G: plafond de {MAX_PAGES} pages atteint (mot-clé {kw!r}, total={total})")
    if not seen:
        raise RuntimeError("M&G: 0 offre au total sur Workday (structure changée ?)")
    out, errors, tried = [], 0, 0
    for path, p in seen.items():
        title = (p.get("title") or "").strip()
        if not keep_internship(title):
            continue
        loc = p.get("locationsText") or ""
        tried += 1
        try:
            if LU.search(loc):
                is_lu = True
            elif "Location" in loc:  # « N Locations » : vérifier le détail
                time.sleep(1)
                is_lu = _is_lu_detail(path)
            else:
                is_lu = False
            if not is_lu:
                continue
        except (RuntimeError, requests.RequestException) as exc:
            errors += 1  # une fiche en erreur ne fait pas tomber la source
            log.warning("M&G: fiche détail %s ignorée: %s", path, exc)
            continue
        rid = re.search(r"(R\d+(?:-\d+)?)$", path)
        out.append({"id": rid.group(1) if rid else path, "title": title, "location": "Luxembourg",
                    "url": HOST + "/en-US/mandgprudential" + path})
    if tried and errors == tried:
        raise RuntimeError(f"M&G: les {tried} fiches détail ont échoué")
    return out


if __name__ == "__main__":
    offres = fetch_mandg()
    print(f"{len(offres)} stage(s) LU")
    for o in offres:
        print(o)
