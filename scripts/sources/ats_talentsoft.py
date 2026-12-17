"""Talentsoft (Cegid) « offre-de-emploi/liste-offres.aspx » : lecteur générique (pages serveur, sans JavaScript).

Généralise sources/indosuez.py (qui garde son lecteur dédié). Facettes serveur lues dans la page d'accueil de la liste :
facet_JobCountry (pays) et facet_Contract (contrat « Stage ») ; 1 requête de découverte + 1 requête filtrée (Luxembourg + France, stages).
Si aucun pays Luxembourg/France n'existe dans les facettes, il n'y a aucune offre LU/FR : liste vide (réelle, pas une erreur).
robots.txt : jobs.ca-cib.com sert un fichier vide (aucune restriction). Titre de page = facettes appliquées (revérifié).
Lève sur page non reconnue, facettes absentes, compteur différent du nombre de cartes, ou résultats sur plusieurs pages."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, lu_or_fr, pause  # noqa: E402

LIST = "/offre-de-emploi/liste-offres.aspx"
FACET_RE = re.compile(r'href="[^"]*[?&]facet_(?P<kind>JobCountry|Contract)=(?P<id>\d+)"[^>]*title="[^"]*:\s*(?P<name>[^"]*?)\s*\(\d+\)"')
COUNT_RE = re.compile(r'id="[^"]*_Pagination_TotalOffers"[^>]*>\s*(\d+)\s*offre')
CARD_RE = re.compile(r'<div class="ts-offer-card Layer".*?(?=<div class="ts-offer-card Layer"|<div id="[^"]*resultatBottom"|$)', re.S)
TITLE_RE = re.compile(r'<a\s[^>]*class="ts-offer-card__title-link[^"]*"[^>]*href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>', re.S)
ITEMS_RE = re.compile(r'<li(?: class="noBorder")?>([^<]*)</li>')
COUNTRY_RE = re.compile(r"luxembourg|france", re.I)
CONTRACT_RE = re.compile(r"stage|intern|trainee|praktik", re.I)


def parse_facets(text: str) -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {"JobCountry": [], "Contract": []}
    for m in FACET_RE.finditer(text):
        out[m.group("kind")].append((m.group("id"), clean(m.group("name"))))
    return out


def parse_cards(text: str, host: str, entity: str) -> tuple[list[dict], int | None]:
    """(offres de la page, total annoncé). Lève si une carte est illisible."""
    jobs = []
    for card in CARD_RE.findall(text):
        t = TITLE_RE.search(card)
        jid = re.search(r"_(\d+)\.aspx", t.group("href")) if t else None
        items = [clean(x) for x in ITEMS_RE.findall(card)]
        if not t or not jid or len(items) < 2:
            raise RuntimeError(f"Talentsoft {entity}: carte d'offre illisible (structure changée ?)")
        place = ", ".join(items[1:])  # [contrat, pays, ville]
        jobs.append({"id": jid.group(1), "title": clean(t.group("title")), "location": place,
                     "url": f"https://{host}{t.group('href')}", "entity": entity, "contract": items[0]})
    total = COUNT_RE.search(text)
    return jobs, int(total.group(1)) if total else None


def list_talentsoft(host: str, entity: str) -> list[dict]:
    """Offres de stage (facette contrat) des pays Luxembourg/France présents dans les facettes, lieux revérifiés."""
    what = f"Talentsoft {entity}"
    url = f"https://{host}{LIST}"
    home = get(url, what, encoding=None).text
    if "ts-ol-container" not in home or COUNT_RE.search(home) is None:
        raise RuntimeError(f"{what}: page liste non reconnue (structure changée ?)")
    facets = parse_facets(home)
    if not facets["JobCountry"]:
        raise RuntimeError(f"{what}: facette pays absente (structure changée ?)")
    countries = [i for i, n in facets["JobCountry"] if COUNTRY_RE.fullmatch(n)]
    contracts = [i for i, n in facets["Contract"] if CONTRACT_RE.search(n)]
    if not countries or not contracts:
        return []  # aucun pays LU/FR ou aucun contrat de stage dans la liste : vide réel
    pause()
    params = {"changefacet": "1", "facet_Contract": ",".join(contracts), "facet_JobCountry": ",".join(countries)}
    page = get(url, what, params=params, encoding=None)
    text = page.text
    jobs, total = parse_cards(text, host, entity)
    if total is None or total != len(jobs):
        raise RuntimeError(f"{what}: {len(jobs)} cartes lues sur {total} annoncées (résultats sur plusieurs pages ou structure changée)")
    if jobs and "ts-ol-pagination-list-item--next" in text:
        raise RuntimeError(f"{what}: pagination serveur à session non gérée")
    return [j for j in jobs if lu_or_fr(j["location"]) and CONTRACT_RE.search(j["contract"])]


def fetch_talentsoft(host: str, entity: str) -> list[dict]:
    """La facette contrat « Stage » fait foi (les titres des stages n'en portent pas toujours le mot) : pas de filtre de titre."""
    return list_talentsoft(host, entity)


def fetch_cacib() -> list[dict]:
    return fetch_talentsoft("jobs.ca-cib.com", "Credit Agricole CIB Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    j = list_talentsoft("jobs.ca-cib.com", "CA-CIB")
    print(len(j), [(x["title"], x["location"]) for x in j[:5]])
    print(len(fetch_cacib()))
