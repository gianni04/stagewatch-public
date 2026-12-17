"""Veille stages Rothschild & Co (Luxembourg + France) via l'API CXS Workday (site Rothschildandco_Lateral).

France : facette pays France + facette workerSubType Intern (resolue dynamiquement) => 1 a 3 pages de plus.

robots.txt (rothschildandco.wd3.myworkdayjobs.com) : Allow /Rothschildandco_Lateral/ et /Rothschildandco_Interns/,
seul /refreshFacet/ est interdit ; l'endpoint /wday/cxs/ n'est pas bloque. Lecture seule, pas de login.
Le site Rothschildandco_Interns est vide (0 offre) : les stages sont publies sur le site Lateral.
"""
import logging
import os
import re
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_france, is_luxembourg  # noqa: E402
from internship_filter import keep_internship, not_internship  # noqa: E402

log = logging.getLogger("rothschildco")

HOST = "rothschildandco.wd3.myworkdayjobs.com"
TENANT = "rothschildandco"
SITE = "Rothschildandco_Lateral"
SITE_INTERNS = "Rothschildandco_Interns"  # sonde aussi : vide a ce jour, mais peut se remplir
API_URL = f"https://{HOST}/wday/cxs/{TENANT}/{SITE}/jobs"
PUBLIC_BASE = f"https://{HOST}/{SITE}"
UA = {"User-Agent": "StageWatch/1.0 (personal internship watch; robots-aware)", "Accept": "application/json"}
PAGE_SIZE = 20
MAX_PAGES = 10
PAUSE = 1.0


def _post(session: requests.Session, applied: dict, offset: int, limit: int, site: str = SITE) -> dict:
    body = {"appliedFacets": applied, "limit": limit, "offset": offset, "searchText": ""}
    r = session.post(f"https://{HOST}/wday/cxs/{TENANT}/{site}/jobs", json=body, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"Rothschild Workday HTTP {r.status_code} (offset={offset})")
    data = r.json()
    if not isinstance(data.get("jobPostings"), list) or not isinstance(data.get("total"), int):
        raise RuntimeError("Rothschild: schema Workday inattendu")
    return data


def _lu_facet(data: dict, name: str = "Luxembourg", required: bool = True) -> str | None:
    for facet in data.get("facets") or []:
        if facet.get("facetParameter") != "locationMainGroup":
            continue
        for group in facet.get("values") or []:
            for value in group.get("values") or []:
                if value.get("descriptor") == name and isinstance(value.get("id"), str):
                    return value["id"]
    if not required:
        return None
    raise RuntimeError(f"Rothschild: facette {name} introuvable (structure changee ?)")


def _intern_subtype_ids(data: dict) -> list[str]:
    """Ids de la facette workerSubType dont le libelle est un stage (Intern...)."""
    for facet in data.get("facets") or []:
        if facet.get("facetParameter") == "workerSubType":
            return [v["id"] for v in facet.get("values") or []
                    if isinstance(v.get("id"), str) and re.search(r"intern|trainee|stagiaire", str(v.get("descriptor")), re.I)]
    return []


def _crawl(session: requests.Session, applied: dict, country: str, site: str = SITE) -> dict:
    offers, total, offset = {}, None, 0
    for _ in range(MAX_PAGES):
        data = _post(session, applied, offset, PAGE_SIZE, site)
        total = data["total"] if total is None else total
        page = data["jobPostings"]
        if not page:
            break
        for p in page:
            path, title, loc = p.get("externalPath"), p.get("title"), p.get("locationsText")
            if not (isinstance(path, str) and path.startswith("/") and isinstance(title, str) and isinstance(loc, str)):
                raise RuntimeError(f"Rothschild: offre incomplete: {str(p)[:200]}")
            req = next((b for b in p.get("bulletFields") or [] if isinstance(b, str) and b.startswith("JR")), path)
            offers[req] = {"id": req, "title": title.strip(), "location": loc.strip(), "country": country, "url": f"https://{HOST}/{site}{path}"}
        offset += len(page)
        if offset >= total:
            break
        time.sleep(PAUSE)
    else:
        raise RuntimeError(f"Rothschild: MAX_PAGES={MAX_PAGES} atteint sans fin de liste")
    if total is None or len(offers) != total:
        raise RuntimeError(f"Rothschild: {len(offers)} offres recues pour total={total}")
    return offers


def fetch_rothschildco() -> list:
    session = requests.Session()
    session.headers.update(UA)
    probe = _post(session, {}, 0, 1)
    if probe["total"] == 0:
        raise RuntimeError("Rothschild: liste Workday globale vide (anomalie)")
    lu_id = _lu_facet(probe)
    time.sleep(PAUSE)
    offers = _crawl(session, {"locationCountry": [lu_id]}, "LU")
    out = [o for o in offers.values() if keep_internship(o["title"])]
    fr_id, intern_ids = _lu_facet(probe, "France", required=False), _intern_subtype_ids(probe)
    if fr_id and intern_ids:  # France : serveur filtre deja sur le type Intern, le metier est filtre par scope.in_scope
        time.sleep(PAUSE)
        fr = _crawl(session, {"locationCountry": [fr_id], "workerSubType": intern_ids}, "FR")
        out += [o for o in fr.values() if not not_internship(o["title"])]
    out += _interns_site(session, {o["id"] for o in out})
    return out


def _interns_site(session: requests.Session, known: set) -> list:
    """Site Interns (secondaire) : tout y est stage ; LU/FR via scope. Une erreur ici ne fait pas tomber la source."""
    try:
        time.sleep(PAUSE)
        if _post(session, {}, 0, 1, SITE_INTERNS)["total"] == 0:
            return []
        time.sleep(PAUSE)
        offers = _crawl(session, {}, "", SITE_INTERNS)
    except (RuntimeError, requests.RequestException, ValueError) as exc:
        log.warning("Rothschild: site %s ignore (%s)", SITE_INTERNS, exc)
        return []
    out = []
    for o in offers.values():
        if o["id"] in known or not_internship(o["title"]):
            continue
        if is_luxembourg(o["location"]):
            o["country"] = "LU"
        elif is_france(o["location"]):
            o["country"] = "FR"
        else:
            continue
        out.append(o)
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for j in fetch_rothschildco():
        print(j["country"], j)
