"""Veille stages Nordea Luxembourg via le flux RSS sitemap_index.xml (SAP jobs2web).

Source: https://careers.nordea.com/sitemap_index.xml (RSS 2.0 + namespace g: Google Base).
robots.txt est verifie a chaque appel; si le flux est interdit, on leve une erreur.
"""
from __future__ import annotations

import re
import sys
import urllib.robotparser
import xml.etree.ElementTree as ET
from urllib.parse import urljoin

import os
import requests
from internship_filter import keep_internship  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_france, is_luxembourg  # noqa: E402

BASE ="https://careers.nordea.com"
FEED_URL = f"{BASE}/sitemap_index.xml"
ROBOTS_URL = f"{BASE}/robots.txt"
UA = "Mozilla/5.0 (compatible; stage-watch/1.0; personal job alert)"
TIMEOUT = 30
G = "{http://base.google.com/ns/1.0}"

# Format du flux: "<rue>, LU, L-2220". Pas de "luxembourg" libre (rue du Luxembourg ailleurs).
LU_RE = re.compile(r"(?:^|,)\s*(?:LU|LUX|Luxembourg|FR|FRA|France)\s*(?:,|$)", re.IGNORECASE)  # LU + FR (métier FR : banks_scanner)
FORMAT_RE = re.compile(r",\s*[A-Z]{2}\s*(?:,|$)")  # « <ville>, <PAYS ISO>, <cp> » : format du flux, tous pays
TRAILING_LOC_RE = re.compile(r"\s*\([^()]*\)\s*$")


class NordeaFeedError(RuntimeError):
    """Flux inaccessible, interdit, vide ou illisible."""


def _check_robots(session: requests.Session) -> None:
    resp = session.get(ROBOTS_URL, timeout=TIMEOUT)
    if resp.status_code == 404:
        return  # pas de robots.txt = pas de restriction
    if resp.status_code != 200:
        raise NordeaFeedError(f"robots.txt HTTP {resp.status_code}")
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(resp.text.splitlines())
    if not rp.can_fetch(UA, FEED_URL):
        raise NordeaFeedError("sitemap_index.xml interdit par robots.txt")


def _get_feed(session: requests.Session) -> bytes:
    resp = session.get(FEED_URL, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.content


def _parse_items(content: bytes) -> list[ET.Element]:
    if not content or not content.strip():
        raise NordeaFeedError("flux vide (corps HTTP vide)")
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise NordeaFeedError(f"flux XML illisible: {exc}") from exc
    items = root.findall("./channel/item")
    if not items:
        raise NordeaFeedError("flux vide: aucun <item> dans <channel>")
    return items


def _to_job(item: ET.Element) -> dict | None:
    job_id = (item.findtext(G + "id") or item.findtext("guid") or "").strip()
    link = (item.findtext("link") or "").strip()
    raw_title = (item.findtext("title") or "").strip()
    location = (item.findtext(G + "location") or "").strip()
    if not job_id or not link or not raw_title:
        return None
    return {
        "id": job_id,
        "title": TRAILING_LOC_RE.sub("", raw_title).strip(),
        "location": location,
        "url": urljoin(BASE, link),
        "_raw_title": raw_title,
    }


def _loc_recognized(location: str) -> bool:
    return bool(LU_RE.search(location) or is_luxembourg(location) or is_france(location))


def _is_lu_stage(title: str, location: str) -> bool:
    if not _loc_recognized(location):
        return False
    return keep_internship(title)


def fetch_nordea() -> list[dict]:
    """Renvoie les stages Luxembourg: [{"id","title","location","url"}, ...].

    Leve NordeaFeedError si le flux est interdit, vide ou illisible.
    Une liste vide signifie: flux lisible, aucun stage LU dans le flux.
    """
    with requests.Session() as session:
        session.headers["User-Agent"] = UA
        _check_robots(session)
        content = _get_feed(session)

    items = _parse_items(content)
    jobs: list[dict] = []
    seen: set[str] = set()
    valid = 0
    located = 0
    recognized = 0
    structured = 0
    for item in items:
        job = _to_job(item)
        if job is None:
            continue
        valid += 1
        if job["location"]:
            located += 1
            recognized += _loc_recognized(job["location"])
            structured += bool(FORMAT_RE.search(job["location"]))
        if job["id"] in seen:
            continue
        seen.add(job["id"])
        if _is_lu_stage(job["title"], job["location"]):  # titre sans le "(lieu)" final
            jobs.append({k: job[k] for k in ("id", "title", "location", "url")})
    if valid == 0:
        raise NordeaFeedError("flux illisible: aucun item avec id/link/title")
    if located == 0:
        raise NordeaFeedError("Nordea: aucun item avec g:location (champ renomme ?)")
    # Aucun lieu LU/FR est normal quand Nordea n'a pas d'offre LU/FR (constate le 2026-12-07 : PL, FI, SE, DK, NO...) :
    # on ne leve que si le format « ville, PAYS, cp » a lui-meme disparu (< moitie des lieux).
    if recognized == 0 and structured * 2 < located:
        raise NordeaFeedError("Nordea: g:location sans aucun lieu LU/FR reconnu (format change ?)")
    return jobs


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    stages = fetch_nordea()
    print(f"{len(stages)} stage(s) Luxembourg")
    for j in stages[:3]:
        print(f"{j['id']} | {j['title']} | {j['url']}")
