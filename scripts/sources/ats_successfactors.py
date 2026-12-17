"""SAP SuccessFactors Career Site (version classique) : page de recherche serveur <hôte>[/<site>]/search/?q=&locationsearch=Luxembourg&startrow=N.

robots.txt (Nomura, Swiss Re, SIX : identiques) : Disallow seulement /applybutton/, /talentcommunity/, /services/, /preapply/, /reset/...
(la recherche /search/ n'est pas visée). 25 offres par page ; le lieu de chaque ligne est revérifié."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, lu_or_fr, pause, stages  # noqa: E402
from scope import is_luxembourg  # noqa: E402

PAGE = 25
MAX_PAGES = 8
ROW_RE = re.compile(r'<tr class="data-row[^"]*">(.*?)</tr>', re.S)
LINK_RE = re.compile(r'<a href="(?P<href>[^"]+)"[^>]*class="jobTitle-link"[^>]*>(?P<title>[^<]*)</a>')
LOC_RE = re.compile(r'<span class="jobLocation">(.*?)</span>', re.S)
TOTAL_RE = re.compile(r'(?:Results|Ergebnisse) <b>[^<]*</b> (?:of|von) <b>(\d+)</b>')  # EN ; DE (LBBW)
TILE_TOTAL_RE = re.compile(r'(?:Es werden|Showing) \d+ (?:bis|to) \d+ (?:von|of) (\d+) ')  # gabarit « tuiles » (NORD/LB)
EMPTY = ("Your search returned no results", "There are currently no open positions",  # Nomura/Swiss Re/SIX ; Mizuho
         "keine passenden Stellen",  # LBBW, NORD/LB (allemand)
         "não existem posições abertas")  # Novo Banco (portugais)
TILE_LINK_RE = re.compile(r'<a class="jobTitle-link[^"]*"[^>]*href="(?P<href>[^"]+)"[^>]*>(?P<title>[^<]*)</a>')
TILE_LOC_RE = re.compile(r'id="job-(?P<id>\d+)-desktop-section-location-value">(?P<loc>[^<]*)<')


def parse_successfactors(text: str, host: str, entity: str, keep=is_luxembourg) -> tuple[list[dict], int | None, int]:
    """(offres LU de la page, total annoncé ou None, nb de lignes de la page). Lève si ni lignes ni message « aucun résultat »."""
    rows = ROW_RE.findall(text)
    if not rows and "job-row" in text:
        return _parse_tiles(text, host, entity, keep)
    if not rows and not any(m in text for m in EMPTY):
        raise RuntimeError(f"SuccessFactors {entity}: ni lignes d'offres ni message « aucun résultat » (structure changée ?)")
    out = []
    for r in rows:
        link, loc = LINK_RE.search(r), LOC_RE.search(r)
        if not link or not loc:
            raise RuntimeError(f"SuccessFactors {entity}: ligne sans titre/lieu (structure changée ?)")
        href = clean(link.group("href"))
        jid = re.search(r"/(\d+)/?$", href)
        if not jid:
            raise RuntimeError(f"SuccessFactors {entity}: identifiant introuvable dans {href!r}")
        place = clean(loc.group(1))
        if keep(place):
            out.append({"id": jid.group(1), "title": clean(link.group("title")), "location": place, "url": f"https://{host}{href}", "entity": entity})
    total = TOTAL_RE.search(text)
    return out, int(total.group(1)) if total else None, len(rows)


def _parse_tiles(text: str, host: str, entity: str, keep=is_luxembourg) -> tuple[list[dict], int | None, int]:
    """Gabarit « tuiles » (NORD/LB) : chaque offre apparaît 3 fois (bureau, tablette, mobile) ; lieu par identifiant."""
    locs = {m.group("id"): clean(m.group("loc")) for m in TILE_LOC_RE.finditer(text)}
    titles: dict[str, tuple[str, str]] = {}
    for m in TILE_LINK_RE.finditer(text):
        href = clean(m.group("href"))
        jid = re.search(r"/(\d+)/?$", href)
        if not jid:
            raise RuntimeError(f"SuccessFactors {entity}: identifiant introuvable dans {href!r}")
        titles.setdefault(jid.group(1), (clean(m.group("title")), href))
    if not titles or set(titles) - set(locs):
        raise RuntimeError(f"SuccessFactors {entity}: tuile sans titre/lieu (structure changée ?)")
    out = [{"id": i, "title": t, "location": locs[i], "url": f"https://{host}{h}", "entity": entity}
           for i, (t, h) in titles.items() if keep(locs[i])]
    total = TILE_TOTAL_RE.search(text)
    return out, int(total.group(1)) if total else None, len(titles)


def list_successfactors(host: str, base: str, entity: str, where: str = "Luxembourg") -> list[dict]:
    """`where` autre que « Luxembourg » (ex. « Paris ») : recherche par lieu idem, LU et FR gardées côté code."""
    keep = is_luxembourg if where == "Luxembourg" else lu_or_fr
    jobs, seen = [], 0
    for page in range(MAX_PAGES):
        params = {"q": "", "locationsearch": where, "startrow": seen}  # seen = lignes déjà lues (taille de page variable : 25, 20 LBBW)
        part, total, n = parse_successfactors(get(f"https://{host}{base}/search/", f"SuccessFactors {entity}", params=params).text, host, entity, keep)
        jobs += part
        seen += n
        if n == 0 or (total is None and n < PAGE) or (total is not None and seen >= total):
            if total is not None and seen != total:
                raise RuntimeError(f"SuccessFactors {entity}: {seen} lignes lues sur {total} annoncées")
            return jobs
        pause()
    raise RuntimeError(f"SuccessFactors {entity}: pagination non terminée après {MAX_PAGES} pages")


def fetch_successfactors(host: str, base: str, entity: str, where: str = "Luxembourg") -> list[dict]:
    return stages(list_successfactors(host, base, entity, where))


def fetch_nomura() -> list[dict]:
    return fetch_successfactors("careers.nomura.com", "/Nomura", "Nomura Luxembourg")


def fetch_swissre() -> list[dict]:
    return fetch_successfactors("careers.swissre.com", "", "Swiss Re Luxembourg")


def fetch_six() -> list[dict]:
    return fetch_successfactors("jobs.six-group.com", "", "SIX Luxembourg")


def fetch_riverty() -> list[dict]:
    return fetch_successfactors("jobsearch.createyourowncareer.com", "/Riverty", "Riverty Bank Luxembourg")


def fetch_lbbw() -> list[dict]:
    return fetch_successfactors("karriere.lbbw.de", "", "LBBW Luxembourg")


def fetch_nordlb() -> list[dict]:
    return fetch_successfactors("karriere.nordlb.de", "", "NORD/LB Luxembourg")


def fetch_deere() -> list[dict]:
    return fetch_successfactors("jobs.deere.com", "", "John Deere Luxembourg")


def fetch_mizuho() -> list[dict]:
    return fetch_successfactors("careers.mizuhoemea.com", "", "Mizuho Luxembourg")


def fetch_novobanco() -> list[dict]:
    # robots.txt (15/12/2026) : Disallow /applybutton/, /services/, etc. (pas /search/)
    return fetch_successfactors("recrutamento.novobanco.pt", "", "Novo Banco Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for fn in (fetch_nomura, fetch_swissre, fetch_six):
        print(fn.__name__, fn())
