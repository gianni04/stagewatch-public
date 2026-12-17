"""Stages finance / economie de l'Etat luxembourgeois (GovJobs) ; historiquement l'AED seule, d'ou le nom du module.

Garde les stages dont le ministere ou l'administration releve des Finances / de l'Economie (ministeres, AED, ACD, Douanes,
Tresorerie, IGF, STATEC, CSSF, BCL, CAA) ou dont le titre est finance / economie (scope.is_finance, « econom* »).
robots.txt govjobs (2026-12-15) interdit les URL de recherche (?q=stage&b=0) mais autorise la pagination seule (?b=N) :
on lit donc la liste dediee « Postes de stage » (pas la recherche). Les 262 offres de la liste generale (?b=0..260, 20 par page)
ne contiennent aucun stage (faux positifs « dépistage », « international »), la liste dediee est donc complete.

Source publique : portail GovJobs (postes de l'Etat luxembourgeois), liste
"Stages pour eleves et etudiants / Postes de stage" :
https://govjobs.public.lu/fr/postuler/jobs-stages-etudiants/stages/postes-stage.html

Constats de la recherche :
- aed.gouvernement.lu/fr/recrutement.html renvoie tous les postes vers GovJobs
  et ne mentionne aucun stage.
- aed.public.lu redirige vers pfi.public.lu (pas de page stage).
- Aucun flux RSS ni API JSON publique n'a ete trouve sur GovJobs : seul le HTML
  serveur est exploitable. Pas de login.

Regles appliquees : robots.txt verifie selon RFC 9309 (plus longue regle
gagne, Allow a egalite), timeouts partout, exceptions en cas d'anomalie.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from internship_filter import is_internship  # noqa: E402
from scope import is_finance  # noqa: E402

LIST_URL = "https://govjobs.public.lu/fr/postuler/jobs-stages-etudiants/stages/postes-stage.html"
ALLOWED_HOST = "govjobs.public.lu"
LIST_PATH_PREFIX = "/fr/postuler/jobs-stages-etudiants/stages/postes-stage/"
PRODUCT_TOKEN = "aed-stage-check"
USER_AGENT = f"{PRODUCT_TOKEN}/1.0 (lecture de la liste publique des stages)"
HEADERS = {"User-Agent": USER_AGENT, "Accept": "text/html", "Accept-Language": "fr"}
TIMEOUT = (5, 20)  # (connexion, lecture) en secondes

# Ministere / administration finance-economie (texte normalise : minuscules, sans accents)
AED_RE = re.compile(
    r"enregistrement,? des domaines|\baed\b|\bfinances?\b|\beconomi\w*|contributions directes|\bacd\b|\btresorerie\b"
    r"|\bstatec\b|statistique|\bcssf\b|surveillance du secteur financier|banque centrale|\bbcl\b"
    r"|douanes? et accises|commissariat aux assurances|\bcaa\b")
_TITLE_ECO_RE = re.compile(r"\beconomi\w*|\bstatistiq\w*")


class AEDFetchError(RuntimeError):
    """Anomalie : on leve plutot que de renvoyer une liste incorrecte."""


class RobotsBlocked(AEDFetchError):
    """robots.txt interdit le chemin : l'endpoint n'est pas appele."""


def _norm(text: str) -> str:
    """Minuscules, sans accents, espaces normalises (pour comparer les libelles)."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.lower().split())


# --- robots.txt : parseur RFC 9309 maison (urllib.robotparser non utilise) ---

def _parse_robots(text: str) -> list[tuple[list[str], list[tuple[bool, str]]]]:
    groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
    agents: list[str] = []
    rules: list[tuple[bool, str]] = []
    last_was_agent = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if agents and not last_was_agent:
                groups.append((agents, rules))
                agents, rules = [], []
            agents.append(value.lower())
            last_was_agent = True
            continue
        if key in ("allow", "disallow") and agents:
            rules.append((key == "allow", value))
        last_was_agent = False
    if agents:
        groups.append((agents, rules))
    return groups


def _rules_for_us(groups) -> list[tuple[bool, str]]:
    """Groupes nommes dont le jeton correspond a notre product token, sinon '*'."""
    named = [r for agents, r in groups
             if any(a and a != "*" and a in PRODUCT_TOKEN for a in agents)]
    if named:
        return [x for r in named for x in r]
    return [x for agents, r in groups if "*" in agents for x in r]


def _pattern_to_regex(pattern: str) -> re.Pattern:
    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    rx = "".join(".*" if ch == "*" else re.escape(ch) for ch in body)
    return re.compile("^" + rx + ("$" if anchored else ""))


def _is_allowed(rules: list[tuple[bool, str]], path_and_query: str) -> bool:
    """RFC 9309 : la regle la plus longue qui matche gagne ; Allow gagne a egalite."""
    best_allow = -1
    best_disallow = -1
    for allow, pattern in rules:
        if not pattern:  # 'Disallow:' vide = aucune restriction
            continue
        if _pattern_to_regex(pattern).match(path_and_query):
            if allow:
                best_allow = max(best_allow, len(pattern))
            else:
                best_disallow = max(best_disallow, len(pattern))
    if best_disallow < 0:
        return True
    return best_allow >= best_disallow


def _check_robots(url: str) -> None:
    parts = urlsplit(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    session = requests.Session()
    session.max_redirects = 5  # RFC 9309 : au moins 5 redirections
    try:
        resp = session.get(robots_url, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
    except requests.RequestException as exc:
        raise AEDFetchError(f"robots.txt injoignable ({robots_url}): {exc}") from exc
    if 400 <= resp.status_code < 500:
        rules: list[tuple[bool, str]] = []  # RFC 9309 : 4xx = pas de restriction
    elif 200 <= resp.status_code < 300:
        rules = _rules_for_us(_parse_robots(resp.text))
    else:
        raise AEDFetchError(f"robots.txt HTTP {resp.status_code} sur {parts.netloc}")
    path_q = parts.path + (("?" + parts.query) if parts.query else "")
    if not _is_allowed(rules, path_q):
        raise RobotsBlocked(f"BLOQUE : robots.txt de {parts.netloc} interdit {path_q}")


# --- HTTP ---

def _get_listing_html() -> str:
    _check_robots(LIST_URL)
    try:
        resp = requests.get(LIST_URL, headers=HEADERS, timeout=TIMEOUT, allow_redirects=True)
    except requests.RequestException as exc:
        raise AEDFetchError(f"liste GovJobs injoignable: {exc}") from exc
    if resp.status_code != 200:
        raise AEDFetchError(f"liste GovJobs HTTP {resp.status_code}")
    if resp.url != LIST_URL:
        raise AEDFetchError(f"redirection inattendue vers {resp.url}")
    if "text/html" not in resp.headers.get("content-type", ""):
        raise AEDFetchError(f"content-type inattendu: {resp.headers.get('content-type')}")
    if len(resp.text) < 1000:
        raise AEDFetchError(f"reponse trop courte ({len(resp.text)} car.)")
    return resp.text


# --- parsing ---

def _fields(card) -> dict[str, str]:
    out: dict[str, str] = {}
    for li in card.select("ul.article-custom > li"):
        span, value = li.find("span"), li.find("b")
        if span is not None and value is not None:
            out[_norm(span.get_text(" "))] = " ".join(value.get_text(" ").split())
    return out


def _check_facets(soup: BeautifulSoup, count: int) -> None:
    """Les facettes doivent exister et ne pas contredire nettement le nombre d'annonces lues."""
    totals: dict[str, int] = {}
    for block in soup.select("details.filter"):
        summary = block.find("summary")
        if summary is None:
            continue
        name = _norm(summary.get_text(" "))
        for key in ("niveau d'etudes", "duree du stage"):
            if name.startswith(key):
                total = 0
                for link in block.select("a.filter-value"):
                    m = re.search(r"\((\d+)\)\s*$", link.get_text(" "))
                    if m is None:
                        raise AEDFetchError(f"compteur de facette illisible: {link.get_text(' ')!r}")
                    total += int(m.group(1))
                totals[key] = total
    missing = [k for k in ("niveau d'etudes", "duree du stage") if k not in totals]
    if missing:
        raise AEDFetchError(f"facettes absentes: {missing}")
    # Les facettes GovJobs sont incoherentes entre elles (5 vs 4) : seul garde-fou, liste vide ou nettement tronquee.
    top = max(totals.values())
    if count * 2 < top:
        raise AEDFetchError(f"{count} annonces lues alors qu'une facette en compte {top}: resultat non fiable")


def _parse_listing(html: str) -> tuple[list[dict], int]:
    """Renvoie (stages AED, nombre total d'annonces de la liste)."""
    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one('a[rel="next"], nav.pagination, .pagination') is not None:
        raise AEDFetchError("pagination detectee : non geree, resultat incomplet")
    cards = soup.select("article.search-result--job")
    if not cards:
        # Vrai 0 (aucun poste de stage ouvert) : page intacte (blocs de filtres presents)
        # et compteurs de facettes a 0. Sinon, structure changee -> exception.
        if soup.select_one("details.filter") is None:
            raise AEDFetchError("aucune annonce ni filtre : structure HTML changee ?")
        _check_facets(soup, 0)
        return [], 0
    _check_facets(soup, len(cards))

    results: list[dict] = []
    seen: set[str] = set()
    with_admin = 0
    for card in cards:
        link = card.select_one("h2.article-title a[href]")
        if link is None:
            raise AEDFetchError("annonce sans lien titre")
        title = " ".join(link.get_text(" ").split())
        url = urljoin(LIST_URL, link["href"])
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc != ALLOWED_HOST \
                or not parts.path.startswith(LIST_PATH_PREFIX):
            raise AEDFetchError(f"lien d'annonce inattendu: {url}")
        m = re.search(r"-(\d+)\.html$", parts.path)
        if m is None:
            raise AEDFetchError(f"pas d'identifiant dans l'URL: {url}")
        ann_id = f"govjobs-{m.group(1)}"
        if ann_id in seen:
            raise AEDFetchError(f"identifiant en double: {ann_id}")
        seen.add(ann_id)

        fields = _fields(card)
        if "administration" in fields:
            with_admin += 1
        is_stage = "duree du stage" in fields or is_internship(title)
        org = " ".join((fields.get("ministere", ""), fields.get("administration", "")))
        is_aed = (AED_RE.search(_norm(org)) is not None or is_finance(title)
                  or _TITLE_ECO_RE.search(_norm(title)) is not None)
        if is_stage and is_aed:
            admin = fields.get("administration", "")
            entity = " - ".join(x for x in (fields.get("ministere", ""), "" if "departement ministeriel" in _norm(admin) else admin) if x)
            results.append({
                "id": ann_id,
                "title": title,
                "location": fields.get("lieu", ""),
                "url": url,
                "entity": entity,
            })
    if with_admin == 0:
        raise AEDFetchError("champ 'administration' absent de toutes les annonces : structure changee ?")
    return results, len(cards)


# --- API publique ---

def fetch_aed_report() -> tuple[list[dict], int]:
    """(stages AED, nombre total d'annonces de stage lues sur la liste GovJobs)."""
    return _parse_listing(_get_listing_html())


def fetch_aed() -> list[dict]:
    """Stages finance / economie de l'Etat : dicts {"id", "title", "location", "url", "entity"}. Liste vide = prouvee par fetch_aed_report()."""
    return fetch_aed_report()[0]


if __name__ == "__main__":
    aed1, total1 = fetch_aed_report()
    aed2, total2 = fetch_aed_report()
    if [d["id"] for d in aed1] != [d["id"] for d in aed2] or total1 != total2:
        raise AEDFetchError("ids ou total differents entre deux appels")
    print(f"Stages AED : {len(aed1)}")
    print(f"Total annonces de stage lues (GovJobs) : {total1}")
    print("Ids identiques entre deux appels : OK")
    for item in aed1[:3]:
        print(item)
