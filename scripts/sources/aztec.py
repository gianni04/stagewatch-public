"""Aztec Group (Luxembourg) - stages scout.

Source officielle : site carriere aztec.group/careers -> ATS Workday
(aztecgroup.wd103.myworkdayjobs.com/External). Source d'enumeration : le
sitemap public du site Workday (/External/siteMap.xml), autorise par robots.txt.

Usage : python aztec.py
"""

from __future__ import annotations

import logging
import os
import re
import sys
import xml.etree.ElementTree as ET
from urllib.parse import unquote, urlsplit

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

log = logging.getLogger("aztec")

HOST = "aztecgroup.wd103.myworkdayjobs.com"
SITEMAP_URL = f"https://{HOST}/External/siteMap.xml"
UA = "C1-aztec-stage-scout/1.0"
TIMEOUT = (10, 30)  # (connect, read) secondes

JOB_RE = re.compile(
    r"^https://" + re.escape(HOST) + r"/External/job/([^/]+)/([^/]+?)_(R\d+(?:-\d+)?)$"
)


class AztecError(Exception):
    """Anomalie : toute erreur réseau, HTTP, parsing ou cohérence."""


class AztecBlocked(AztecError):
    """Chemin interdit par robots.txt : BLOQUÉ, endpoint non appelé."""


# ---------- robots.txt (RFC 9309) ----------

def _parse_robots(text: str) -> list[tuple[list[str], list[tuple[bool, str]]]]:
    groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
    agents: list[str] = []
    rules: list[tuple[bool, str]] = []
    seen_rule = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, val = (s.strip() for s in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            if seen_rule:
                groups.append((agents, rules))
                agents, rules, seen_rule = [], [], False
            agents.append(val.lower())
        elif key in ("allow", "disallow"):
            seen_rule = True
            if agents and val:
                rules.append((key == "allow", val))
    if agents:
        groups.append((agents, rules))
    return groups


def _select_rules(groups) -> list[tuple[bool, str]]:
    ua = UA.lower()
    specific: list[tuple[bool, str]] = []
    for agents, rules in groups:
        if any(a != "*" and a and a in ua for a in agents):
            specific.extend(rules)
    if specific:
        return specific
    star: list[tuple[bool, str]] = []
    for agents, rules in groups:
        if "*" in agents:
            star.extend(rules)
    return star


def _pattern_re(pattern: str) -> re.Pattern:
    anchored = pattern.endswith("$")
    core = pattern[:-1] if anchored else pattern
    body = ".*".join(re.escape(p) for p in core.split("*"))
    return re.compile("^" + body + ("$" if anchored else ""))


def _is_allowed(rules: list[tuple[bool, str]], target: str) -> bool:
    """Plus longue correspondance gagne ; Allow gagne à égalité ; sans match = autorisé."""
    best_len = -1
    best_allow = True
    for allow, pattern in rules:
        if _pattern_re(pattern).match(target):
            n = len(pattern)
            if n > best_len or (n == best_len and allow):
                best_len, best_allow = n, allow
    return best_allow


def _load_robots(host: str) -> list[tuple[bool, str]]:
    url = f"https://{host}/robots.txt"
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise AztecError(f"robots.txt injoignable ({host}): {exc}") from exc
    if 400 <= r.status_code < 500:
        return []  # RFC 9309 : 4xx = pas de restriction
    if r.status_code >= 500:
        raise AztecError(f"robots.txt {host} en erreur HTTP {r.status_code}")
    if r.status_code != 200:
        raise AztecError(f"robots.txt {host} HTTP inattendu {r.status_code}")
    return _select_rules(_parse_robots(r.text))


def _get_allowed(url: str, rules: list[tuple[bool, str]]) -> bytes:
    parts = urlsplit(url)
    target = parts.path + (f"?{parts.query}" if parts.query else "")
    if not _is_allowed(rules, target):
        raise AztecBlocked(f"BLOQUÉ : {target} interdit par robots.txt de {parts.netloc}")
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise AztecError(f"requête échouée {url}: {exc}") from exc
    if r.status_code != 200:
        raise AztecError(f"HTTP {r.status_code} sur {url}")
    return r.content


# ---------- parsing ----------

def _parse_jobs(xml_bytes: bytes) -> list[dict]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as exc:
        raise AztecError(f"sitemap XML invalide: {exc}") from exc
    locs = [el.text.strip() for el in root.iter() if el.tag.split("}")[-1] == "loc" and el.text]
    if not locs:
        raise AztecError("sitemap sans aucune URL : anomalie")

    jobs: list[dict] = []
    seen: dict[str, str] = {}
    bad = 0
    for url in locs:
        m = JOB_RE.match(url)
        if not m:
            bad += 1  # URL atypique : ignoree, comptee (majorite en echec : leve plus bas)
            log.warning("URL inattendue dans le sitemap: %s", url)
            continue
        location = unquote(m.group(1)).replace("-", " ").replace("  ", " ")
        slug = unquote(m.group(2))
        req = m.group(3)
        title = slug.replace("---", " – ").replace("-", " ")
        job_id = f"aztec-{req}"
        if job_id in seen and seen[job_id] != url:
            raise AztecError(f"id en double avec URLs différentes: {job_id}")
        seen[job_id] = url
        jobs.append({"id": job_id, "title": title, "location": location, "url": url})
    if bad * 2 > len(locs):
        raise AztecError(f"{bad} URLs inattendues sur {len(locs)} dans le sitemap: structure changee ?")
    return jobs


def _all_jobs() -> list[dict]:
    """Toutes catégories, tous lieux, depuis le sitemap Workday (robots vérifié)."""
    parts = urlsplit(SITEMAP_URL)
    rules = _load_robots(parts.netloc)
    xml_bytes = _get_allowed(SITEMAP_URL, rules)
    jobs = _parse_jobs(xml_bytes)
    if not jobs:
        raise AztecError("aucune offre extraite : anomalie")
    return jobs


def lu_all_jobs() -> list[dict]:
    """Toutes les offres Luxembourg, toutes catégories. Peut être vide (warning)."""
    lu = [j for j in _all_jobs() if is_luxembourg(j["location"])]
    if not lu:  # sitemap global non vide (verifie par _all_jobs) : 0 LU legitime
        log.warning("0 offre Luxembourg toutes categories (sitemap global non vide)")
    return lu


def fetch_aztec() -> list[dict]:
    """Stages Luxembourg uniquement : dicts {"id","title","location","url"}.

    [] si aucun stage LU (sitemap global non vide = zero prouve)."""
    stages = []
    for j in lu_all_jobs():
        if keep_internship(j["title"]):
            stages.append(j)
    return stages


if __name__ == "__main__":
    first = fetch_aztec()
    second = fetch_aztec()
    if [j["id"] for j in first] != [j["id"] for j in second]:
        raise AztecError("ids différents entre deux appels")
    lu_all = lu_all_jobs()
    print(f"Stages LU : {len(first)}")
    print(f"Offres LU toutes categories : {len(lu_all)}")
    if first:
        print("3 premiers stages :")
        for j in first[:3]:
            print(f"  {j['id']} | {j['title']} | {j['location']} | {j['url']}")
    else:
        print("Aucun stage LU ; 3 premieres offres LU (hors stage) :")
        for j in lu_all[:3]:
            print(f"  {j['id']} | {j['title']} | {j['location']} | {j['url']}")
    print("ids identiques entre les 2 appels : OK")
