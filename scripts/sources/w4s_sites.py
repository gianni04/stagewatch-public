"""Vague 4 « STATEC » : sites d'employeurs sans ATS dont la liste d'offres est dans le HTML (lecteurs à gabarit unique).

Losch Group (career.losch-group.lu/en/open-vacancies, 2026-12-16 ; robots.txt contrôlé par http_util) : blocs <div class="job-item"> (lieu, titre, société du
groupe, lien /detail/<slug>/vn<numéro>), liste complète sur une page. Päiperléck (paiperleck.lu/carrieres/offres-demploi, 2026-12-16) : cartes <a data-job-card data-job-type-slugs=...> (type de contrat « stage-alternant-12-mois »
conservé comme stage), liste complète sur une page. Philharmonie Luxembourg (philharmonie.lu/en/careers, 2026-12-16) : liste <ul class="c-career-list"> de liens /en/careers/<slug>-<5 chiffres>,
rendue côté serveur. robots.txt contrôlé par http_util.install(). Lève si la liste est absente (jamais [] sur page changée) ;
un message explicite « aucune offre » n'existe pas sur ce site : liste vide = structure inconnue."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, stages  # noqa: E402
from internship_filter import job_excluded  # noqa: E402
from sources.ats_skeeled import KIND_JOB  # noqa: E402

PHILHARMONIE = "https://philharmonie.lu"
LIST_RE = re.compile(r'<ul[^>]*class="c-career-list"[^>]*>(.*?)</ul>', re.S)
ITEM_RE = re.compile(r'<a[^>]*href="(/en/careers/[^"]+-(\d{5}))"[^>]*>(.*?)</a>', re.S)


def parse_philharmonie(text: str, entity: str) -> list[dict]:
    m = LIST_RE.search(text)
    if not m:
        raise RuntimeError(f"{entity}: liste c-career-list absente (structure changée ?)")
    out = [{"id": jid, "title": clean(t), "location": "Luxembourg", "url": PHILHARMONIE + href, "entity": entity}
           for href, jid, t in ITEM_RE.findall(m.group(1)) if clean(t)]
    if not out:
        raise RuntimeError(f"{entity}: aucune offre lisible dans la liste (structure changée ?)")
    return out


STUDENT_RE = re.compile(r"student employee|working student|étudiant|studentenjob|job étudiant", re.I)
LOSCH = "https://career.losch-group.lu"
LOSCH_ITEM = re.compile(r'<div class="job-item[^"]*"[^>]*>(.*?)</div>\s*(?=<div class="job-item|</section|<footer|$)', re.S)
LOSCH_FIELD = {"loc": re.compile(r'class="job-location">(.*?)</div>', re.S), "title": re.compile(r'class="job-title">(.*?)</h3>', re.S),
               "firm": re.compile(r'class="job-garage">(.*?)</div>', re.S), "href": re.compile(r'href="(/en/open-vacancies/detail/[^"]+/(vn\d+))"')}


def parse_losch(text: str, entity: str) -> list[dict]:
    """Offres Losch (toutes natures) ; lève si aucune carte d'offre ou carte sans titre/lien (structure changée)."""
    blocks = re.split(r'<div class="job-item', text)[1:]
    if not blocks:
        raise RuntimeError(f"{entity}: aucune carte job-item (structure changée ?)")
    out = []
    for b in blocks:
        t, h = LOSCH_FIELD["title"].search(b), LOSCH_FIELD["href"].search(b)
        if not t or not h or not clean(t.group(1)):
            raise RuntimeError(f"{entity}: carte sans titre ou lien (structure changée ?)")
        loc, firm = LOSCH_FIELD["loc"].search(b), LOSCH_FIELD["firm"].search(b)
        out.append({"id": h.group(2), "title": clean(t.group(1)), "location": f"{clean(loc.group(1)) if loc else ''}, Luxembourg".lstrip(", "),
                    "url": LOSCH + h.group(1), "entity": entity, "company": clean(firm.group(1)) if firm else ""})
    return out


def fetch_losch() -> list[dict]:
    entity = "Losch Luxembourg"
    jobs = parse_losch(get(LOSCH + "/en/open-vacancies", entity).text, entity)
    kept = {j["id"] for j in stages(jobs)}
    out = []
    for j in jobs:
        if j["id"] in kept:
            out.append(j)
        elif STUDENT_RE.search(j["title"]) and not job_excluded({**j, "kind": KIND_JOB}):
            out.append({**j, "kind": KIND_JOB})  # job étudiant (même marqueur que ats_skeeled)
    return out


PAIPERLECK = "https://www.paiperleck.lu"
PL_CARD = re.compile(r'<a\s+href="(https://www\.paiperleck\.lu/job/[^"]+)"[^>]*data-job-card([^>]*)>(.*?)</a>', re.S)


def parse_paiperleck(text: str, entity: str) -> list[dict]:
    """Offres Päiperléck (toutes natures, marquées kind=stage_contrat si le type de contrat est un stage) ; lève si aucune carte lisible."""
    out = []
    for href, attrs, body in PL_CARD.findall(text):
        ref, kinds = re.search(r'data-job-reference="([^"]+)"', attrs), re.search(r'data-job-type-slugs="([^"]*)"', attrs)
        title, place = re.search(r"<h3[^>]*>(.*?)</h3>", body, re.S), re.search(r"Lieu :</span>(.*?)</p>", body, re.S)
        if not ref or not title or not clean(title.group(1)):
            raise RuntimeError(f"{entity}: carte sans référence ou titre (structure changée ?)")
        out.append({"id": ref.group(1), "title": clean(title.group(1)), "location": f"{clean(place.group(1)) if place else ''}, Luxembourg".lstrip(", "),
                    "url": href, "entity": entity, "contract": kinds.group(1) if kinds else ""})
    if not out:
        raise RuntimeError(f"{entity}: aucune carte data-job-card (structure changée ?)")
    return out


def fetch_paiperleck() -> list[dict]:
    entity = "Päiperléck"
    jobs = parse_paiperleck(get(PAIPERLECK + "/carrieres/offres-demploi/", entity).text, entity)
    return [j for j in jobs if "stage" in j["contract"]]  # type de contrat explicite (un titre « stage d'adaptation » est un CDI de soignant)


def fetch_philharmonie() -> list[dict]:
    entity = "Philharmonie Luxembourg"
    return stages(parse_philharmonie(get(PHILHARMONIE + "/en/careers", entity).text, entity))


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    print(fetch_philharmonie())
