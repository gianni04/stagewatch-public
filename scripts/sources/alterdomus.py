"""Veille stages Alter Domus (Luxembourg).

ATS identifie : Radancy (TalentBrew) sur careers.alterdomus.com.
Enumeration : jobs_sitemap.xml (non interdit par robots.txt). Les pages de
resultats */search-jobs/ sont interdites par robots.txt : non utilisees.
Confirmation : JSON-LD JobPosting de chaque page d'offre candidate.
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

import os
import sys

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

BASE = "https://careers.alterdomus.com"
ROBOTS_PATH = "/robots.txt"
SITEMAP_URL = BASE + "/en/jobs_sitemap.xml"
UA_PRODUCT = "C1-veille"
UA = "Mozilla/5.0 (compatible; C1-veille/1.0)"
TIMEOUT = (10, 30)
DETAIL_DELAY_S = 1.0
SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"

JOB_PATH_RE = re.compile(
    r"^/en/job/(?P<loc>[^/]+)/(?P<slug>[^/]+)/(?P<site>\d+)/(?P<id>\d+)/?$"
)
LU_RE = re.compile(
    r"luxembourg|kirchberg|munsbach|leudelange|belval|esch-sur-alzette|strassen|"
    r"bertrange|howald|senningerberg|findel|windhof|bettembourg|gasperich|contern|"
    r"mamer|capellen|\blux?\b",
    re.IGNORECASE,
)


# France : segment <ville> de l'URL d'offre ou lieu JSON-LD (filtre métier FR : banks_scanner)
FR_RE = re.compile(r"\bfrance\b|\bparis\b|la-?d[ée]fense|courbevoie|puteaux|neuilly|lyon|marseille|lille|bordeaux|toulouse|nantes|strasbourg|nice\b", re.IGNORECASE)
# ---------------------------------------------------------------- robots.txt
def _parse_robots(text: str) -> list[tuple[list[str], list[tuple[bool, str]]]]:
    """Parse robots.txt en groupes (agents, [(allow, pattern)])."""
    groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
    agents: list[str] = []
    rules: list[tuple[bool, str]] = []
    in_agent_block = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = (p.strip() for p in line.split(":", 1))
        field = field.lower()
        if field == "user-agent":
            if not in_agent_block and agents:
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(value.lower())
            in_agent_block = True
            continue
        in_agent_block = False
        if field in ("allow", "disallow") and agents:
            rules.append((field == "allow", value))
    if agents:
        groups.append((agents, rules))
    return groups


def _rules_for(groups, token: str) -> list[tuple[bool, str]]:
    token = token.lower()
    matched = [r for agents, r in groups if any(a != "*" and a in token for a in agents)]
    if not matched:
        matched = [r for agents, r in groups if "*" in agents]
    return [rule for rules in matched for rule in rules]


def _pattern_to_re(pat: str) -> re.Pattern:
    anchored = pat.endswith("$")
    body = pat[:-1] if anchored else pat
    rx = ".*".join(re.escape(part) for part in body.split("*"))
    return re.compile("^" + rx + ("$" if anchored else ""))


def _is_allowed(rules: list[tuple[bool, str]], path: str) -> bool:
    """RFC 9309 : la regle la plus longue correspondante gagne ; egalite -> Allow."""
    best: tuple[int, bool] | None = None
    for allow, pat in rules:
        if not pat:
            continue
        if _pattern_to_re(pat).match(path):
            if best is None or len(pat) > best[0] or (len(pat) == best[0] and allow):
                best = (len(pat), allow)
    return True if best is None else best[1]


class RobotsCache:
    """robots.txt par host. Erreur serveur -> exception (pas d'acces silencieux)."""

    def __init__(self, session: requests.Session) -> None:
        self._s = session
        self._rules: dict[str, list] = {}

    def _load(self, origin: str) -> list:
        resp = self._s.get(origin + ROBOTS_PATH, timeout=TIMEOUT)
        if resp.status_code == 200:
            text = resp.text
            if text.lstrip().startswith("<"):
                raise RuntimeError(f"robots.txt anormal (HTML) sur {origin}")
            return _parse_robots(text)
        if 400 <= resp.status_code < 500 and resp.status_code != 429:
            return []  # RFC 9309 : 4xx -> pas de restriction
        raise RuntimeError(f"robots.txt HTTP {resp.status_code} sur {origin}")

    def allowed(self, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._rules:
            self._rules[origin] = self._load(origin)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        return _is_allowed(_rules_for(self._rules[origin], UA_PRODUCT), path)


# ---------------------------------------------------------------- fetch helpers
def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "en,fr;q=0.8"})
    return s


def _get(session: requests.Session, robots: RobotsCache, url: str) -> requests.Response:
    if not robots.allowed(url):
        raise RuntimeError(f"interdit par robots.txt : {url}")
    resp = session.get(url, timeout=TIMEOUT)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code} sur {url}")
    return resp


def _job_entry(url: str) -> dict | None:
    parts = urlsplit(url)
    if parts.netloc != urlsplit(BASE).netloc:
        return None
    m = JOB_PATH_RE.match(parts.path)
    if not m:
        return None
    return {
        "id": m.group("id"),
        "url": f"{BASE}{parts.path.rstrip('/')}",
        "loc": m.group("loc").lower(),
        "slug": m.group("slug").lower(),
    }


def _sitemap_entries(session, robots, url: str, depth: int = 0) -> list[dict]:
    resp = _get(session, robots, url)
    ctype = resp.headers.get("Content-Type", "")
    if "xml" not in ctype.lower():
        raise RuntimeError(f"sitemap : content-type inattendu {ctype!r}")
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError as e:
        raise RuntimeError(f"sitemap XML invalide : {e}") from e
    if root.tag == SITEMAP_NS + "sitemapindex" and depth < 2:
        out: list[dict] = []
        for loc in root.findall(f"{SITEMAP_NS}sitemap/{SITEMAP_NS}loc"):
            out += _sitemap_entries(session, robots, (loc.text or "").strip(), depth + 1)
        return out
    if root.tag != SITEMAP_NS + "urlset":
        raise RuntimeError(f"sitemap : racine inattendue {root.tag}")
    entries = []
    for loc in root.findall(f"{SITEMAP_NS}url/{SITEMAP_NS}loc"):
        entry = _job_entry((loc.text or "").strip())
        if entry:
            entries.append(entry)
    return entries


def _job_detail(session, robots, url: str) -> dict:
    resp = _get(session, robots, url)
    for m in re.finditer(r'<script[^>]*ld\+json[^>]*>(.*?)</script>', resp.text, re.S):
        try:
            data = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict) and data.get("@type") == "JobPosting":
            title = (data.get("title") or "").strip()
            locs = data.get("jobLocation") or []
            if isinstance(locs, dict):
                locs = [locs]
            loc_name = ""
            if locs and isinstance(locs, list) and isinstance(locs[0], dict):
                addr = locs[0].get("address") or {}
                loc_name = ((addr.get("addressLocality") if isinstance(addr, dict) else addr) or "").strip()
            if not title:
                raise RuntimeError(f"JobPosting sans titre : {url}")
            return {"title": title, "location": loc_name}
    raise RuntimeError(f"pas de JSON-LD JobPosting : {url}")


def _collect(session, robots) -> tuple[list[dict], list[dict]]:
    """Retourne (toutes_offres_LU, stages_LU_confirmes)."""
    entries = _sitemap_entries(session, robots, SITEMAP_URL)
    if not entries:
        raise RuntimeError("sitemap : aucune offre trouvee (reponse anormale)")
    seen: set[str] = set()
    uniq = []
    for e in entries:
        if e["id"] not in seen:
            seen.add(e["id"])
            uniq.append(e)
    lu = [e for e in uniq if LU_RE.search(e["loc"])]
    if not lu:
        raise RuntimeError(f"aucune offre Luxembourg sur {len(uniq)} offres (anormal)")

    fr = [e for e in uniq if FR_RE.search(e["loc"]) and e not in lu]
    stages: list[dict] = []
    first = True
    attempts = failed = 0
    for e in lu + fr:  # slug « stage » seulement : peu de fiches ouvertes en plus pour la France
        if not keep_internship(e["slug"]):
            continue
        if not first:
            time.sleep(DETAIL_DELAY_S)
        first = False
        attempts += 1
        d = None
        for _try in range(2):  # 1 retry par fiche detail
            try:
                d = _job_detail(session, robots, e["url"])
                break
            except (RuntimeError, requests.RequestException):
                time.sleep(DETAIL_DELAY_S)
        if d is None:
            failed += 1  # fiche en erreur : ignoree et comptee
            continue
        if not keep_internship(d["title"]):
            continue
        loc_slug = e["loc"].replace("-", " ")
        in_lu = bool(LU_RE.search(d["location"]) or is_luxembourg(d["location"]) or LU_RE.search(e["loc"]) or is_luxembourg(loc_slug))
        if not (in_lu or FR_RE.search(d["location"]) or FR_RE.search(e["loc"])):
            continue
        stages.append({"id": e["id"], "title": d["title"],
                       "location": "Luxembourg" if in_lu else (d["location"] or e["loc"].replace("-", " ").title()) + ", France",
                       "url": e["url"]})
    if attempts and failed == attempts:
        raise RuntimeError(f"Alter Domus: les {attempts} fiches detail ont echoue")
    return lu, stages


def fetch_alterdomus_with_stats() -> tuple[list[dict], int]:
    """(stages LU confirmes, nb offres LU toutes categories)."""
    session = _session()
    robots = RobotsCache(session)
    lu, stages = _collect(session, robots)
    return stages, len(lu)


def fetch_alterdomus() -> list[dict]:
    """Stages Luxembourg Alter Domus : [{id, title, location, url}]. Leve si anormal."""
    stages, _ = fetch_alterdomus_with_stats()
    return stages


if __name__ == "__main__":
    stages, lu_total = fetch_alterdomus_with_stats()
    print(f"stages LU: {len(stages)}")
    for s in stages[:3]:
        print(f"  {s['id']} | {s['title']} | {s['location']} | {s['url']}")
    print(f"offres LU toutes categories: {lu_total}")
