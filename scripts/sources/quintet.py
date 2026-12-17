"""Quintet Private Bank : stages au Luxembourg publiés sur la page vacancies (HTML serveur).

robots.txt (www.quintet.com) n'interdit que /umbraco/, /search/, ?filter=, ?q=, etc. : /en-gb/your-career-at-quintet/vacancies
et ?page=N sont autorisés. La page graduates-and-interns renvoie elle-même vers cette liste pour les stages.
"""
import html
import re

import requests
from internship_filter import keep_internship  # noqa: E402

BASE = "https://www.quintet.com"
LIST = BASE + "/en-gb/your-career-at-quintet/vacancies"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
MAX_PAGES = 30
LINK = re.compile(r'<a href="(/en-gb/vacancies/job/[^"]+/(\d+))">([^<]+)</a>')
LU = re.compile(r"Luxembourg|Kirchberg|Munsbach|Leudelange|Belval|\bEsch\b|Strassen|Bertrange|Howald|Senningerberg|Findel|Windhof|Bettembourg|Gasperich|Contern|Mamer|Capellen|\bLUX?\b", re.I)
FR = re.compile(r"\bFrance\b|\bParis\b|La D[ée]fense|Puteaux|Courbevoie|Nanterre|Neuilly|Levallois|Boulogne-Billancourt|Issy-les-Moulineaux|Montrouge|Lyon|Marseille|Lille|Bordeaux|Toulouse|Nantes|Strasbourg|Rennes|Nice\b|Montpellier|Grenoble|Rueil|V[ée]lizy|, FRA?\b", re.I)  # France (filtre métier : banks_scanner)
LOC_FMT = re.compile(r"\([^()]+,\s*[A-Z]{3}\b")  # « (Ville, PAYS, code postal) »


def fetch_quintet() -> list:
    offers = {}
    for page in range(MAX_PAGES):
        r = requests.get(LIST if page == 0 else f"{LIST}?page={page}", headers=UA, timeout=20)
        r.raise_for_status()
        found = {oid: (href, html.unescape(text).strip()) for href, oid, text in LINK.findall(r.text)}
        if page == 0 and not found:
            raise RuntimeError("Quintet: aucune offre trouvée sur la page vacancies (structure changée ?)")
        new = {k: v for k, v in found.items() if k not in offers}
        if not new:
            break
        offers.update(new)
    else:  # plafond atteint alors que la derniere page lue apportait encore du nouveau
        raise RuntimeError(f"Quintet: {MAX_PAGES} pages atteintes sans fin de liste")
    if not any(LOC_FMT.search(t) for _, t in offers.values()):
        raise RuntimeError("Quintet: aucun lieu reconnu dans les offres (format changé ?)")
    out = []
    for oid, (href, text) in offers.items():
        title, _, loc = text.rpartition(" (")
        title, loc = (title or text).strip(), loc.rstrip(")")
        if (LU.search(loc) or FR.search(loc)) and keep_internship(title):
            out.append({"id": oid, "title": title, "location": loc.split(",")[0].strip() + (", France" if FR.search(loc) else ""), "url": BASE + html.unescape(href)})
    return out


if __name__ == "__main__":
    for j in fetch_quintet():
        print(j)
