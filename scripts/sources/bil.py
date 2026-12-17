"""BIL (Banque Internationale a Luxembourg) - Luxembourg internship offers.

Chain (no login, no XHR replay, no bypass):
  bil.com careers URL -> 3xx to stayforacareer.com (checked, not followed to bil.com)
  -> robots.txt (RFC 9309 matcher) -> Sitemap index -> bil_careers sitemap
  -> one server-rendered HTML page per offer; taxonomy classes on the offer <article>.

Runtime: stdlib + requests + bs4.
"""
from __future__ import annotations

import logging
import re
import sys
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote, unquote, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from internship_filter import is_internship, not_internship  # noqa: E402

try:
    from notify_telegram import detail_cache, save_detail_cache
except ImportError:  # lancé seul : pas de cache
    def detail_cache(source, keys): return {}
    def save_detail_cache(source, cache): pass

log = logging.getLogger("bil")

ENTRY_URL = "https://stayforacareer.com/"  # site carrieres officiel BIL ; l ancienne page bil.com/en/BIL-group/careers redirige vers /en/404 depuis la refonte bil.com
ALLOWED_HOSTS = {"stayforacareer.com"}
UA = "Mozilla/5.0 (compatible; bil-jobs-fetch/1.0)"
UA_TOKEN = "bil-jobs-fetch"  # product token used for robots.txt group matching
TIMEOUT = (10, 30)  # (connect, read) seconds, on every request
MIN_DELAY = 0.5  # seconds between two HTTP requests (politeness)

# (d) slugs de contrat du site BIL (signal serveur), en plus du titre
STAGE_SLUGS = {"internship", "intern", "traineeship", "trainee", "stage", "stagiaire"}
LU_SLUG = "luxembourg"
JOB_RE = re.compile(r"^https://stayforacareer\.com/careers/([^/]+)/$")

LAST_TOTAL: int | None = None  # number of offers seen by the last fetch_bil() call


class FetchError(RuntimeError):
    """Anomaly: network, HTTP, parsing or consistency problem."""


class BlockedError(FetchError):
    """Path disallowed by robots.txt; the endpoint was NOT called."""


# ---------------------------------------------------------------- robots (RFC 9309)

def _norm_path(p: str) -> str:
    return quote(unquote(p), safe="/%:@!$&'()*+,;=-._~")


def _pattern_re(pat: str) -> re.Pattern:
    anchored = pat.endswith("$")
    body = pat[:-1] if anchored else pat
    rx = ".*".join(re.escape(part) for part in body.split("*"))
    return re.compile("^" + rx + ("$" if anchored else ""))


def parse_robots(text: str) -> list[tuple[list[str], list[tuple[bool, str]]]]:
    """Return groups as (user-agent tokens lowercased, [(is_allow, pattern)])."""
    groups: list[tuple[list[str], list[tuple[bool, str]]]] = []
    last_was_agent = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = (s.strip() for s in line.split(":", 1))
        field = field.lower()
        if field == "user-agent":
            if not last_was_agent or not groups:
                groups.append(([], []))
            groups[-1][0].append(value.lower())
            last_was_agent = True
            continue
        last_was_agent = False
        if field in ("allow", "disallow") and groups and value:  # empty value = no rule
            groups[-1][1].append((field == "allow", value))
    return groups


def robots_allows(text: str, path_and_query: str) -> bool:
    """RFC 9309: most specific (longest) matching rule wins; Allow wins ties."""
    groups = parse_robots(text)
    specific = [g for g in groups if UA_TOKEN in g[0]]
    chosen = specific or [g for g in groups if "*" in g[0]]
    rules = [r for _, rs in chosen for r in rs]
    path = _norm_path(path_and_query or "/")
    best: tuple[int, bool] | None = None
    for is_allow, pat in rules:
        if _pattern_re(pat).match(path):
            key = (len(pat), is_allow)  # True > False, so Allow wins on equal length
            if best is None or key > best:
                best = key
    return True if best is None else best[1]


# ---------------------------------------------------------------- HTTP

class _Session:
    def __init__(self) -> None:
        self._robots: dict[str, str] = {}
        self._last = 0.0

    def _raw_get(self, url: str, allow_redirects: bool = True) -> requests.Response:
        wait = MIN_DELAY - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        try:
            return requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT,
                                allow_redirects=allow_redirects)
        except requests.RequestException as exc:
            raise FetchError(f"reseau: {url}: {exc}") from exc
        finally:
            self._last = time.monotonic()

    def robots_text(self, base: str) -> str:
        if base not in self._robots:
            r = self._raw_get(f"{base}/robots.txt")
            if 400 <= r.status_code < 500:
                text = ""  # RFC 9309: 4xx on robots.txt = no restriction
            elif r.status_code == 200:
                text = r.text
            else:
                raise FetchError(f"robots.txt {base}: HTTP {r.status_code} (5xx/unexpected -> exception)")
            self._robots[base] = text
            log.info("robots %s: %s", base, "no restriction (4xx)" if not text else "parsed")
        return self._robots[base]

    def get(self, url: str, allow_redirects: bool = True) -> requests.Response:
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        path_q = parts.path + (f"?{parts.query}" if parts.query else "")
        if not robots_allows(self.robots_text(base), path_q):
            raise BlockedError(f"BLOQUE par robots.txt ({base}): {path_q}")
        return self._raw_get(url, allow_redirects=allow_redirects)


def _xml_locs(resp: requests.Response, what: str) -> list[str]:
    if resp.status_code != 200:
        raise FetchError(f"{what}: HTTP {resp.status_code}")
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError as exc:
        raise FetchError(f"{what}: XML invalide: {exc}") from exc
    return [e.text.strip() for e in root.iter() if e.tag.endswith("}loc") and e.text]


def _parse_offer(html: bytes, url: str) -> tuple[dict, list[str], list[str]]:
    soup = BeautifulSoup(html, "html.parser")
    art = soup.find(class_=re.compile(r"(^|\s)contract_type-"))
    if art is None:
        raise FetchError(f"pas de taxonomie contract_type: {url}")
    classes = art.get("class", [])
    contracts = [c[len("contract_type-"):] for c in classes if c.startswith("contract_type-")]
    locs = [c[len("career_location-"):] for c in classes if c.startswith("career_location-")]
    if not contracts or not locs:
        raise FetchError(f"taxonomie incomplete: {url}")
    m = re.search(r"(?:^|\s)post-(\d+)(?=\s|$)", " ".join(classes))
    if not m:
        raise FetchError(f"pas d'id WordPress: {url}")
    h1 = soup.find("h1")
    if h1 is None:
        raise FetchError(f"pas de titre (h1): {url}")
    title = " ".join(h1.get_text(" ").split())
    offer = {"id": f"bil-{m.group(1)}", "title": title,
             "location": "Luxembourg" if LU_SLUG in locs else ", ".join(locs), "url": url}
    return offer, contracts, locs


def _is_lu_stage(title: str, contracts: list[str], locs: list[str]) -> bool:
    if LU_SLUG not in locs or not_internship(title):
        return False
    if any(c in STAGE_SLUGS for c in contracts):
        return True
    return is_internship(title)


# ---------------------------------------------------------------- public API

def fetch_bil() -> list[dict]:
    """Return Luxembourg internships as [{"id","title","location","url"}], sorted by id.

    Raises FetchError / BlockedError on any anomaly. Sets LAST_TOTAL to the number
    of offers examined, which is what proves a genuine zero.
    """
    global LAST_TOTAL
    s = _Session()

    # 1. bil.com entry: follow redirects hop by hop (robots checked on each host) until
    #    the careers site; any hop outside bil.com / stayforacareer.com is an anomaly.
    url, hops = ENTRY_URL, 0
    while urlsplit(url).netloc not in ALLOWED_HOSTS:
        hop = s.get(url, allow_redirects=False)
        if hop.status_code not in (301, 302, 303, 307, 308) or hops >= 5:
            raise FetchError(f"entree bil.com inattendue: HTTP {hop.status_code} a {url}")
        nxt = urljoin(url, hop.headers.get("Location", ""))
        if urlsplit(nxt).netloc not in ALLOWED_HOSTS | {"www.bil.com"}:
            raise FetchError(f"redirection vers host inattendu: {nxt}")
        url, hops = nxt, hops + 1
    base = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}"

    # 2. sitemap declared in robots.txt -> index -> bil_careers child sitemap
    smaps = re.findall(r"(?im)^\s*sitemap\s*:\s*(\S+)\s*$", s.robots_text(base))
    if not smaps:
        raise FetchError(f"aucun Sitemap dans robots.txt de {base}")
    children = [u for u in _xml_locs(s.get(smaps[0]), "sitemap index") if "bil_careers" in u]
    if len(children) != 1:
        raise FetchError(f"sitemap bil_careers introuvable ou ambigu: {children}")
    job_urls = sorted({u for u in _xml_locs(s.get(children[0]), "bil_careers sitemap")
                       if JOB_RE.match(u) and JOB_RE.match(u).group(1) != "feed"})
    if not job_urls:
        raise FetchError("sitemap bil_careers sans aucune offre")
    log.info("sitemap: %d offres", len(job_urls))
    n_sitemap = len(job_urls)
    # toutes les fiches sont ouvertes: le type de contrat (contract_type-internship) est sur la fiche

    # 3. one server-rendered page per offer (une fiche en erreur est ignoree) ; fiches deja lues en cache
    cache = detail_cache("BIL", job_urls)
    opened, failed, bad_format, last_err = 0, 0, 0, ""
    for url in job_urls:
        if url in cache:
            continue
        opened += 1
        try:
            r = s.get(url)
            if r.status_code != 200:
                raise FetchError(f"offre HTTP {r.status_code}: {url}")
            if urlsplit(r.url).netloc not in ALLOWED_HOSTS:
                raise FetchError(f"redirection hors host: {url} -> {r.url}")
            try:
                o, contracts, locs = _parse_offer(r.content, url)
            except FetchError:
                bad_format += 1
                raise
            cache[url] = {"id": o["id"], "title": o["title"], "location": o["location"], "lu": LU_SLUG in locs,
                          "stage": any(c in STAGE_SLUGS for c in contracts) or is_internship(o["title"])}
        except BlockedError:
            raise
        except FetchError as exc:
            failed, last_err = failed + 1, str(exc)
            log.warning("fiche ignoree: %s", exc)
    log.info("fiches: %d ouvertes (%d en echec), %d en cache", opened, failed, len(cache) - opened + failed)
    save_detail_cache("BIL", cache)
    # toutes les fiches ouvertes illisibles : cache vide, ou format change (fiche HTTP 200 non analysable)
    if opened and failed == opened and (len(cache) == 0 or bad_format):
        raise FetchError(f"aucune fiche lisible sur {opened} ouvertes: {last_err}")

    ids = [e["id"] for e in cache.values()]
    if len(set(ids)) != len(ids):
        raise FetchError("ids d'offres dupliques")
    LAST_TOTAL = n_sitemap  # offres LU/autres vues au sitemap (preuve du zero)

    stages = sorted(({"id": e["id"], "title": e["title"], "location": e["location"], "url": u}
                     for u, e in cache.items() if e["lu"] and e["stage"] and not not_internship(e["title"])),
                    key=lambda o: o["id"])
    if not stages:
        log.warning("0 stage LU parmi %d offres au sitemap (zero prouve par le total)", LAST_TOTAL)
    return stages


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    run1 = fetch_bil()
    total = LAST_TOTAL
    run2 = fetch_bil()
    if [o["id"] for o in run1] != [o["id"] for o in run2]:
        raise FetchError("ids differents entre deux appels")
    print(f"stages LU: {len(run1)}")
    print(f"total offres: {total}")
    print(f"ids stables sur 2 appels: OK ({len(run2)} ids)")
    for o in run1[:3]:
        print(f"  {o['id']} | {o['title']} | {o['url']}")
