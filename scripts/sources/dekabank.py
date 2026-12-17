"""Stages DekaBank Luxembourg : source officielle karriere.deka.de (SAP SuccessFactors).

Chaine : sitemap.xml (autorise) -> pages detail /job/... (schema.org JobPosting, HTML serveur).
Runtime : stdlib + requests. Pas de login, pas de contournement, pas de Playwright.
"""
from __future__ import annotations

import logging
import re
import time
import os
import sys
import xml.etree.ElementTree as ET
from html import unescape
from urllib.parse import quote, unquote, urlsplit

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

BASE = "https://karriere.deka.de"
SITEMAP_URL = BASE + "/sitemap.xml"
UA = "Mozilla/5.0 (compatible; dekabank-stage-check/1.0)"
UA_TOKEN = "dekabank-stage-check"  # jeton compare aux groupes robots.txt
TIMEOUT = (10, 30)  # (connexion, lecture) en secondes
PAUSE_S = 0.5  # pause polie entre deux requetes
MAX_REDIRECTS = 5  # RFC 9309 2.3.1.2
MAX_SITEMAP_DEPTH = 3

log = logging.getLogger("dekabank")
_DETAIL_CACHE: dict[str, dict] = {}  # job_id -> fiche (evite de rouvrir les pages a chaque cycle)
LAST_RUN: dict = {}  # rempli par fetch_dekabank : lu_total, lu_all, sitemap_total


class DekaError(RuntimeError):
    """Anomalie : le fetch leve une exception, il ne renvoie jamais [] en silence."""


class DekaBlockedError(DekaError):
    """Chemin interdit par robots.txt : l'endpoint n'a pas ete appele."""


# Stages : mots-cles du brief, bornes par \b pour eviter 'internal', 'Stagen', etc.
# Exclusions prioritaires (titre seulement) : Ausbildung, alternance, Werkstudent, CDI, CDD.
# Pre-filtre sur le slug d'URL (superset) ; la decision finale vient de la page detail.
LU_SLUG_HINT = re.compile(
    r"(?:^|-)(?:L-\d{4}|Luxemb\w*|Senningerberg|Niederanven|Contern|Bertrange|Strassen|"
    r"Munsbach|Leudelange|Findel|Kirchberg|Bettembourg|Hesperange|Mamer|Esch-sur-Alzette)"
    r"(?=-|$)",
    re.I,
)
LU_LOC_RE = re.compile(r"(?:^|[,\s-])LU(?=[,\s-]|$)|\bL-\d{4}\b|Luxemb", re.I)
JOB_PATH_RE = re.compile(r"^/job/(?P<slug>[^/]+)/(?P<id>\d{6,})/?$")
TITLE_RE = re.compile(r'itemprop="title"[^>]*>(.*?)</span>', re.S)
ADDR_RE = re.compile(r'itemprop="streetAddress"\s+content="([^"]*)"')
JOBPOSTING_MARK = 'itemtype="http://schema.org/JobPosting"'


# ---------------------------------------------------------------- robots.txt (RFC 9309)

def _parse_robots(text: str) -> list[tuple[list[str], list[tuple[str, str]]]]:
    """Retourne des groupes (agents en minuscules, regles (allow|disallow, valeur))."""
    groups: list[tuple[list[str], list[tuple[str, str]]]] = []
    agents: list[str] | None = None
    rules: list[tuple[str, str]] | None = None
    after_agent = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, _, value = line.partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            if not after_agent or agents is None:  # nouveau groupe
                agents, rules = [], []
                groups.append((agents, rules))
            agents.append(value.lower())
            after_agent = True
            continue
        after_agent = False
        if field in ("allow", "disallow") and rules is not None:
            rules.append((field, value))
    return groups


def _rules_for_token(groups, token: str) -> list[tuple[str, str]]:
    """Groupe nomme avec le jeton (fusionne si doublon), sinon groupe '*'."""
    token = token.lower()
    chosen = [r for agents, r in groups if token in agents]
    if not chosen:
        chosen = [r for agents, r in groups if "*" in agents]
    merged: list[tuple[str, str]] = []
    for rules in chosen:
        merged.extend(rules)
    return merged


def _norm_path(path: str) -> str:
    return quote(unquote(path), safe="/?&=;:@!$'()*+,~-._")


def _rule_regex(pattern: str) -> re.Pattern:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    rx = ".*".join(re.escape(part) for part in body.split("*"))
    return re.compile("^" + rx + ("$" if anchored else ""), re.S)


def _is_allowed(rules: list[tuple[str, str]], target: str) -> bool:
    """La regle la plus longue qui matche gagne ; Allow gagne a egalite ; aucune = autorise."""
    best_len, best_allow = -1, True
    for kind, raw in rules:
        if not raw:  # 'Disallow:' vide = aucune restriction
            continue
        pattern = _norm_path(raw)
        if not _rule_regex(pattern).match(target):
            continue
        allow = kind == "allow"
        plen = len(pattern)
        if plen > best_len or (plen == best_len and allow):
            best_len, best_allow = plen, allow
    return best_allow


class _Client:
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.max_redirects = MAX_REDIRECTS
        self.session.headers.update({"User-Agent": UA})
        self._robots: dict[str, list] = {}
        self._last = 0.0

    def _robots_groups(self, base: str):
        if base in self._robots:
            return self._robots[base]
        try:
            resp = self.session.get(base + "/robots.txt", timeout=TIMEOUT, allow_redirects=True)
        except requests.RequestException as exc:
            raise DekaError(f"robots.txt injoignable ({base}): {exc}") from exc
        code = resp.status_code
        if 200 <= code < 300:
            groups = _parse_robots(resp.content.decode("utf-8", errors="replace"))
        elif 400 <= code < 500:
            groups = []  # RFC 9309 2.3.1.3 : indisponible -> pas de restriction
        else:
            raise DekaError(f"robots.txt {base}: HTTP {code} -> exception levee")
        self._robots[base] = groups
        return groups

    def check_robots(self, url: str) -> None:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        target = _norm_path(target)
        rules = _rules_for_token(self._robots_groups(base), UA_TOKEN)
        if not _is_allowed(rules, target):
            raise DekaBlockedError(
                f"BLOQUE : {target} interdit par robots.txt de {parts.netloc} (endpoint non appele)"
            )

    def get(self, url: str, accept: str) -> bytes:
        self.check_robots(url)  # avant tout appel reseau sur cet endpoint
        wait = PAUSE_S - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        try:
            resp = self.session.get(
                url, timeout=TIMEOUT, allow_redirects=False, headers={"Accept": accept}
            )
        except requests.RequestException as exc:
            raise DekaError(f"GET {url}: {exc}") from exc
        self._last = time.monotonic()
        if resp.status_code != 200:
            raise DekaError(f"GET {url}: HTTP {resp.status_code} (anomalie)")
        return resp.content

    def sitemap_locs(self, url: str, depth: int = 0) -> list[str]:
        if depth > MAX_SITEMAP_DEPTH:
            raise DekaError("sitemap: profondeur maximale depassee")
        body = self.get(url, "application/xml,text/xml")
        try:
            root = ET.fromstring(body)
        except ET.ParseError as exc:
            raise DekaError(f"sitemap XML invalide ({url}): {exc}") from exc
        kind = _local(root.tag)
        locs = [(el.text or "").strip() for el in root.iter() if _local(el.tag) == "loc"]
        if kind == "sitemapindex":
            out: list[str] = []
            for child in locs:
                out.extend(self.sitemap_locs(child, depth + 1))
            return out
        if kind == "urlset":
            return locs
        raise DekaError(f"sitemap: racine inattendue '{kind}' ({url})")

    def detail(self, url: str, job_id: str) -> dict:
        try:
            page = self.get(url, "text/html").decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DekaError(f"page detail non UTF-8 ({url}): {exc}") from exc
        if JOBPOSTING_MARK not in page:
            raise DekaError(f"schema JobPosting absent ({url})")
        tm, am = TITLE_RE.search(page), ADDR_RE.search(page)
        if not tm:
            raise DekaError(f"titre absent ({url})")
        title = _clean(tm.group(1))
        # Lieu : microdata streetAddress ; a defaut le slug d'URL genere par le site
        # (ex. 'Wiesbaden-...-HE-65203'), certaines pages n'ont pas la microdata.
        location = _clean(am.group(1)) if am else _slug(url).replace("-", " ")
        if not title or not location:
            raise DekaError(f"titre ou lieu vide ({url})")
        return {"id": f"deka-{job_id}", "title": title, "location": location, "url": url}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _clean(text: str) -> str:
    return unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))).strip()


def _slug(url: str) -> str:
    return unquote(urlsplit(url).path).split("/")[2]


def _job_index(urls: list[str]) -> dict[str, str]:
    """id numerique -> URL canonique (la sitemap). Leve sur doublon ou URL inattendue."""
    index: dict[str, str] = {}
    odd = 0
    for url in urls:
        parts = urlsplit(url)
        match = JOB_PATH_RE.match(unquote(parts.path))
        if not match or parts.netloc != urlsplit(BASE).netloc:
            odd += 1  # item atypique : ignore et compte (leve plus bas si majorite)
            log.warning("URL /job/ atypique ignoree dans la sitemap: %s", url)
            continue
        job_id = match.group("id")
        if job_id in index and index[job_id] != url:
            raise DekaError(f"id {job_id} present avec deux URL differentes")
        index[job_id] = url
    if odd and odd * 2 > len(urls):
        raise DekaError(f"sitemap: {odd}/{len(urls)} URL /job/ inattendues (structure changee ?)")
    if not index:
        raise DekaError("sitemap: aucune URL /job/ exploitable")
    return index


def _is_lu(location: str) -> bool:
    return bool(LU_LOC_RE.search(location))


def _is_stage(title: str) -> bool:
    return keep_internship(title)


def fetch_dekabank() -> list[dict]:
    """Stages (Praktikum/intern/stage/trainee...) au Luxembourg, triees par id.

    Leve DekaError / DekaBlockedError en cas d'anomalie. LAST_RUN garde le total LU.
    """
    client = _Client()
    urls = client.sitemap_locs(SITEMAP_URL)
    job_urls = [u for u in urls if urlsplit(u).path.startswith("/job/")]
    if not job_urls:
        raise DekaError(f"sitemap: 0 URL /job/ sur {len(urls)} URL (anomalie)")
    index = _job_index(job_urls)

    lu_all: list[dict] = []
    stages: list[dict] = []
    tried = failed = 0
    last_err: Exception | None = None
    for job_id in sorted(index, key=int):
        url = index[job_id]
        slug = _slug(url)
        if not (LU_SLUG_HINT.search(slug) or is_luxembourg(slug.replace("-", " "))):
            continue  # slug d'une autre localisation (ex. HE-60315) : hors LU
        if job_id not in _DETAIL_CACHE:
            tried += 1
            try:
                _DETAIL_CACHE[job_id] = client.detail(url, job_id)
            except DekaBlockedError:
                raise
            except DekaError as exc:
                failed, last_err = failed + 1, exc  # une fiche en erreur ne fait pas tomber la source
                log.warning("fiche ignoree: %s", exc)
                continue
        job = _DETAIL_CACHE[job_id]
        if not _is_lu(job["location"]):
            continue  # faux positif du pre-filtre (ex. homonyme allemand)
        lu_all.append(job)
        if _is_stage(job["title"]):
            stages.append(job)

    if tried and failed == tried:
        raise DekaError(f"toutes les fiches detail ont echoue ({failed}): {last_err}")
    if not lu_all:
        raise DekaError(f"0 offre LU sur {len(index)} offres sitemap : anomalie, pas de [] silencieux")
    LAST_RUN.clear()
    LAST_RUN.update(
        lu_total=len(lu_all),
        lu_all=[j["title"] for j in lu_all],
        sitemap_total=len(index),
    )
    if not stages:
        log.warning("0 stage LU ; %d offres LU toutes categories verifiees", len(lu_all))
    return stages


if __name__ == "__main__":
    first = fetch_dekabank()
    lu_first = LAST_RUN["lu_total"]
    second = fetch_dekabank()
    lu_second = LAST_RUN["lu_total"]
    if first != second or lu_first != lu_second:
        raise DekaError("deux appels different (ids ou total LU)")
    print(f"Stages LU: {len(second)}")
    print(f"Offres LU toutes categories: {lu_second}")
    for job in second[:3]:
        print(f"{job['id']} | {job['title']} | {job['location']} | {job['url']}")
