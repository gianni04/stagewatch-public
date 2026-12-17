"""Veille de stages - Banque de Luxembourg (ATS Talentsoft, HTML rendu cote serveur).

Source: liste filtree par type de contrat "Stage" (facet_Contract=2711),
pagination par parametre `page`. Pas de JavaScript requis.
"""
from __future__ import annotations

import re
import time
from urllib import robotparser
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE = "https://jobs.banquedeluxembourg.com"
LIST_PATH = "/offre-de-emploi/liste-toutes-offres.aspx"
FACET_URL = f"{BASE}{LIST_PATH}?changefacet=1&facet_Contract=2711"
USER_AGENT = "veille-stages-bot/1.0 (usage personnel, 1 requete par page, toutes les 15 min)"
HEADERS = {"User-Agent": USER_AGENT, "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.5"}
CONNECT_TIMEOUT = 5
READ_TIMEOUT = 20
MAX_PAGES = 10
PAUSE_S = 1.0
# (d) champ contrat du site (pas le titre) : reste local
EXCLUDED_CONTRACT_WORDS = ("alternance", "cdi", "cdd", "apprenti", "interim", "intérim")


def _get(url: str) -> requests.Response:
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            r = requests.get(url, headers=HEADERS, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
            r.raise_for_status()
            return r
        except requests.RequestException as exc:
            last_exc = exc
            time.sleep(2)
    raise RuntimeError(f"GET echoue: {url}: {last_exc}")


def _robots_allows(url: str) -> bool:
    robots_url = f"{BASE}/robots.txt"
    rp = robotparser.RobotFileParser()
    try:
        r = requests.get(robots_url, headers=HEADERS, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
    except requests.RequestException as exc:
        raise RuntimeError(f"Banque de Luxembourg: robots.txt injoignable: {exc}") from exc
    if r.status_code in (404, 410):
        rp.allow_all = True
    elif r.status_code == 200:
        rp.parse(r.text.splitlines())  # fichier vide => tout autorise
    else:
        raise RuntimeError(f"robots.txt inaccessible (HTTP {r.status_code})")
    return rp.can_fetch(USER_AGENT, url)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _is_stage(contract: str) -> bool:
    low = contract.lower()
    return re.search(r"stage|praktik|intern", low) is not None and not any(w in low for w in EXCLUDED_CONTRACT_WORDS)


def _parse_page(html: str) -> tuple[list[dict], bool, bool, int, int | None]:
    """Retourne (offres_stage, page_filtree_stage, lien_page_suivante, nb_items_page, total_annonce)."""
    soup = BeautifulSoup(html, "html.parser")
    title_tag = soup.find("title")
    page_title = _clean(title_tag.get_text()) if title_tag else ""
    facet_ok = "Type de contrat : Stage" in page_title
    m_total = re.search(r"\((\d+) offres?,", page_title)
    announced = int(m_total.group(1)) if m_total else None

    offers: list[dict] = []
    n_items = 0
    for li in soup.select("li.ts-offer-list-item"):
        link = li.select_one("a.ts-offer-list-item__title-link")
        if link is None or not link.get("href"):
            raise RuntimeError("Banque de Luxembourg: offre sans lien, markup change ?")
        n_items += 1
        url = urljoin(BASE, link["href"])
        title = _clean(link.get_text())
        texts = [_clean(x.get_text()) for x in li.select("ul.ts-offer-list-item__description > li")]

        ref_idx = next((i for i, t in enumerate(texts) if re.search(r"\d{4}-\d+", t)), None)
        if ref_idx is None or ref_idx + 1 >= len(texts):
            raise RuntimeError(f"Banque de Luxembourg: reference/contrat introuvables pour {url}")
        contract = texts[ref_idx + 1]
        if not _is_stage(contract):
            continue
        ref = re.search(r"\d{4}-\d+", texts[ref_idx]).group(0)
        location = texts[ref_idx + 2] if ref_idx + 2 < len(texts) else ""
        offers.append({"id": ref, "title": title, "location": location, "url": url})

    has_next = soup.select_one("a.ts-ol-pagination-list-item__link--next") is not None
    return offers, facet_ok, has_next, n_items, announced


def fetch_banquedeluxembourg() -> list[dict]:
    """Retourne les offres de type Stage: [{"id","title","location","url"}, ...]."""
    if not _robots_allows(FACET_URL):
        raise PermissionError("BLOQUE robots.txt")

    results: list[dict] = []
    seen: set[str] = set()
    raw_total = 0
    announced: int | None = None
    for page in range(1, MAX_PAGES + 1):
        url = FACET_URL if page == 1 else f"{FACET_URL}&page={page}&LCID=1036"
        if page > 1:
            time.sleep(PAUSE_S)
        html = _get(url).text
        offers, facet_ok, has_next, n_items, announced = _parse_page(html)
        if not facet_ok:
            raise RuntimeError(f"Banque de Luxembourg: filtre Stage absent de la page {page}")
        raw_total += n_items
        for o in offers:
            if o["id"] not in seen:
                seen.add(o["id"])
                results.append(o)
        if not has_next or not n_items:
            break
    else:
        raise RuntimeError(f"Banque de Luxembourg: plus de {MAX_PAGES} pages")
    if announced is None or raw_total != announced:
        raise RuntimeError(f"Banque de Luxembourg: {raw_total} offres parsees, {announced} annoncees")
    if raw_total and not results:  # la liste est deja filtree Stage cote serveur : tout ecarter = libelle change
        raise RuntimeError(f"Banque de Luxembourg: {raw_total} offres listees, 0 stage reconnu (markup change ?)")
    return results


if __name__ == "__main__":
    offers = fetch_banquedeluxembourg()
    print(f"Stages trouves: {len(offers)}")
    for o in offers[:3]:
        print(f"- {o['id']} | {o['title']} | {o['location']} | {o['url']}")
