"""Veille iAgora (job board international) : stages au Luxembourg (agrégateur, comme student.lu).

Page HTML rendue serveur : https://www.iagora.com/work/en/internships/luxembourg?offset=N (50 offres par page, 151 le 2026-12-15 ;
l'ordre n'est pas chronologique : on lit toutes les pages, plafond MAX_PAGES). Ligne = #offer-list .listings-row ; id = numéro final
de /work/en/offer/internship-luxembourg-<domaine>/<id> ; titre = lien (tronqué à ~80 caractères par le site) ; lieu et domaine
dans .line2. Seules les offres classées « internship » par le site (début du slug) sont gardées (les titres n'ont pas toujours
le mot stage) ; alternance / CDI écartés ensuite par internship_filter.job_excluded.
robots.txt (2026-12-15) : « User-agent: * » interdit /work/en/filter/, /unijob/, /app/, /registration/, connexion, profils, et
déclare Crawl-Delay: 10 (http_util ne l'applique pas : PAUSE = 10 s entre pages, 4 requêtes par passage). La page répond 200
sans défi anti-robot ni connexion.
Limite : l'employeur est presque toujours « Company not shown » -> entité vide -> dedup.key() ne peut pas rapprocher ces offres
de celles des sites d'entreprise (doublons possibles avec les autres sources).
"""
from __future__ import annotations

import logging
import re
import time

import requests
from bs4 import BeautifulSoup

URL = "https://www.iagora.com/work/en/internships/luxembourg"
TIMEOUT = (10, 30)
PAGE_SIZE = 50
MAX_PAGES = 6
PAUSE = 10  # s : Crawl-Delay du robots.txt
HIDDEN = "company not shown"
OFFER_RE = re.compile(r"/work/en/offer/([a-z]+)-[a-z0-9-]+/(\d+)/?$")  # 1er groupe = classe du site (internship, job, graduate...)
STAGE_CLASS = "internship"
TOTAL_RE = re.compile(r"of\s+(\d+)\s*$")

log = logging.getLogger("iagora")


def _text(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)) if el else ""


def parse_page(html: str) -> tuple[list[dict], int, int]:
    """(stages de la page, nombre de lignes lues, total d'offres annoncé). Lève si une ligne n'a pas la structure attendue."""
    soup = BeautifulSoup(html, "html.parser")
    rows = soup.select("#offer-list .listings-row")
    m = TOTAL_RE.search(_text(soup.select_one(".pager-info, .pager-text, .pager")) or "")
    total = int(m.group(1)) if m else len(rows)
    out = []
    for row in rows:
        a = row.select_one("a[href*='/work/en/offer/']")
        line = row.select_one(".line2 .ellipse") or row.select_one(".line2")
        if not (a and line):
            raise RuntimeError("iAgora: ligne sans lien /work/en/offer/ ou .line2 (structure changée ?)")
        m = OFFER_RE.search(a["href"].split("?")[0])
        if not (m and m.group(1) == STAGE_CLASS):
            continue  # job-, graduate-, apprenticeship-... : pas un stage
        company = _text(line.select_one("span.dark"))
        for junk in line.select("span.dark, span.tags, span.b4-tags"):
            junk.extract()
        location = _text(line).strip(" |")
        out.append({"id": m.group(2), "title": _text(a), "location": location or "Luxembourg", "url": a["href"].split("?")[0],
                    "entity": "" if company.lower() == HIDDEN else company})
    return out, len(rows), total


def fetch_iagora() -> list[dict]:
    out, seen, page, total = [], set(), 0, 0
    while page < MAX_PAGES:
        r = requests.get(URL, params={"offset": page * PAGE_SIZE} if page else None, timeout=TIMEOUT)
        r.raise_for_status()
        r.encoding = "utf-8"
        jobs, n_rows, total = parse_page(r.text)
        if page == 0 and not n_rows:
            raise RuntimeError("iAgora: aucune ligne #offer-list .listings-row en page 1 (structure changée ?)")
        for j in jobs:
            if j["id"] not in seen:
                seen.add(j["id"])
                out.append(j)
        page += 1
        if not n_rows or page * PAGE_SIZE >= total:
            break
        time.sleep(PAUSE)
    if total > MAX_PAGES * PAGE_SIZE:
        log.warning("iAgora : %d offres, seules les %d premières sont lues", total, MAX_PAGES * PAGE_SIZE)
    return out


if __name__ == "__main__":
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    for job in fetch_iagora():
        print(job)
