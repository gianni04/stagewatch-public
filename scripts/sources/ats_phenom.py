"""Phenom (sites carrières <site>/<région>/<langue>/search-results) : le HTML serveur embarque le JSON « eagerLoadRefineSearch ».

Kuehne+Nagel (jobs.kuehne-nagel.com) : robots.txt n'interdit que */apply, */jobcart, */chatbot, */iauth, etc. (pas /search-results).
La recherche par mot-clé « Luxembourg » est floue : le pays/lieu de chaque offre est revérifié côté code (scope.is_luxembourg).
Pagination par from=N (10 offres par page) ; le nombre d'offres lues doit égaler totalHits (sinon on lève)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import get, lu_or_fr, pause, stages  # noqa: E402
from scope import is_luxembourg  # noqa: E402

MARK = '"eagerLoadRefineSearch":'
PAGE = 10
MAX_PAGES = 6


def parse_phenom(text: str, what: str) -> tuple[list[dict], int]:
    """(offres brutes de la page, totalHits). Lève si le JSON embarqué est absent ou de forme inattendue."""
    i = text.find(MARK)
    if i < 0:
        raise RuntimeError(f"{what}: JSON eagerLoadRefineSearch absent (structure changée ?)")
    try:
        blob, _ = json.JSONDecoder().raw_decode(text[i + len(MARK):])
        jobs, total = blob["data"]["jobs"], blob["totalHits"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"{what}: JSON eagerLoadRefineSearch illisible") from exc
    if not isinstance(jobs, list) or not isinstance(total, int):
        raise RuntimeError(f"{what}: eagerLoadRefineSearch sans jobs/totalHits")
    return jobs, total


def list_phenom(base: str, path: str, entity: str, keywords: str = "Luxembourg") -> list[dict]:
    """Offres luxembourgeoises (sans filtre de titre). `base` = https://hôte, `path` = /global/en (préfixe région/langue).
    `keywords` autre que « Luxembourg » (ex. « Paris ») : recherche floue idem, mais LU et FR gardées côté code (scope tranche ensuite)."""
    what, out, raw, total = f"Phenom {entity}", {}, 0, None
    for page in range(MAX_PAGES):
        text = get(f"{base}{path}/search-results", what, params={"keywords": keywords, "from": page * PAGE}).text
        jobs, total = parse_phenom(text, what)
        for j in jobs:
            try:
                jid, title = str(j["jobId"]), j["title"].strip()
            except (KeyError, TypeError, AttributeError) as exc:
                raise RuntimeError(f"{what}: offre sans jobId/title") from exc
            loc = j.get("location") or ", ".join(x for x in (j.get("city"), j.get("country")) if x)
            if (is_luxembourg(loc, j.get("country") or "") if keywords == "Luxembourg" else lu_or_fr(loc, j.get("country") or "")):
                out.setdefault(jid, {"id": jid, "title": title, "location": loc, "url": f"{base}{path}/job/{jid}", "entity": entity})
        raw += len(jobs)
        if not jobs or raw >= total:
            if raw != total:
                raise RuntimeError(f"{what}: {raw} offres lues sur {total} annoncées")
            return list(out.values())
        pause()
    raise RuntimeError(f"{what}: pagination non terminée après {MAX_PAGES} pages")


def fetch_phenom(base: str, path: str, entity: str, keywords: str = "Luxembourg") -> list[dict]:
    return stages(list_phenom(base, path, entity, keywords))


def fetch_kuehnenagel() -> list[dict]:
    return fetch_phenom("https://jobs.kuehne-nagel.com", "/global/en", "Kuehne+Nagel Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(fetch_kuehnenagel())
