"""Deutsche Boerse / Clearstream careers: Luxembourg internships.

Source: the careers SPA (Nuxt, my-job-shop.com "JobShop" platform) loads its
offers client-side from a Typesense search index. Flow reproduced with requests:

1. GET  https://api.my-job-shop.com/api/offer/v1/search/api-key
        ?filter=backoffice_vanity:deutsche-boerse-en   (header X-Tenant-Id)
        -> short-lived, search-only scoped key (same key the page's JS fetches).
2. POST https://api.my-job-shop.com/api/typesense/multi_search?x-typesense-api-key=KEY
        collection "offers", q="*", paginated.

Filter: location/country = Luxembourg AND title contains an internship keyword
(intern, internship, trainee, praktikum, stage) AND no excluded keyword
(alternance, apprenti, working student, thesis, CDI).
"""

import json
import re
import sys
import urllib.robotparser
from urllib.parse import urlsplit

import requests
from internship_filter import keep_internship  # noqa: E402

CAREERS_HOST = "https://careers.deutsche-boerse.com"
CAREERS_SEARCH = CAREERS_HOST + "/search?career_level=Students&location=Luxembourg"
API_HOST = "https://api.my-job-shop.com"
KEY_URL = API_HOST + "/api/offer/v1/search/api-key"
SEARCH_URL = API_HOST + "/api/typesense/multi_search"
TENANT_ID = "deutsche-boerse"
VANITY_FILTER = "backoffice_vanity:deutsche-boerse-en"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) internship-watch/1.0"
TIMEOUT = (5, 20)  # (connect, read) seconds
PER_PAGE = 100
MAX_PAGES = 20

LU_RE = re.compile(
    r"luxembourg|kirchberg|munsbach|leudelange|belval|esch-sur-alzette|strassen|"
    r"bertrange|howald|senningerberg|findel|windhof|bettembourg|gasperich|contern|"
    r"mamer|capellen",
    re.IGNORECASE,
)
FR_RE = re.compile(r"\bfrance\b|\bparis\b|la d[ée]fense|courbevoie|puteaux|neuilly|lyon|marseille|lille|bordeaux|toulouse|nantes|strasbourg", re.IGNORECASE)


def _robots_allows(base: str, url: str) -> bool:
    """Return True if robots.txt of `base` allows `url` for our user agent.

    A missing robots.txt (non-200) means no restriction, per RFC 9309.
    """
    rp = urllib.robotparser.RobotFileParser()
    try:
        r = requests.get(base + "/robots.txt", headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    except requests.RequestException as exc:  # cannot verify -> do not fetch, mais vraie erreur reseau
        raise RuntimeError(f"Deutsche Boerse: robots.txt injoignable ({base}): {exc}") from exc
    if r.status_code >= 500:
        return False  # robots.txt indisponible: on ne devine pas (RFC 9309)
    if r.status_code != 200:
        return True
    if "text/html" in r.headers.get("Content-Type", ""):
        return True  # HTML error page served instead of robots.txt
    rp.parse(r.text.splitlines())
    return rp.can_fetch(USER_AGENT, url)


def _get_search_key(session: requests.Session) -> str:
    r = session.get(
        KEY_URL,
        params={"filter": VANITY_FILTER},
        headers={"Accept": "application/json", "X-Tenant-Id": TENANT_ID},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    try:
        key = r.json().get("key")
    except (ValueError, AttributeError) as exc:
        raise RuntimeError(f"Deutsche Boerse: reponse cle illisible ({exc!r})") from exc
    if not isinstance(key, str) or not key:
        raise RuntimeError("search key missing in response")
    return key


def _search_all(session: requests.Session, key: str) -> list[dict]:
    docs: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        body = {
            "searches": [
                {
                    "collection": "offers",
                    "q": "*",
                    "per_page": PER_PAGE,
                    "page": page,
                    "exclude_fields": "description,expectation,introduction,about,offering,"
                    "contact_text,additional,benefits,title_embed",
                }
            ]
        }
        r = session.post(
            SEARCH_URL,
            params={"x-typesense-api-key": key},
            data=json.dumps(body),
            headers={"Content-Type": "text/plain", "Accept": "application/json"},
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        try:
            res = r.json()["results"][0]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Deutsche Boerse: reponse typesense illisible ({exc!r})") from exc
        if "error" in res:
            raise RuntimeError(f"typesense: {res.get('error')}")
        hits = [h["document"] for h in res.get("hits", [])]
        docs.extend(hits)
        if not hits or len(docs) >= res.get("found", 0):
            break
    else:
        if len(docs) < res.get("found", 0):
            raise RuntimeError(f"Deutsche Boerse: MAX_PAGES={MAX_PAGES} epuise ({len(docs)} docs < found={res.get('found')})")
    return docs


def _is_luxembourg(doc: dict) -> bool:
    locs = doc.get("location") or []
    countries = doc.get("country") or []
    return any(  # LU + FR (filtre métier FR : banks_scanner)
        LU_RE.search(str(x)) or str(x).strip().upper() in ("LU", "LUX", "FR", "FRA") or FR_RE.search(str(x))
        for x in list(locs) + list(countries)
    )


def _is_internship(doc: dict) -> bool:
    title = str(doc.get("title") or "")
    return keep_internship(title)


def fetch_deutscheboerse() -> list[dict]:
    """Return Luxembourg internship offers as {"id","title","location","url"}."""
    if not _robots_allows(CAREERS_HOST, CAREERS_SEARCH):
        raise RuntimeError("BLOQUE robots.txt (careers)")
    if not _robots_allows(API_HOST, SEARCH_URL):
        raise RuntimeError("BLOQUE robots.txt (api)")

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    key = _get_search_key(session)
    docs = _search_all(session, key)
    if not docs:
        raise RuntimeError("index 'offers' vide (structure/cle changee ?)")

    out: list[dict] = []
    seen: set[str] = set()
    for d in docs:
        if not (_is_luxembourg(d) and _is_internship(d)):
            continue
        oid = str(d.get("external_id") or d.get("id") or "")
        if not oid or oid in seen or not d.get("url"):
            continue
        seen.add(oid)
        loc = d.get("location") or []
        out.append(
            {
                "id": oid,
                "title": str(d.get("title") or "").strip(),
                "location": ", ".join(str(x) for x in loc),
                "url": str(d.get("url") or ""),
            }
        )
    return out


if __name__ == "__main__":
    try:
        items = fetch_deutscheboerse()
    except Exception as exc:  # noqa: BLE001 - report any failure plainly
        print(f"ERREUR: {exc}")
        sys.exit(1)
    print(f"Stages Luxembourg: {len(items)}")
    for it in items[:3]:
        print(f"- {it['title']} | {it['url']}")
