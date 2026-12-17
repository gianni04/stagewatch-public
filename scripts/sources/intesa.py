"""Veille stages Intesa Sanpaolo Wealth Management (Luxembourg) via la liste de recherche jobs.intesasanpaolo.com.

robots.txt (jobs.intesasanpaolo.com) n'interdit que /applybutton/, /talentcommunity/, /services/, /preapply/, /error,
/unsubscribe/, /reset/, /emailsubscribe/ : /search/ (filtre locationsearch=Luxembourg, pagination startrow) et /job/
sont autorises. Aucune connexion, aucun contournement.
"""
import html
import re
import sys
import time

import requests
from internship_filter import keep_internship  # noqa: E402

BASE = "https://jobs.intesasanpaolo.com"
LIST = BASE + "/search/?q=&locationsearch={where}&startrow={start}"
FR = re.compile(r"\bFrance\b|\bParis\b|, FR$|La D[ée]fense|Lyon|Marseille|Lille", re.I)
UA = {"User-Agent": "StageWatch/1.0 (personal internship watch; robots-aware)", "Accept-Language": "en"}
ROW = re.compile(r'<tr class="data-row">(.*?)</tr>', re.S)
LINK = re.compile(r'<a href="(/job/[^"]+/(\d+)/)" class="jobTitle-link">([^<]+)</a>')
LOC = re.compile(r'<span class="jobLocation">\s*([^<]*?)\s*</span>', re.S)
TOTAL = re.compile(r"di <b>(\d+)</b>")
LU = re.compile(r"Luxembourg|Kirchberg|Munsbach|Leudelange|Belval|\bEsch\b|Strassen|Bertrange|Howald|Senningerberg|Findel|Windhof|Bettembourg|Gasperich|Contern|Mamer|Capellen|\bLUX?\b", re.I)
PAGE = 25
MAX_PAGES = 10
PAUSE = 1.0


def _page(session: requests.Session, start: int, where: str = "Luxembourg") -> tuple[list, int]:
    r = session.get(LIST.format(start=start, where=where), timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"Intesa HTTP {r.status_code} (startrow={start})")
    m = TOTAL.search(r.text)
    if m is None:
        raise RuntimeError("Intesa: libelle de pagination introuvable (structure changee ?)")
    rows = []
    for block in ROW.findall(r.text):
        link = LINK.search(block)
        if link is None:
            raise RuntimeError("Intesa: ligne sans lien d'offre (structure changee ?)")
        loc = LOC.search(block)
        rows.append((link.group(2), html.unescape(link.group(3)).strip(), html.unescape(loc.group(1)) if loc else "", link.group(1)))
    return rows, int(m.group(1))


def _collect(session: requests.Session, where: str) -> tuple[dict, int]:
    seen, total = {}, None
    for page in range(MAX_PAGES):
        rows, total_now = _page(session, page * PAGE, where)
        total = total_now if total is None else total
        if total == 0 or (page == 0 and not rows):
            if where != "Luxembourg":
                return {}, 0  # France : 0 offre = cas normal (1 offre FR au 2026-11-09)
            raise RuntimeError("Intesa: 0 offre dans la liste Luxembourg (anomalie)")
        for oid, title, loc, href in rows:
            seen.setdefault(oid, (title, loc, href))
        if len(seen) >= total or not rows:
            break
        time.sleep(PAUSE)
    else:
        raise RuntimeError("Intesa: MAX_PAGES atteint sans fin de liste")
    if len(seen) < total:
        raise RuntimeError(f"Intesa: {len(seen)} offres recues pour total={total}")
    return seen, total


def fetch_intesa() -> list:
    session = requests.Session()
    session.headers.update(UA)
    seen, total = _collect(session, "Luxembourg")
    if total and not any(LU.search(loc) for _, loc, _ in seen.values()):
        raise RuntimeError(f"Intesa: {total} offres mais aucune reconnue comme LU (libellé du lieu changé ?)")
    lu_ids = set(seen)
    time.sleep(PAUSE)
    seen.update({k: v for k, v in _collect(session, "France")[0].items() if k not in seen})  # +1 requête (LU + FR)
    out = []
    for oid, (title, loc, href) in seen.items():
        if loc and oid not in lu_ids and not (LU.search(loc) or FR.search(loc)):
            continue  # liste Luxembourg déjà filtrée côté serveur : un lieu vide/inconnu n'est pas rejeté
        if keep_internship(title):  # Trainee seul : rejete faute de 2e signal
            out.append({"id": oid, "title": title, "location": loc or "Luxembourg", "url": BASE + html.unescape(href)})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for j in fetch_intesa():
        print(j)
