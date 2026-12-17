"""EY Luxembourg: stages via EY SuccessFactors (careers.ey.com), sitemap + fiches detail.

Source: https://careers.ey.com/sitemap.xml (autorise par robots.txt) -> URLs /ey/job/Luxembourg-...
puis fiche detail (schema.org JobPosting, HTML serveur) pour les seuls candidats stage.
Le board Yello (eyglobal.yello.co) est abandonne : 2 offres LU seulement, dont un stage perime.

Runtime: stdlib + requests. Leve en cas d'anomalie ; [] seulement si des offres LU existent (total > 0).
"""

import re
import time
import xml.etree.ElementTree as ET
from datetime import date
from html import unescape
import os
import sys
from urllib.parse import unquote, urlsplit

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

try:
    from notify_telegram import detail_cache, save_detail_cache
except ImportError:  # lancé seul : pas de cache
    def detail_cache(source, keys): return {}
    def save_detail_cache(source, cache): pass

UA = "ey-stage-check/1.0 (public careers listing read; robots-aware)"
ROBOTS_TOKEN = "ey-stage-check"
TIMEOUT = (5, 30)

HOST = "https://careers.ey.com"
SITEMAP_URL = HOST + "/sitemap.xml"
LU_PATH_RE = re.compile(r"^/ey/job/Luxembourg-[^/]+/(\d+)/?$")
ANY_PATH_RE = re.compile(r"^/ey/job/([^/]+)/(\d+)/?$")  # commune LU en prefixe du slug (fiche confirme le lieu)
# France : le sitemap donne /ey/job/<Ville>-<titre>/<id> ; seules les URL dont le slug dit « stage » sont ouvertes
FR_PATH_RE = re.compile(r"^/ey/job/(?:Paris|Neuilly|Lyon|Marseille|Lille|Bordeaux|Toulouse|Nantes|Strasbourg|Rennes|Nice"
                        r"|Courbevoie|Puteaux|Montpellier|Grenoble|Rueil|Levallois|Nanterre|Boulogne|Issy)[^/]*/(\d+)/?$", re.I)
FR_LOC_RE = re.compile(r"\bFR\b|France|Paris|Lyon|Marseille|Lille|Bordeaux|Toulouse|Nantes|Strasbourg|Rennes|Nice\b"
                       r"|Courbevoie|Puteaux|Montpellier|Grenoble|Rueil|Levallois|Nanterre|Boulogne|Issy|Neuilly", re.I)

YEAR_RE = re.compile(r"\b(20\d\d)\b")
TITLE_RE = re.compile(r'itemprop="title"[^>]*>(.*?)</span>', re.S)
ADDR_RE = re.compile(r'itemprop="streetAddress"\s+content="([^"]*)"')

_ROBOTS_CACHE: dict[str, list] = {}
_STATS: dict = {}


class RobotsBlocked(Exception):
    """Path disallowed by robots.txt (RFC 9309): the endpoint must not be called."""


# ---------- robots.txt (RFC 9309) ----------

def _parse_robots(text: str) -> dict[str, list[tuple[bool, str]]]:
    groups: dict[str, list[tuple[bool, str]]] = {}
    agents: list[str] = []
    last_was_rule = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = (p.strip() for p in line.split(":", 1))
        field = field.lower()
        if field == "user-agent":
            if last_was_rule:
                agents, last_was_rule = [], False
            agents.append(value.lower())
            groups.setdefault(value.lower(), [])
        elif field in ("allow", "disallow"):
            last_was_rule = True
            if not value:  # empty Disallow = no restriction
                continue
            for agent in agents:
                groups[agent].append((field == "allow", value))
    return groups


def _select_rules(groups: dict[str, list], token: str) -> list[tuple[bool, str]]:
    best = None
    for agent in groups:
        if agent != "*" and agent in token.lower() and (best is None or len(agent) > len(best)):
            best = agent
    return groups.get(best or "*", [])


def _rule_regex(pattern: str) -> re.Pattern:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    rx = "".join(".*" if c == "*" else re.escape(c) for c in body)
    return re.compile("^" + rx + ("$" if anchored else ""), re.DOTALL)


def _is_allowed(rules: list[tuple[bool, str]], path_q: str) -> bool:
    """Longest matching rule wins; Allow wins ties; no match = allowed."""
    best_len, allowed = -1, True
    for is_allow, pattern in rules:
        if _rule_regex(pattern).match(path_q):
            n = len(pattern)
            if n > best_len or (n == best_len and is_allow):
                best_len, allowed = n, is_allow
    return allowed


def _robots_rules(origin: str) -> list[tuple[bool, str]]:
    if origin in _ROBOTS_CACHE:
        return _ROBOTS_CACHE[origin]
    url = origin + "/robots.txt"
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise RuntimeError(f"robots.txt inaccessible: {url}: {e}") from e
    if 400 <= r.status_code < 500:
        rules: list[tuple[bool, str]] = []  # 4xx = no restriction
    elif r.status_code == 200:
        rules = _select_rules(_parse_robots(r.text), ROBOTS_TOKEN)
    else:
        raise RuntimeError(f"robots.txt HTTP {r.status_code}: {url}")
    _ROBOTS_CACHE[origin] = rules
    return rules


def _check_robots(origin: str, path_q: str) -> None:
    if not _is_allowed(_robots_rules(origin), path_q):
        raise RobotsBlocked(f"BLOQUÉ par robots.txt de {origin} pour {path_q}")


# ---------- HTTP ----------

def _get(url: str) -> requests.Response:
    parts = urlsplit(url)
    path_q = parts.path + (f"?{parts.query}" if parts.query else "")
    _check_robots(f"{parts.scheme}://{parts.netloc}", path_q)  # before any call to the endpoint
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise RuntimeError(f"réseau: {url}: {e}") from e
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code} sur {url}")
    return r


def _past(title: str) -> bool:
    """True si toutes les annees du titre sont < annee courante - 1 (« Summer 2025 » reste visible en 2026)."""
    years = [int(y) for y in YEAR_RE.findall(title)]
    return bool(years) and max(years) < date.today().year - 1


# ---------- public API ----------

def fetch_ey() -> list[dict]:
    """Return EY Luxembourg internship offers: dicts {id, title, location, url}."""
    _ROBOTS_CACHE.clear()
    try:
        root = ET.fromstring(_get(SITEMAP_URL).content)
    except ET.ParseError as e:
        raise RuntimeError(f"sitemap XML invalide: {e}") from e
    if root.tag.rsplit("}", 1)[-1] != "urlset":
        raise RuntimeError("sitemap: racine inattendue (index ?)")
    locs = [(el.text or "").strip() for el in root.iter() if el.tag.rsplit("}", 1)[-1] == "loc"]
    if not locs:
        raise RuntimeError("sitemap vide")

    lu = {}
    for u in locs:
        path = urlsplit(u).path
        m = LU_PATH_RE.match(path)
        if m:
            lu[m.group(1)] = u
            continue
        m = ANY_PATH_RE.match(unquote(path))
        if m and is_luxembourg(" ".join(m.group(1).split("-")[:3])):  # 3 mots : « Esch-sur-Alzette »
            lu[m.group(2)] = u
            continue
        m = FR_PATH_RE.match(unquote(path))
        slug = unquote(path).replace("-", " ")
        if m and keep_internship(slug):
            lu[m.group(1)] = u  # stage France (candidat sur le slug), ouvert comme les fiches LU
    if not lu:
        raise RuntimeError(f"0 offre LU sur {len(locs)} URL du sitemap: anomalie")

    cache = detail_cache("EY", lu)  # fiches deja lues : non re-ouvertes
    opened = failed = bad_format = 0
    last_err = None
    for job_id in sorted(lu):
        if job_id in cache:
            continue
        url = lu[job_id]
        time.sleep(0.3)  # politesse: toutes les fiches LU sont ouvertes (pas de filtre sur le slug)
        opened += 1
        try:
            page = _get(url).text
            tm, am = TITLE_RE.search(page), ADDR_RE.search(page)
            if not tm or not am:
                bad_format += 1
                raise RuntimeError(f"fiche {job_id}: titre ou lieu absent")
        except RobotsBlocked:
            raise
        except RuntimeError as e:
            failed, last_err = failed + 1, e  # une fiche en erreur ne fait pas tomber la source
            continue
        title = " ".join(unescape(re.sub(r"<[^>]+>", " ", tm.group(1))).split())
        addr = am.group(1)
        cache[job_id] = {"title": title, "loc": addr,
                         "lu": bool(re.search(r"\bLU\b|Luxembourg", addr) or FR_LOC_RE.search(addr)),  # LU + FR
                         "stage": keep_internship(title)}
    save_detail_cache("EY", cache)
    # toutes les fiches ouvertes en echec : cache vide, ou format change (fiche HTTP 200 non analysable)
    if opened and failed == opened and (not cache or bad_format):
        raise RuntimeError(f"toutes les fiches EY ont echoue: {last_err}")
    stages = [{"id": f"ey-{job_id}", "title": e["title"], "location": e.get("loc") or "Luxembourg", "url": lu[job_id]}
              for job_id, e in sorted(cache.items()) if e["lu"] and e["stage"] and not _past(e["title"])]

    _STATS.clear()
    _STATS.update(sitemap_total=len(locs), lu_total=len(lu), lu_stages=len(stages))
    return stages


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(encoding="utf-8")
    first = fetch_ey()
    stats = dict(_STATS)
    second = fetch_ey()
    ids1 = [d["id"] for d in first]
    ids2 = [d["id"] for d in second]
    assert ids1 == ids2, f"ids instables: {ids1} vs {ids2}"
    assert len(set(ids1)) == len(ids1), "ids en double"
    print(f"Sitemap: {stats['sitemap_total']} URL | Offres LU toutes catégories: {stats['lu_total']}")
    print(f"Stages LU: {len(first)}")
    for d in first:
        print(f"  {d['id']} | {d['title']} | {d['url']}")
    print(f"ids stables: OK ({len(ids1)} ids identiques sur 2 appels)")
