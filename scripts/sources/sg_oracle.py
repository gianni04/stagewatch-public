"""Société Générale : site Oracle HCM CX_1 (fa-erng-saasfaprod1), stages France + Luxembourg.

Tenant vérifié le 09/12/2026 : textes « Rejoindre SG », unités INIM/GSCI (SG Global Solution Centre) ; 271 offres,
pays IN/FR/RO/HK/KR, aucune LU. robots.txt de l'hôte : 404 (RFC 9309 : pas de restriction), API publique sans jeton.
L'API de recherche de sources/sg.py (api.socgen.com) expose DÉJÀ ces offres avec le même identifiant (« 1375 » = id Oracle),
donc la fusion se fait par id : sg.py prime (lien careers.societegenerale.com), cette source ne ramène que ce qui manque
(offre pas encore indexée côté careers, ou titre sans mot de stage absent de la recherche INTERNSHIP).
Filtre pays LU/FR + titre de stage ici ; le périmètre métier France est ensuite appliqué par scope.in_scope.
"""
from __future__ import annotations

import logging
import re
import time

import requests

from internship_filter import is_internship, not_internship

log = logging.getLogger("sg_oracle")

HOST = "fa-erng-saasfaprod1.fa.ocs.oraclecloud.com"
SITE = "CX_1"
API = f"https://{HOST}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
PUBLIC = f"https://{HOST}/hcmUI/CandidateExperience/fr/sites/{SITE}/job/"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
PAGE = 50
MAX_PAGES = 12


def fetch_sg_oracle() -> list[dict]:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    robots = s.get(f"https://{HOST}/robots.txt", timeout=TIMEOUT)
    if robots.status_code == 200 and re.search(r"(?im)^disallow:\s*/(hcmRestApi)?\s*$", robots.text):
        raise RuntimeError("SG Oracle: robots.txt interdit l'API")
    reqs, offset, total = [], 0, None
    for _ in range(MAX_PAGES):
        if total is not None and offset >= total:
            break
        if offset:
            time.sleep(1)
        finder = f"findReqs;siteNumber={SITE},limit={PAGE},offset={offset},sortBy=POSTING_DATES_DESC"
        r = s.get(API, params={"onlyData": "true", "expand": "requisitionList", "finder": finder}, timeout=TIMEOUT)
        r.raise_for_status()
        try:
            item = r.json()["items"][0]
            total, rows = item["TotalJobsCount"], item["requisitionList"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"SG Oracle: schéma JSON inattendu à offset={offset}") from exc
        if not isinstance(total, int) or not isinstance(rows, list):
            raise RuntimeError("SG Oracle: schéma JSON inattendu (total/liste)")
        if item.get("SiteNumber") != SITE:
            raise RuntimeError(f"SG Oracle: site inattendu {item.get('SiteNumber')!r}")
        if not rows and offset < total:
            raise RuntimeError(f"SG Oracle: page vide à offset={offset} alors que total={total}")
        reqs += rows
        offset += PAGE
    else:
        if total is not None and offset < total:
            raise RuntimeError(f"SG Oracle: pagination non terminée après {MAX_PAGES} pages (total={total})")
    if not reqs:
        raise RuntimeError("SG Oracle: 0 offre au total (anomalie)")
    if not any(x.get("PrimaryLocationCountry") for x in reqs):
        raise RuntimeError("SG Oracle: aucun pays dans les offres (champ renommé ?)")
    return [{"id": str(x["Id"]), "title": x["Title"].strip(), "location": x.get("PrimaryLocation") or "France",
             "country": x.get("PrimaryLocationCountry") or "", "url": PUBLIC + str(x["Id"])}
            for x in reqs if x.get("PrimaryLocationCountry") in ("LU", "FR")
            and is_internship(x.get("Title") or "") and not not_internship(x.get("Title") or "")]


def fetch_sg_with_oracle(fetch_sg) -> list[dict]:
    """sg.py (prioritaire) + stages du site Oracle ; même id = même offre (unique_ids garde la première).

    Une panne Oracle ne coupe pas les alertes SG : elle est journalisée, la liste sg.py est renvoyée seule."""
    jobs = list(fetch_sg())
    try:
        jobs += fetch_sg_oracle()
    except Exception as exc:  # noqa: BLE001 : source additionnelle, ne doit pas masquer sg.py
        log.error("SG Oracle indisponible, liste sg.py seule : %s: %s", type(exc).__name__, exc)
    return jobs
