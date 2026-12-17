"""Stages IQ-EQ au Luxembourg : liste /careers/vacancies/ (WordPress, HTML serveur, pagination /page/N/).

robots.txt (https://iqeq.com/robots.txt) : "User-agent: *" avec "Disallow:" vide, donc tout est autorise.
Seules des pages GET publiques sont lues (aucun login, aucun POST, aucun parametre de session).
Une pause de 1 s entre requetes, 15 pages au maximum.
"""
import html
import re
import time

import requests
from internship_filter import keep_internship  # noqa: E402

BASE = "https://iqeq.com"
LIST = BASE + "/careers/vacancies/"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
MAX_PAGES = 15
DELAY_S = 1.0
CARD_SPLIT = re.compile(r'<div class="vacancy-card[ "]')
TITLE = re.compile(r'<p class="vacancy-card__title">\s*(.*?)\s*</p>', re.S)
LOCATION = re.compile(r'<div class="vacancy-card__location">.*?</svg>\s*([^<]*?)\s*</div>', re.S)
CONTRACT = re.compile(r"<strong>Contract type</strong>\s*([^<]*?)\s*</div>", re.S)
URL = re.compile(r'href="(https://iqeq\.com/careers/vacancies/[^"]+/)" class="vacancy-card__link"')
LU = re.compile(r"Luxembourg|Kirchberg|Munsbach|Leudelange|Belval|\bEsch\b|Strassen|Bertrange|Howald|Senningerberg|Findel|Windhof|Bettembourg|Gasperich|Contern|Mamer|Capellen|\bLUX?\b", re.I)

FR = re.compile(r"\bFrance\b|\bParis\b|La D[ée]fense|Puteaux|Courbevoie|Nanterre|Neuilly|Levallois|Boulogne-Billancourt|Issy-les-Moulineaux|Montrouge|Lyon|Marseille|Lille|Bordeaux|Toulouse|Nantes|Strasbourg|Rennes|Nice\b|Montpellier|Grenoble|Rueil|V[ée]lizy|, FRA?\b", re.I)  # France (filtre métier : banks_scanner)


def _cards(page_html: str) -> list:
    out = []
    for chunk in CARD_SPLIT.split(page_html)[1:]:
        t, loc, url = TITLE.search(chunk), LOCATION.search(chunk), URL.search(chunk)
        if not (t and loc and url):
            raise RuntimeError("IQ-EQ: carte vacancy incomplete (structure changee ?)")
        contract = CONTRACT.search(chunk)
        out.append({
            "title": html.unescape(t.group(1)).strip(),
            "location": html.unescape(loc.group(1)).strip(),
            "contract": html.unescape(contract.group(1)).strip() if contract else "",
            "url": url.group(1),
        })
    return out


def fetch_iqeq() -> list:
    cards, page = [], 1
    while page <= MAX_PAGES:
        url = LIST if page == 1 else f"{LIST}page/{page}/"
        r = requests.get(url, headers=UA, timeout=20)
        if r.status_code == 404 and page > 1:
            break  # fin de pagination
        if r.status_code != 200:
            raise RuntimeError(f"IQ-EQ HTTP {r.status_code} sur {url}")
        found = _cards(r.text)
        if not found:
            if page == 1:
                raise RuntimeError("IQ-EQ: aucune offre sur la page vacancies (structure changee ?)")
            break
        cards.extend(found)
        page += 1
        time.sleep(DELAY_S)
    else:
        raise RuntimeError(f"IQ-EQ: MAX_PAGES={MAX_PAGES} atteint sans fin de liste")
    if cards and not any(c["location"] for c in cards):
        raise RuntimeError("IQ-EQ: aucun lieu dans les cartes (structure changée ?)")
    stages = []
    for c in cards:
        title = c["title"]
        if (LU.search(c["location"]) or FR.search(c["location"])) and keep_internship(title):
            slug = c["url"].rstrip("/").rsplit("/", 1)[-1]
            stages.append({"id": slug, "title": title, "location": c["location"] or "Luxembourg", "url": c["url"]})
    return stages


if __name__ == "__main__":
    for j in fetch_iqeq():
        print(j)
