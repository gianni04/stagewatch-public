"""Prestige 2026-12 : sites propres sans ATS générique. Euronext : tableau serveur des offres (euronext.com/en/about/careers/job-offers).

robots.txt d'euronext.com (2026-12-17) : ne vise ni /en/about/careers/ ni le paramètre ?page. Une ligne = pays, titre (lien /job-offers/r<id>-<pays>-<slug> ; l'id est le dernier segment),
type de contrat (« Intern (Fixed Term) (Trainee) » pour les stages), ville, famille. 50 lignes par page ; fin = page sans ligne.
Le titre du lien est parfois tronqué par « … » (le slug de l'URL porte le titre complet). Pays France (Paris) et Luxembourg gardés.
Comgest : page des stages (accordéon #JobListings, un PDF de description par offre ; robots.txt n'interdit que /-/media/feature/data/fund-documentation/)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, lu_or_fr, pause  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

EURONEXT = "https://www.euronext.com/en/about/careers/job-offers"
EURONEXT_ROW = re.compile(
    r'<tr>\s*<td[^>]*field-country">(?P<country>.*?)</td>\s*<td[^>]*field-job-title"><a href="(?P<url>[^"]+/(?P<id>[^"/]+))">(?P<title>.*?)</a>\s*</td>'
    r'\s*<td[^>]*job-sub-type">(?P<kind>.*?)</td>\s*<td[^>]*view-name-table-column"[^>]*>(?P<city>.*?)</td>', re.S)
MAX_PAGES = 8


def parse_euronext(text: str) -> tuple[list[dict], int]:
    """(stages FR/LU de la page, nombre de lignes de la page). Lève si des lignes de tableau existent sans être lisibles."""
    marker = len(re.findall(r'field-job-title"><a ', text))
    rows = list(EURONEXT_ROW.finditer(text))
    if marker != len(rows):
        raise RuntimeError(f"Euronext: {marker} lignes d'offres mais {len(rows)} lues (structure changée ?)")
    out = []
    for m in rows:
        country, city, title, kind = (clean(m.group(k)) for k in ("country", "city", "title", "kind"))
        if lu_or_fr(f"{city}, {country}") and ("intern" in kind.lower() or keep_internship(title)):
            out.append({"id": m.group("id"), "title": title, "location": f"{city}, {country}", "url": m.group("url"), "entity": "Euronext"})
    return out, len(rows)


def fetch_euronext() -> list[dict]:
    out: dict[str, dict] = {}
    for page in range(MAX_PAGES):
        text = get(EURONEXT, "Euronext", params={"page": page} if page else None).text
        jobs, n = parse_euronext(text)
        if n == 0:
            if page == 0:
                raise RuntimeError("Euronext: aucune ligne d'offre sur la première page (structure changée ?)")
            return list(out.values())
        for j in jobs:
            out.setdefault(j["id"], j)
        pause()
    raise RuntimeError(f"Euronext: pagination non terminée après {MAX_PAGES} pages")


COMGEST = "https://www.comgest.com/en/about-us/our-people/careers/internship-offers"
COMGEST_PDF = re.compile(r'href="(?P<url>https://www\.comgest\.com/-/media/files/[^"]+\.pdf)"')


def parse_comgest(text: str) -> list[dict]:
    """Offres de stage Comgest (accordéon #JobListings : « TITRE (Lieu) » + PDF de description). Lève si le bloc est absent ;
    liste vide seulement si l'accordéon existe sans entrée."""
    if 'id="JobListings"' not in text:
        raise RuntimeError("Comgest: accordéon JobListings absent (structure changée ?)")
    heads = re.findall(r'accordion__header__button__text">\s*(.*?)\s*</span>', text, re.S)
    pdfs = COMGEST_PDF.findall(text)
    if len(heads) != len(pdfs):
        raise RuntimeError(f"Comgest: {len(heads)} offres mais {len(pdfs)} PDF (structure changée ?)")
    out = []
    for head, pdf in zip(heads, pdfs):
        head = clean(head)
        m = re.match(r"(?P<title>.*?)\s*\((?P<loc>[^()]*)\)\s*$", head)
        title, loc = (m.group("title"), m.group("loc")) if m else (head, "Paris")
        out.append({"id": pdf.rsplit("/", 1)[-1][:-4], "title": title, "location": loc, "url": pdf, "entity": "Comgest"})
    return [j for j in out if lu_or_fr(j["location"]) and keep_internship(j["title"])]


def fetch_comgest() -> list[dict]:
    return parse_comgest(get(COMGEST, "Comgest").text)


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    print([(j["title"], j["location"]) for j in fetch_euronext()])
    print([(j["title"], j["location"]) for j in fetch_comgest()])
