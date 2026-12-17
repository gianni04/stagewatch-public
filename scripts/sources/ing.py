"""Veille stages ING Luxembourg (careers.ing.com, ATS Radancy/TalentBrew).

Source: sitemap public https://careers.ing.com/fr/jobs_sitemap.xml (autorise par robots.txt,
qui n'interdit que /search-jobs/). Les URLs d'offres contiennent la ville
(/fr/emploi/luxembourg/<slug>/3121/<id>). On garde les URLs Luxembourg dont le slug
contient un mot de stage, puis on lit titre + lieu dans le JSON-LD (JobPosting) de la page
detail de ces seuls candidats. Plus aucun appel a /search-jobs/ (interdit par robots.txt).
Pas de login, pas de contournement. robots.txt verifie a chaque appel.
"""
from __future__ import annotations

import html
import json
import logging
import os
import re
import sys
import time
import urllib.robotparser
import xml.etree.ElementTree as ET

import requests
from internship_filter import keep_internship  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402

try:
    from notify_telegram import detail_cache, save_detail_cache
except ImportError:  # lancé seul : pas de cache persistant
    def detail_cache(source, keys): return {}
    def save_detail_cache(source, cache): pass

log = logging.getLogger("ing")

BASE = "https://careers.ing.com"
SITEMAP_URL = BASE + "/fr/jobs_sitemap.xml"
ROBOTS_URL = BASE + "/robots.txt"
EMPLOI_PREFIX = BASE + "/fr/emploi/"
# LU : scope.is_luxembourg (segment d'URL, tirets -> espaces) ; lu/lux = codes pays.
LU_CODES = ("lu", "lux")
# France : villes ING FR présentes dans le sitemap (le slug « stage » filtre avant ouverture des fiches)
FR_CITIES = ("paris", "lyon", "lille", "marseille", "bordeaux", "toulouse", "nantes", "strasbourg", "nice", "courbevoie")
FR_LOC_RE = re.compile(r"\b(" + "|".join(FR_CITIES + ("france",) + LU_CODES) + r")\b", re.IGNORECASE)  # FR + code pays LU
TIMEOUT = (10, 30)  # (connect, read) secondes
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# Mot de stage dans le slug (separe par des tirets: "international" ne matche pas).
LD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
SM_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"

_detail_cache: dict[str, dict] = {}  # titre/lieu d'une offre ne changent pas: 1 GET par offre


def _robots_ok(session: requests.Session, urls: list[str]) -> bool:
    """True si robots.txt autorise toutes les URLs. Erreur reseau / non-200 = refus."""
    try:
        r = session.get(ROBOTS_URL, timeout=TIMEOUT)
    except requests.RequestException:
        return False
    if r.status_code == 404:
        return True
    if r.status_code != 200:
        return False
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(r.text.splitlines())
    return all(rp.can_fetch(UA, u) for u in urls)


def _lu_candidates(session: requests.Session) -> list[str]:
    try:
        r = session.get(SITEMAP_URL, timeout=TIMEOUT)
        r.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(f"ING: sitemap illisible: {exc}") from exc
    try:
        root = ET.fromstring(r.content)  # bytes: l'XML declare utf-8 (pas de mojibake)
    except ET.ParseError as exc:
        raise RuntimeError(f"ING: sitemap illisible: {exc}") from exc
    urls = [(u.findtext(SM_NS + "loc") or "").strip() for u in root.findall(SM_NS + "url")]
    lu = []
    for u in urls:
        seg = u[len(EMPLOI_PREFIX):].split("/")[0] if u.startswith(EMPLOI_PREFIX) else ""
        if seg and (seg in LU_CODES or seg in FR_CITIES or is_luxembourg(seg.replace("-", " "))):
            lu.append(u)
    if not lu:
        raise RuntimeError(f"ING: 0 URL Luxembourg dans le sitemap ({len(urls)} URLs): structure changee ?")
    cands = []
    for u in lu:
        slug = u[len(EMPLOI_PREFIX):].split("/", 1)[1].split("/")[0]
        if keep_internship(slug.replace("-", " ")):
            cands.append(u)
    return cands


def _detail(session: requests.Session, url: str) -> dict:
    """{id,title,location,url} depuis le JSON-LD JobPosting de la page detail."""
    job_id = url.rstrip("/").rsplit("/", 1)[-1]
    if job_id in _detail_cache:
        return _detail_cache[job_id]
    last: Exception | None = None
    for attempt in range(2):  # un timeout ponctuel ne doit pas coûter la fiche
        try:
            r = session.get(url, timeout=TIMEOUT)
            r.raise_for_status()
            break
        except requests.RequestException as exc:
            last = exc
            time.sleep(2)
    else:
        raise RuntimeError(f"ING: fiche {url} illisible: {last}")
    text = r.content.decode("utf-8", errors="replace")
    posting = None
    for blob in LD_RE.findall(text):
        try:
            data = json.loads(blob)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            posting = data
            break
    if posting is None or not posting.get("title"):
        raise RuntimeError(f"ING: JSON-LD JobPosting introuvable sur {url}")
    locs = posting.get("jobLocation") or []
    if isinstance(locs, dict):
        locs = [locs]
    places = []
    for loc in locs:
        addr = (loc or {}).get("address") or {}
        city, country = addr.get("addressLocality"), addr.get("addressCountry")
        places.append(", ".join(x for x in (city, country) if x))
    location = " | ".join(p for p in places if p) or "Luxembourg"
    job = {
        "id": job_id,
        "title": " ".join(html.unescape(posting["title"]).split()),
        "location": location,
        "url": url,
    }
    _detail_cache[job_id] = job
    return job


def _is_lu_internship(job: dict) -> bool:
    if not (is_luxembourg(job["location"]) or FR_LOC_RE.search(job["location"])):
        return False
    return keep_internship(job["title"])


def fetch_ing() -> list[dict]:
    """Stages/internships au Luxembourg, dicts {id, title, location, url}."""
    session = requests.Session()
    session.headers["User-Agent"] = UA
    if not _robots_ok(session, [SITEMAP_URL, EMPLOI_PREFIX]):
        raise RuntimeError("BLOQUE robots.txt: sitemap ou pages d'offres interdits")
    out = []
    cands = _lu_candidates(session)
    # fiches deja lues (cache persistant) : non re-ouvertes ; purge des offres disparues
    _detail_cache.clear()
    _detail_cache.update(detail_cache("ING", [u.rstrip("/").rsplit("/", 1)[-1] for u in cands]))
    errors: list[str] = []
    opened = 0
    for url in cands:
        job_id = url.rstrip("/").rsplit("/", 1)[-1]
        if job_id not in _detail_cache:
            opened += 1
            time.sleep(1)  # pas de rafale sur le site
        try:
            job = _detail(session, url)
        except RuntimeError as exc:  # une fiche en erreur n'invalide pas les autres
            errors.append(str(exc))
            log.warning("%s", exc)
            continue
        if _is_lu_internship(job):
            out.append({k: job[k] for k in ("id", "title", "location", "url")})
    save_detail_cache("ING", dict(_detail_cache))
    # toutes les fiches ouvertes en echec : cache vide, ou format change (JSON-LD absent d'une page lue)
    if opened and len(errors) == opened and (len(_detail_cache) == 0 or any("JSON-LD" in e for e in errors)):
        raise RuntimeError(f"ING: les {opened} fiches ouvertes sont en erreur (ex. {errors[0]})")
    return out


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    jobs = fetch_ing()
    print(f"Stages LU: {len(jobs)}")
    for job in jobs[:3]:
        print(f"{job['title']} | {job['url']}")


if __name__ == "__main__":
    main()
