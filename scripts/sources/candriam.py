"""Candriam : stages Luxembourg (jobs.candriam.com, ATS Talentsoft, HTML serveur).

Liste complete /job/list-of-all-jobs.aspx (+ ?page=N&LCID=2057), robots.txt vide (tout autorise), ~17 offres sur 2 pages.
Chaque <li class="ts-offer-list-item"> porte [contrat, famille, pays] ; filtre cote client : contrat Internship
(ou titre stage) ET pays Luxembourg ou France (banks_scanner applique ensuite LU + France finance). Leve si la structure change (total du <title> ou liste d'offres introuvable).
"""
import html
import re

import requests

import scope
from internship_filter import keep_internship  # noqa: E402

BASE = "https://jobs.candriam.com"
LIST = BASE + "/job/list-of-all-jobs.aspx"
TIMEOUT = (10, 30)
ITEM = re.compile(
    r'ts-offer-list-item__title-link[^>]*?href="([^"]+_(\d+)\.aspx)"[^>]*>(.*?)</a>.*?'
    r'<ul class="ts-offer-list-item__description[^>]*>(.*?)</ul>', re.S)
TOTAL = re.compile(r"\((\d+) vacanc(?:y|ies)/\d+\)")


def _parse(page: str) -> list:
    out = []
    for href, oid, title, desc in ITEM.findall(page):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<li[^>]*>(.*?)</li>", desc, re.S)]
        out.append((oid, href, " ".join(html.unescape(title).split()), cells))
    return out


def fetch_candriam() -> list:
    offers, total, page = {}, None, 1
    while page <= 10:
        url = LIST if page == 1 else f"{LIST}?page={page}&LCID=2057"
        r = requests.get(url, timeout=TIMEOUT)
        r.raise_for_status()
        if page == 1:
            m = TOTAL.search(r.text)
            if not m:
                raise RuntimeError("Candriam: total des offres introuvable dans le <title> (structure changee ?)")
            total = int(m.group(1))
        items = _parse(r.text)
        new = {i[0]: i for i in items if i[0] not in offers}
        if not new:
            break
        offers.update(new)
        if len(offers) >= total:
            break
        page += 1
    if total and not offers:
        raise RuntimeError("Candriam: aucune offre parsee alors que le total est %d" % total)
    if len(offers) != total:
        raise RuntimeError(f"Candriam: {len(offers)} offres parsees pour un total annonce de {total}")
    if not all(len(i[3]) >= 3 for i in offers.values()):
        raise RuntimeError("Candriam: description (contrat/famille/pays) absente des offres (structure changee ?)")
    out = []
    for oid, href, title, cells in offers.values():
        contract, country = cells[0], cells[-1]
        is_stage = "intern" in contract.lower() or keep_internship(title)
        if is_stage and (scope.is_luxembourg(country) or scope.is_france(country)):
            out.append({"id": oid, "title": title, "location": country, "url": BASE + href})
    return out


if __name__ == "__main__":
    import http_util
    http_util.install()
    for j in fetch_candriam():
        print(j)
