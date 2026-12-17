"""Stages Vistra au Luxembourg : site Phenom jobs.vistra.com (liste via sitemap, detail par offre).

robots.txt (https://jobs.vistra.com/robots.txt) : interdit seulement */apply, */jobcart, */chatbot, */phenomtrack.min.js
et quelques pages Phenom. Les URL lues ici, /global/en/sitemap.xml et /global/en/job/<id>/<slug>, ne sont pas
interdites. Aucun POST, aucune API interne, aucun login. 1 s de pause, 1 + N requetes (N = offres stage candidates).
Le titre vient du slug du sitemap ; la localisation n'est lue que sur les offres au titre de stage.
"""
import re
import time
import urllib.parse

import requests
from internship_filter import keep_internship  # noqa: E402

BASE = "https://jobs.vistra.com"
SITEMAP = BASE + "/global/en/sitemap.xml"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
DELAY_S = 1.0
JOB_URL = re.compile(r"<loc>(https://jobs\.vistra\.com/global/en/job/(\d+)/([^<]+))</loc>")
LOCATION = re.compile(r'"location":"([^"]+)"')  # repli : 1er "location" de la page
JOB_LOC = re.compile(r'"jobLocation"\s*:.{0,500}?"addressLocality"\s*:\s*"([^"]+)"(?:.{0,200}?"addressCountry"\s*:\s*(?:\{[^}]*?"name"\s*:\s*)?"([^"]+)")?', re.S)


def _location(page: str):
    """Lieu du bloc JobPosting/jobLocation (« Ville, Pays ») si present, sinon 1er "location" de la page."""
    m = JOB_LOC.search(page)
    if m:
        return ", ".join(x for x in m.groups() if x)
    m = LOCATION.search(page)
    return m.group(1) if m else None
LU = re.compile(r"Luxembourg|Kirchberg|Munsbach|Leudelange|Belval|\bEsch\b|Strassen|Bertrange|Howald|Senningerberg|Findel|Windhof|Bettembourg|Gasperich|Contern|Mamer|Capellen|\bLUX?\b", re.I)  # format Phenom : "Ville, CODE_PAYS"

FR = re.compile(r"\bFrance\b|\bParis\b|La D[ée]fense|Puteaux|Courbevoie|Nanterre|Neuilly|Levallois|Boulogne-Billancourt|Issy-les-Moulineaux|Montrouge|Lyon|Marseille|Lille|Bordeaux|Toulouse|Nantes|Strasbourg|Rennes|Nice\b|Montpellier|Grenoble|Rueil|V[ée]lizy|, FRA?\b", re.I)  # France (filtre métier : banks_scanner)


def fetch_vistra() -> list:
    r = requests.get(SITEMAP, headers=UA, timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f"Vistra sitemap HTTP {r.status_code}")
    jobs = JOB_URL.findall(r.text)
    if not jobs:
        raise RuntimeError("Vistra: aucune offre dans le sitemap (structure changee ?)")
    candidates = []
    for url, jid, slug in jobs:
        title = urllib.parse.unquote(slug).replace("-", " ").strip()
        if keep_internship(title):
            candidates.append((url, jid, title))
    stages, errors = [], []
    for url, jid, title in candidates:
        time.sleep(DELAY_S)
        try:
            d = requests.get(url, headers=UA, timeout=20)
            if d.status_code != 200:
                raise RuntimeError(f"Vistra detail HTTP {d.status_code} pour {url}")
            loc = _location(d.text)
            if loc is None:
                raise RuntimeError(f"Vistra: localisation introuvable pour {url}")
        except (RuntimeError, requests.RequestException) as exc:
            errors.append(str(exc))  # une fiche en erreur ne fait pas tomber la source
            continue
        if LU.search(loc) or FR.search(loc):
            stages.append({"id": jid, "title": title, "location": loc, "url": url})
    if candidates and len(errors) == len(candidates):
        raise RuntimeError(f"Vistra: toutes les fiches détail ont échoué ({errors[0]})")
    return stages


if __name__ == "__main__":
    for j in fetch_vistra():
        print(j)
