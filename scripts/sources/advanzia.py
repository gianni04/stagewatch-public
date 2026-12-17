"""Advanzia Bank S.A. (Munsbach, LU) - stages (intern/trainee) au Luxembourg.

Source officielle : https://www.advanzia.com/en/careers
  - Pas d'API JSON publique detectee : la liste des offres est servie dans le
    payload RSC (Next.js) de la page carriere ; CMS sous-jacent : Sanity.
  - Detail par offre : https://www.advanzia.com/en/job/<slug>
    (JSON-LD schema.org JobPosting : jobLocation, employmentType, identifier).
Domaine advanzia-credit.com : NON utilise (frauduleux, signale CSSF).
Hosts appeles : www.advanzia.com uniquement (robots.txt verifie, RFC 9309).
"""

from __future__ import annotations

import json
import re
import sys
import urllib.parse

import requests
from internship_filter import is_internship, not_internship  # noqa: E402

BASE = "https://www.advanzia.com"
CAREERS_URL = BASE + "/en/careers"
JOB_URL = BASE + "/en/job/{slug}"
UA_TOKEN = "advanzia-verif"
UA = "advanzia-verif/1.0 (stage check; stdlib+requests)"
TIMEOUT = (10, 30)  # (connect, read) secondes

# (d) propre a Advanzia : exclusions testees sur titre+slug+type de contrat JSON-LD (contrat CDI/CDD/job etudiant), en plus de la regle centrale
EXCLUDE_RE = re.compile(
    r"\b(?:cdi|cdd|alternance|apprenti|apprentice|apprenticeship|"
    r"job[ -][eé]tudiant|student[ -]job|summer[ -]job)\b",
    re.IGNORECASE,
)
LD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
PUSH_MARK = "self.__next_f.push([1,"
CAREER_MARK = '"_type":"career"'

LAST_RUN: dict = {}


class AdvanziaError(RuntimeError):
    """Anomalie : le resultat ne doit pas etre pris pour un vrai zero."""


class AdvanziaBlocked(AdvanziaError):
    """Chemin interdit par robots.txt : endpoint non appele."""


# ---------- robots.txt (RFC 9309) ----------

_robots_cache: dict[str, list] = {}


def _parse_robots(text: str) -> list:
    groups: list = []
    agents: list[str] = []
    rules: list[tuple[str, str]] = []
    in_rules = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        key, val = key.strip().lower(), val.strip()
        if key == "user-agent":
            if in_rules:
                groups.append((agents, rules))
                agents, rules, in_rules = [], [], False
            agents.append(val.lower())
        elif key in ("allow", "disallow") and agents:
            in_rules = True
            rules.append((key, val))
    if agents:
        groups.append((agents, rules))
    return groups


def _select_group(groups: list) -> list:
    # Groupe le plus specifique (token contenu dans notre UA) ; sinon '*'.
    best, best_len = None, -1
    for agents, rules in groups:
        for a in agents:
            if a and a != "*" and a in UA_TOKEN and len(a) > best_len:
                best, best_len = rules, len(a)
    if best is not None:
        return best
    for agents, rules in groups:
        if "*" in agents:
            return rules
    return []


def _pattern_matches(pattern: str, path: str) -> bool:
    anchored = pattern.endswith("$")
    core = pattern[:-1] if anchored else pattern
    rx = "".join(".*" if c == "*" else re.escape(c) for c in core)
    return re.match("^" + rx + ("$" if anchored else ""), path) is not None


def _allowed(rules: list, path: str) -> bool:
    # RFC 9309 : la regle la plus longue gagne ; Allow gagne a egalite.
    best_kind, best_len = "allow", -1
    for kind, pat in rules:
        if pat == "":
            continue  # Disallow vide = pas de regle
        if _pattern_matches(pat, path):
            n = len(pat)
            if n > best_len or (n == best_len and kind == "allow"):
                best_kind, best_len = kind, n
    return best_kind == "allow"


def _robots_rules(origin: str) -> list:
    if origin in _robots_cache:
        return _robots_cache[origin]
    url = origin + "/robots.txt"
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise AdvanziaError(f"robots.txt injoignable ({url}): {e}") from e
    if 400 <= r.status_code < 500:
        rules: list = []  # 4xx = pas de restriction
    elif r.status_code == 200:
        rules = _select_group(_parse_robots(r.text))
    else:  # 5xx ou autre : on leve
        raise AdvanziaError(f"robots.txt HTTP {r.status_code} ({url})")
    _robots_cache[origin] = rules
    return rules


def _check_robots(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    if not _allowed(_robots_rules(origin), path):
        raise AdvanziaBlocked(f"BLOQUE: {path} interdit par robots.txt de {origin}")


# ---------- HTTP ----------

def _get(url: str) -> str:
    _check_robots(url)
    try:
        r = requests.get(
            url,
            headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"},
            timeout=TIMEOUT,
        )
    except requests.RequestException as e:
        raise AdvanziaError(f"GET {url}: {e}") from e
    if urllib.parse.urlsplit(r.url).netloc != urllib.parse.urlsplit(url).netloc:
        raise AdvanziaError(f"GET {url}: redirection vers un autre host ({r.url})")
    if r.status_code != 200:
        raise AdvanziaError(f"GET {url}: HTTP {r.status_code}")
    return r.text


# ---------- parsing ----------

def _rsc_payload(html: str) -> str:
    dec = json.JSONDecoder()
    parts: list[str] = []
    pos = 0
    while True:
        i = html.find(PUSH_MARK, pos)
        if i < 0:
            break
        try:
            val, _ = dec.raw_decode(html, i + len(PUSH_MARK))
        except ValueError as e:
            raise AdvanziaError(f"payload RSC illisible: {e}") from e
        if isinstance(val, str):
            parts.append(val)
        pos = i + 1
    return "".join(parts)


def _career_docs(payload: str) -> tuple[int, dict[str, dict]]:
    dec = json.JSONDecoder()
    docs: dict[str, dict] = {}
    markers = 0
    pos = 0
    while True:
        q = payload.find(CAREER_MARK, pos)
        if q < 0:
            break
        markers += 1
        pos = q + 1
        s = payload.rfind('{"_id"', 0, q)
        if s < 0:
            raise AdvanziaError("payload: objet career sans _id")
        try:
            obj, _ = dec.raw_decode(payload, s)
        except ValueError as e:
            raise AdvanziaError(f"payload: objet career illisible: {e}") from e
        if obj.get("_type") != "career":
            raise AdvanziaError("payload: objet career incoherent")
        for key in ("_id", "slug", "title"):
            if not isinstance(obj.get(key), str) or not obj[key]:
                raise AdvanziaError(f"payload: champ '{key}' manquant")
        docs.setdefault(obj["_id"], obj)
    return markers, docs


def _jobposting(html: str, slug: str, url: str) -> dict:
    for m in LD_RE.finditer(html):
        try:
            data = json.loads(m.group(1))
        except ValueError:
            continue
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                ident = item.get("identifier") or {}
                if isinstance(ident, dict) and ident.get("value") not in (None, slug):
                    raise AdvanziaError(f"JobPosting identifiant != slug ({url})")
                return item
    raise AdvanziaError(f"JSON-LD JobPosting absent: {url}")


def _location(jp: dict, url: str) -> tuple[str, str]:
    loc = jp.get("jobLocation") or {}
    if isinstance(loc, list):
        loc = loc[0] if loc else {}
    addr = loc.get("address") or {}
    locality = str(addr.get("addressLocality") or "").strip()
    country = str(addr.get("addressCountry") or "").strip()
    if not locality and not country:
        raise AdvanziaError(f"lieu absent du JobPosting: {url}")
    return locality, country


def _is_lu(locality: str, country: str) -> bool:
    low = locality.lower()
    return ("luxembourg" in low or "munsbach" in low or low in ("lu", "lux")
            or country.upper() in ("LU", "LUX", "LUXEMBOURG"))


# ---------- public API ----------

def fetch_advanzia() -> list[dict]:
    """Stages (intern/trainee) au Luxembourg : [{"id","title","location","url"}].

    Leve AdvanziaError / AdvanziaBlocked en cas d'anomalie.
    Nombre total d'offres prouve dans LAST_RUN["total"].
    """
    html = _get(CAREERS_URL)
    payload = _rsc_payload(html)
    if not payload:
        raise AdvanziaError("payload RSC vide : structure de la page changee ?")
    markers, docs = _career_docs(payload)
    if markers == 0 or not docs:
        raise AdvanziaError("aucune offre trouvee sur la page carriere : anomalie")

    if not any("isActive" in d for d in docs.values()):
        raise AdvanziaError("champ isActive absent de toutes les offres : structure changee ?")
    stages: list[dict] = []
    active = 0
    tried = failed = 0
    for doc in docs.values():
        if not doc.get("isActive"):
            continue
        active += 1
        title, slug = doc["title"], doc["slug"]
        if not is_internship(f"{title} {slug}"):
            continue
        url = JOB_URL.format(slug=urllib.parse.quote(slug))
        tried += 1
        try:
            jp = _jobposting(_get(url), slug, url)
            locality, country = _location(jp, url)
        except AdvanziaBlocked:
            raise
        except AdvanziaError as e:
            failed += 1  # une fiche en erreur ne fait pas tomber la source
            err = e
            continue
        text = f"{title} {slug} {jp.get('title', '')} {jp.get('employmentType', '')}"  # pas la description (faux positifs)
        if not_internship(text) or EXCLUDE_RE.search(text):
            continue  # alternance / CDI / CDD / job etudiant
        if not _is_lu(locality, country):
            continue
        location = locality if "luxembourg" in locality.lower() else f"{locality or 'Luxembourg'}, Luxembourg"
        stages.append({"id": doc["_id"], "title": title, "location": location, "url": url})

    # 0 offre active est un etat legitime (structure deja verifiee par la presence d'isActive)
    if tried and failed == tried:
        raise AdvanziaError(f"toutes les fiches detail ont echoue: {err}")
    ids = [s["id"] for s in stages]
    if len(set(ids)) != len(ids):
        raise AdvanziaError("ids en double dans les stages")
    LAST_RUN.clear()
    LAST_RUN.update({"total": len(docs), "active": active, "stages": len(stages)})
    return stages


def _main() -> int:
    try:
        first = fetch_advanzia()
        total, active = LAST_RUN["total"], LAST_RUN["active"]
        second = fetch_advanzia()
    except AdvanziaError as e:
        print(f"ERREUR: {e}", file=sys.stderr)
        return 1
    if [s["id"] for s in first] != [s["id"] for s in second]:
        print("ERREUR: ids differents entre deux appels", file=sys.stderr)
        return 1
    print(f"Stages LU: {len(first)} | Offres totales: {total} (actives: {active})")
    for s in first[:3]:
        print(f"  {s['title']} | {s['url']}")
    print(f"ids identiques entre 2 appels: OK ({len(first)} ids)")
    return 0


if __name__ == "__main__":
    sys.exit(_main())
