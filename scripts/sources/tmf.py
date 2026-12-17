"""Stages TMF Group au Luxembourg : Avature (tmf.avature.net/careersmarketplace), HTML serveur.

robots.txt (https://tmf.avature.net/robots.txt) : Allow /careersmarketplace ; seul /careersmarketplace/*qtvc= est
interdit, et le reste du site est en Disallow: /. Donc seules /careersmarketplace/SearchJobs/ (GET, parametres
search et jobOffset) et /careersmarketplace/JobDetail/... sont lues. Aucun POST, aucun login, aucun qtvc.
1 s de pause, au plus 10 pages par mot-cle + 1 requete par offre candidate (titre de stage).
"""
import html
import logging
import re
import time

import requests
from internship_filter import keep_internship  # noqa: E402

try:
    from notify_telegram import detail_cache, save_detail_cache
except ImportError:  # lancé seul : pas de cache
    def detail_cache(source, keys): return {}
    def save_detail_cache(source, cache): pass

log = logging.getLogger(__name__)

BASE = "https://tmf.avature.net/careersmarketplace"
SEARCH = BASE + "/SearchJobs/"
UA = {"User-Agent": "Mozilla/5.0 (compatible; StageWatch/1.0; veille de stages etudiants Luxembourg; respecte robots.txt)"}  # = http_util.UA
DELAY_S = 1.0
MAX_PAGES = 20  # « intern » : 42 résultats par pages de 6 le 28/10/2026 (10 pages = plafond trop juste)
# Avature cherche par mot entier : « intern » ne couvre pas « internship » (12/11/2026 : intern=41, internship=1,
# trainee=3, stage=0, stagiaire=0). Chaque mot supplementaire = 1 requete si 0 resultat.
KEYWORDS = ("intern", "internship", "stage", "stagiaire", "trainee")
JOB = re.compile(r'href="(https://tmf\.avature\.net/careersmarketplace/JobDetail/[^"]+/(\d+))"[^>]*>\s*([^<]+?)\s*</a>', re.S)
TOTAL = re.compile(r'aria-label="([\d,]+)\s+results"')  # Avature : « 4  results » (2 espaces) si N<10
LOC = re.compile(
    r'article__content__view__field__label">\s*Location\s*</div>\s*'
    r'<div class="article__content__view__field__value">\s*([^<]+?)\s*</div>',
    re.S,
)
LU = re.compile(r"Luxembourg|Kirchberg|Munsbach|Leudelange|Belval|\bEsch\b|Strassen|Bertrange|Howald|Senningerberg|Findel|Windhof|Bettembourg|Gasperich|Contern|Mamer|Capellen|\bLUX?\b", re.I)

FR = re.compile(r"\bFrance\b|\bParis\b|La D[ée]fense|Puteaux|Courbevoie|Nanterre|Neuilly|Levallois|Boulogne-Billancourt|Issy-les-Moulineaux|Montrouge|Lyon|Marseille|Lille|Bordeaux|Toulouse|Nantes|Strasbourg|Rennes|Nice\b|Montpellier|Grenoble|Rueil|V[ée]lizy|, FRA?\b", re.I)  # France (filtre métier : banks_scanner)


def _get(url: str, **kw) -> requests.Response:
    """GET avec jusqu'a 3 essais sur timeout de connexion et 2 sur timeout de lecture (lecture seule).
    banks_scanner.fetch_with_retry relance en plus toute la source une fois sur erreur reseau : ici on ne
    retente que la requete fautive (moins cher qu'un nouveau parcours complet)."""
    read_failures = 0
    for attempt in range(3):
        try:
            # connexion 5 s : Avature perd des connexions au hasard ; lecture 30 s (ReadTimeout a 5-20 s dans les logs)
            return requests.get(url, headers=UA, timeout=(5, 30), **kw)
        except requests.ConnectTimeout:
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))
        except requests.ReadTimeout:
            read_failures += 1
            if read_failures >= 2:
                raise
            time.sleep(5)


def _search(keyword: str, jobs: dict) -> None:
    offset, total, pages = 0, None, 0
    while pages < MAX_PAGES:
        r = _get(SEARCH, params={"search": keyword, "jobOffset": offset})
        if r.status_code != 200:
            raise RuntimeError(f"TMF/Avature HTTP {r.status_code} (search={keyword}, offset={offset})")
        if total is None:
            m = TOTAL.search(r.text)
            if m is None and JOB.findall(r.text):
                raise RuntimeError("TMF: compteur de resultats introuvable (structure changee ?)")
            total = int(m.group(1).replace(",", "")) if m else 0  # pas de compteur = 0 resultat
        found = JOB.findall(r.text)
        if not found:
            if offset < total:
                raise RuntimeError(f"TMF: page vide a offset={offset} alors que total={total}")
            break
        for url, jid, title in found:
            jobs.setdefault(jid, (url, html.unescape(title).strip()))
        offset += len(set(f[1] for f in found))
        pages += 1
        if offset >= total:
            break
        time.sleep(DELAY_S)
    else:
        raise RuntimeError(f"TMF: MAX_PAGES={MAX_PAGES} atteint (search={keyword})")


def fetch_tmf() -> list:
    jobs: dict = {}
    for kw in KEYWORDS:
        _search(kw, jobs)
        time.sleep(DELAY_S)
    if not jobs:
        raise RuntimeError("TMF: aucune offre trouvee (structure changee ?)")
    cands = {jid: v for jid, v in jobs.items() if keep_internship(v[1])}
    cache = detail_cache("TMF", cands)  # fiches deja lues : non re-ouvertes
    errors, tried, bad_format = [], 0, 0
    for jid, (url, title) in cands.items():
        if jid in cache:
            continue
        tried += 1
        time.sleep(DELAY_S)
        try:
            d = _get(url)
            if d.status_code != 200:
                raise RuntimeError(f"TMF detail HTTP {d.status_code} pour {url}")
            loc = LOC.search(d.text)
            if loc is None:
                bad_format += 1
                raise RuntimeError(f"TMF: localisation introuvable pour {url}")
        except (RuntimeError, requests.RequestException) as exc:
            errors.append(str(exc))  # une fiche en erreur ne fait pas tomber la source
            log.warning("TMF: fiche %s ignoree (%s)", url, exc)
            continue
        cache[jid] = {"title": title, "stage": True, "loc": loc.group(1),
                      "lu": bool(LU.search(loc.group(1)) or FR.search(loc.group(1)))}  # LU + FR
    save_detail_cache("TMF", cache)
    # toutes les fiches ouvertes en echec : cache vide, ou format change (fiche HTTP 200 sans lieu)
    if tried and len(errors) == tried and (not cache or bad_format):
        raise RuntimeError(f"TMF: toutes les fiches détail ont échoué ({errors[0]})")
    return [{"id": jid, "title": title, "location": cache[jid].get("loc") or "Luxembourg", "url": url}
            for jid, (url, title) in cands.items() if jid in cache and cache[jid]["lu"]]


if __name__ == "__main__":
    for j in fetch_tmf():
        print(j)
