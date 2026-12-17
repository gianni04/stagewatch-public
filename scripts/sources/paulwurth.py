"""Paul Wurth Luxembourg (SMS group) : stages au Luxembourg via le board Skeeled app.skeeled.com/board/611ba445642b334102014385.

Page Nuxt rendue cote serveur, offres dans __NUXT_DATA__ (meme schema qu'axa.py). robots.txt app.skeeled.com
(lu le 2026-11-12) : « User-agent: * / Disallow: » (vide = tout autorise). 1 requete par passage.
La candidature spontanee (id 5efda82d57a5f30006cc35a3) n'est pas un stage : ecartee par le filtre titre/type.
"""
from __future__ import annotations

import json
import os
import re
import sys

import requests
from internship_filter import is_internship, not_internship  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402

NAME = "Paul Wurth Luxembourg"
BOARD = "https://app.skeeled.com/board/611ba445642b334102014385"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
NUXT = re.compile(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.S)
# candidature spontanee = pas une offre (propre a ce site)
SPONTANEE_RE = re.compile(r"spontan", re.I)


def _resolve(d, i):
    v = d[i]
    if isinstance(v, list):
        if v and v[0] in ("Reactive", "ShallowReactive", "Set", "Ref", "ShallowRef"):
            return _resolve(d, v[1]) if len(v) > 1 and isinstance(v[1], int) else None
        return [_resolve(d, x) for x in v]
    if isinstance(v, dict):
        return {k: _resolve(d, x) for k, x in v.items()}
    return v


def fetch_paulwurth() -> list[dict]:
    r = requests.get(BOARD, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    if r.status_code != 200:
        raise RuntimeError(f"{NAME} (Skeeled): HTTP {r.status_code}")
    m = NUXT.search(r.text)
    if not m:
        raise RuntimeError(f"{NAME}: __NUXT_DATA__ absent (structure changee ?)")
    try:
        d = json.loads(m.group(1))
        pinia_idx = next(i for i, v in enumerate(d) if isinstance(v, dict) and "board" in v and len(v) == 1)
        offers = _resolve(d, pinia_idx)["board"]["offers"]
    except (ValueError, StopIteration, KeyError, TypeError, IndexError):
        raise RuntimeError(f"{NAME}: offres introuvables dans le payload (structure changee ?)")
    if not isinstance(offers, list) or not offers:
        raise RuntimeError(f"{NAME}: liste d'offres vide ou invalide (structure changee ?)")
    out, no_id = [], 0
    for o in offers:
        if not isinstance(o, dict) or not o.get("_id"):
            no_id += 1
            continue
        info = o.get("information") or {}
        titles = info.get("title") or {}
        title = next(iter(titles.values()), "") if isinstance(titles, dict) else ""
        title = title.strip() if isinstance(title, str) else ""
        addr = info.get("address") or {}
        types = (info.get("contract") or {}).get("employmentTypes") or []
        if not title or not (addr.get("country") == "LU" or is_luxembourg(addr.get("city") or "")):
            continue
        if ("internship" in types or is_internship(title)) and not not_internship(title) and not SPONTANEE_RE.search(title):  # types : champ contrat du site
            url = (o.get("url") or {}).get("canonical") or BOARD
            out.append({"id": o["_id"], "title": title, "location": addr.get("city") or "Luxembourg", "url": url})
    if no_id == len(offers):
        raise RuntimeError(f"{NAME}: aucune des {no_id} offres n'a d'_id (structure changee ?)")
    return out


if __name__ == "__main__":
    for j in fetch_paulwurth():
        print(j)
