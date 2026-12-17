"""Veille stages Ferrero au Luxembourg via la page carrière Drupal ferrerocareers.com (HTML serveur).

robots.txt : la racine https://www.ferrerocareers.com/robots.txt redirige vers /int (HTML, aucune règle).
Le fichier /lu/robots.txt (site LU) n'interdit que /*apply*, /*search_api_fulltext*, /jobs?page* (racine),
/node/1 ; /lu/en/jobs?country=Luxembourg&page=N est autorisé. L'ATS SuccessFactors (career5.successfactors.eu)
interdit / et /*company : jamais interrogé.
"""
import re
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup
from internship_filter import keep_internship, not_internship  # noqa: E402

BASE = "https://www.ferrerocareers.com"
LIST = BASE + "/lu/en/jobs"
# Filtre serveur pays seul : un filtre type_of_contract=Internship écarterait un stage rangé en Fixed Term/Temporary ;
# le filtre local (titre + contrat) décide. 62 offres au 15/12/2026 = 6 pages pleines/partielles + 1 page vide.
FILTERS = {"country": "Luxembourg"}
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
LU = re.compile(r"Luxembourg|Kirchberg|Munsbach|Leudelange|Belval|\bEsch\b|Strassen|Bertrange|Howald|Senningerberg|Findel|Windhof|Bettembourg|Gasperich|Contern|Mamer|Capellen|\bLUX?\b", re.I)
MAX_PAGES = 12
PAUSE = 1.0


def _get(url: str, params: dict | None = None) -> str:
    r = requests.get(url, params=params, headers=UA, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"Ferrero HTTP {r.status_code} sur {r.url}")
    return r.text


def _is_empty_page(soup: BeautifulSoup) -> bool:
    """Le site affiche « Sorry, there are no results... » dans div.view-empty (liste vide ou page au-delà de la fin)."""
    return soup.select_one(".view-jobs .view-empty") is not None


def _cards(soup: BeautifulSoup) -> list[dict]:
    out = []
    for art in soup.select("article.node--type-job"):
        link = art.select_one("a[rel=bookmark]")
        title = art.select_one("h3 .field--name-title")
        loc = art.select_one(".location")
        ctype = art.select_one(".field--name-field-type-of-contract")
        jid = art.select_one(".field--name-field-id")
        if not (link and title and loc and jid):
            raise RuntimeError("Ferrero: carte d'offre incomplète (structure changée ?)")
        out.append({
            "id": jid.get_text(strip=True),
            "title": title.get_text(strip=True),
            "location": loc.get_text(strip=True),
            "contract": ctype.get_text(strip=True) if ctype else "",
            "url": urljoin(BASE, link["href"]),
        })
    return out


def _is_stage(card: dict) -> bool:
    title, contract = card["title"], card["contract"]
    # contrat « Internship » du site = signal suffisant (titre fautif : « INTERSHIP ») ; l'exclusion par titre reste prioritaire
    return (card["contract"].strip().lower() == "internship" or keep_internship(title)) \
        and not not_internship(title) and not not_internship(contract)


def fetch_ferrero() -> list:
    offers, page, ended = {}, 0, False
    while page < MAX_PAGES:
        if page:
            time.sleep(PAUSE)
        soup = BeautifulSoup(_get(LIST, {**FILTERS, "page": page}), "html.parser")
        cards = _cards(soup)
        if not cards:
            if _is_empty_page(soup):  # fin de liste explicite (ou 0 résultat légitime en page 0)
                ended = True
                break
            raise RuntimeError("Ferrero: page sans offre ni message « no results » (structure changée ?)")
        new = [c for c in cards if c["id"] not in offers]
        if not new:
            ended = True
            break
        for c in new:
            offers[c["id"]] = c
        page += 1
    if not ended:
        raise RuntimeError(f"Ferrero: MAX_PAGES={MAX_PAGES} atteint sans fin de liste")
    lu = [c for c in offers.values() if LU.search(c["location"])]
    if offers and not lu:
        raise RuntimeError("Ferrero: aucune offre au lieu reconnu comme LU (liste filtrée Luxembourg, format changé ?)")
    stages = [
        {"id": c["id"], "title": c["title"], "location": "Luxembourg", "url": c["url"]}
        for c in lu if _is_stage(c)
    ]
    return stages


if __name__ == "__main__":
    for j in fetch_ferrero():
        print(j)
