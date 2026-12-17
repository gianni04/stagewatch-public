"""Veille stages Deloitte Luxembourg (jobs.deloitte.lu, SAP SuccessFactors jobs2web).

Source: flux RSS/Google-Base publie a l'URL sitemap_index.xml (autorise par robots.txt,
contient toutes les offres Luxembourg avec id, titre, lieu, lien). La categorie
"Trainees" (/go/Trainees/3746701/) est remplie en JavaScript via POST
/services/recruiting/v1/jobs, endpoint INTERDIT par robots.txt : jamais appele.
Le filtre stage se fait donc sur le titre (mots-cles intern/trainee/...).
"""

import html
import re
import urllib.robotparser
from urllib.parse import urljoin

import requests
from internship_filter import keep_internship  # noqa: E402

BASE = "https://jobs.deloitte.lu/"
FEED_URL = urljoin(BASE, "sitemap_index.xml")
ROBOTS_URL = urljoin(BASE, "robots.txt")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) veille-stages/1.0"
TIMEOUT = (10, 30)  # (connect, read) secondes

# Mots-cles stage (titre). \b evite "Internal" / "International".
# Evenements (recrutement, open day) qui ne sont pas des offres de stage.
EVENT_RE = re.compile(
    r"recruitment day|open day|one day of exploration|discover careers|event based",
    re.IGNORECASE,
)
LU_RE = re.compile(
    r"\b(luxembourg|kirchberg|munsbach|leudelange|belval|esch-sur-alzette|strassen|bertrange|howald"
    r"|senningerberg|findel|windhof|bettembourg|gasperich|contern|mamer|capellen|lu|lux)\b", re.IGNORECASE)
ITEM_RE = re.compile(r"<item>(.*?)</item>", re.DOTALL)


def _field(item: str, tag: str) -> str:
    m = re.search(rf"<{tag}>(.*?)</{tag}>", item, re.DOTALL)
    return html.unescape(m.group(1).strip()) if m else ""


def _check_robots(session: requests.Session) -> None:
    try:
        resp = session.get(ROBOTS_URL, timeout=TIMEOUT)
        if resp.status_code != 404:  # 404 = pas de robots.txt = tout autorise
            resp.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(f"Deloitte: robots.txt inaccessible: {exc}") from exc
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(resp.text.splitlines() if resp.status_code == 200 else [])
    if not rp.can_fetch(UA, FEED_URL):
        raise PermissionError("BLOQUE robots.txt")


def _fetch_pages(session: requests.Session) -> list[str]:
    """Le flux n'est pas pagine (une seule page, ~83 offres). Retourne les blocs XML."""
    pages = []
    url = FEED_URL
    seen = set()
    while url and url not in seen:  # garde-fou boucle
        seen.add(url)
        try:
            resp = session.get(url, timeout=TIMEOUT)
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise RuntimeError(f"Deloitte: flux illisible: {exc}") from exc
        pages.append(resp.content.decode("utf-8", errors="replace"))
        # pas de lien "next" dans ce flux ; boucle prevue si ca change
        m = re.search(r'<link rel="next" href="([^"]+)"', pages[-1])
        url = urljoin(url, html.unescape(m.group(1))) if m else None
    return pages


def fetch_deloitte() -> list[dict]:
    """Retourne les offres de stage Luxembourg : [{"id","title","location","url"}]."""
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept-Language": "en-GB,en;q=0.8"})
    _check_robots(session)

    results: dict[str, dict] = {}
    n_items = n_loc = 0
    for page in _fetch_pages(session):
        for block in ITEM_RE.findall(page):
            job_id = _field(block, "g:id") or _field(block, "guid")
            title = _field(block, "title")
            location = _field(block, "g:location")
            url = _field(block, "link")
            if not (job_id and title and url):
                continue
            n_items += 1
            n_loc += bool(location)
            if not LU_RE.search(location + " " + title):
                continue
            if EVENT_RE.search(title) or not keep_internship(title):
                continue
            results.setdefault(job_id, {"id": job_id, "title": title, "location": location, "url": url})
    if n_items == 0:  # le flux Deloitte contient ~80 offres : 0 = format change
        raise RuntimeError("Deloitte: aucun <item> exploitable dans le flux, format change ?")
    if n_loc == 0:  # g:location renomme : plus aucun lieu -> tout serait ecarte en silence
        raise RuntimeError("Deloitte: aucun item avec g:location, format change ?")
    return list(results.values())


if __name__ == "__main__":
    jobs = fetch_deloitte()
    print(f"{len(jobs)} stages Deloitte Luxembourg")
    for j in jobs[:3]:
        print(f"{j['title']} | {j['url']}")
