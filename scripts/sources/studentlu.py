"""Veille stages student.lu (agrégateur luxembourgeois d'offres pour étudiants) : stages obligatoires et volontaires.

Page HTML rendue serveur (Contao) : https://student.lu/fr/emploi?job_type[]=9&job_type[]=10&job_perimeter=20&page=N
(9 = Stage obligatoire, 10 = Stage volontaire). Les « Job étudiant » (11) sont lus à part par fetch_studentlu_jobs (source
« student.lu (jobs étudiants) », offres marquées kind=job_etudiant ; une offre à la fois stage et job étudiant reste un stage). 12 cartes par page,
7 pages le 2026-12-08. Les pages ne sont pas triées par date : on lit toutes les pages (plafond MAX_PAGES), avec une pause.
Carte : div.layout_logo.offer ; id = data-jobid du bouton « enregistrer » ; titre/lien = .headline a ; entreprise =
.subheadline ; lieu = span.city ; types = span.type-id-N.
robots.txt (2026-12-08) : « User-agent: * / Allow: / / Disallow: /contao/ /_contao/ » ; pas de Crawl-delay ; la page répond
200 sans défi anti-robot. Le contrôle robots.txt à chaque requête est fait par http_util.
"""
from __future__ import annotations

import logging
import re
import time

import requests
from bs4 import BeautifulSoup

URL = "https://student.lu/fr/emploi"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
MAX_PAGES = 10
PAUSE = 1.5  # s entre deux pages
STAGE_TYPES = {"9", "10"}
JOB_TYPE = "11"
KIND_JOB = "job_etudiant"  # marqueur lu par internship_filter.job_excluded et banks_scanner.format_card
PAGES_RE = re.compile(r"Page\s+\d+\s+de\s+(\d+)", re.I)

log = logging.getLogger("studentlu")


def _text(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)) if el else ""


def parse_page(html: str, student_jobs: bool = False) -> tuple[list[dict], int, int]:
    """(offres de stage (ou, student_jobs, de job étudiant pur), nombre de cartes lues, nombre total de pages). Lève si une carte n'a pas la structure attendue."""
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select("div.layout_logo.offer")
    m = PAGES_RE.search(soup.get_text(" ", strip=True))
    pages = int(m.group(1)) if m else 1
    out = []
    for c in cards:
        a = c.select_one(".headline a[href]")
        btn = c.select_one("[data-jobid]")
        if not (a and btn):
            raise RuntimeError("student.lu: carte sans lien .headline a ou data-jobid (structure changée ?)")
        types = {cls[len("type-id-"):] for t in c.select(".meta .type") for cls in t.get("class", [])
                 if cls.startswith("type-id-")}
        if student_jobs:
            if JOB_TYPE not in types or types & STAGE_TYPES:
                continue
        elif not types & STAGE_TYPES:
            continue
        href = a["href"].strip()
        out.append({"id": btn["data-jobid"].strip(), "title": _text(a), "location": _text(c.select_one("span.city")),
                    "url": href if href.startswith("http") else "https://student.lu" + href,
                    "entity": _text(c.select_one(".job-info .subheadline")), **({"kind": KIND_JOB} if student_jobs else {})})
    return out, len(cards), pages


def _fetch(types: list[str], student_jobs: bool) -> list[dict]:
    out, seen, page, pages = [], set(), 1, 1
    while page <= min(pages, MAX_PAGES):
        r = requests.get(URL, params={"job_type[]": types, "job_perimeter": "20", "page": page},
                         headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        r.raise_for_status()
        r.encoding = "utf-8"
        jobs, n_cards, pages = parse_page(r.text, student_jobs)
        if page == 1 and not n_cards:
            raise RuntimeError("student.lu: aucune carte div.layout_logo.offer en page 1 (structure changée ?)")
        for j in jobs:
            if j["id"] not in seen:
                seen.add(j["id"])
                out.append(j)
        page += 1
        if page <= min(pages, MAX_PAGES):
            time.sleep(PAUSE)
    if pages > MAX_PAGES:
        log.warning("student.lu : %d pages, seules les %d premières sont lues", pages, MAX_PAGES)
    return out


def fetch_studentlu() -> list[dict]:
    return _fetch(["9", "10"], False)


def fetch_studentlu_jobs() -> list[dict]:
    return _fetch([JOB_TYPE], True)


if __name__ == "__main__":
    import sys
    sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    for job in (fetch_studentlu_jobs() if "--jobs" in sys.argv else fetch_studentlu()):
        print(job)
