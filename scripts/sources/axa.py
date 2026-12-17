"""AXA Luxembourg : stages au Luxembourg via le board Skeeled intégré (iframe) à axa.lu/fr/a-propos/jobs.

Contexte (2026-10-29) : careers.axa.com (Jibe) n'a AUCUNE offre Luxembourg (facette country : pas de « Luxembourg »,
filtre country=Luxembourg -> totalCount 0 ; 1646 offres mondiales). AXA IM appartient à BNP Paribas AM. Les offres AXA
Luxembourg sont sur app.skeeled.com/board/692ee5cd145be54415a26513 (page Nuxt rendue côté serveur, offres dans __NUXT_DATA__).

robots.txt vérifiés le 2026-10-29 :
- app.skeeled.com/robots.txt : « User-agent: * / Disallow: » (vide = tout autorisé).
- careers.axa.com/robots.txt : « Allow: / », « crawl-delay: 5 » (non utilisé ici).
- axa.lu/robots.txt : /board n'est pas sur cet hôte ; la page /fr/a-propos/jobs n'est pas interdite (non appelée par le module).

Requêtes par passage : 1 (GET du board). Toutes les offres du board sont Luxembourg (address.country == "LU").
"""
import json
import re

import requests
from internship_filter import is_internship, not_internship  # noqa: E402

BOARD = "https://app.skeeled.com/board/692ee5cd145be54415a26513"
UA = {"User-Agent": "Mozilla/5.0 (compatible; StageWatch/1.0; veille de stages etudiants Luxembourg; respecte robots.txt)"}
NUXT = re.compile(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.S)


def _resolve(d, i, seen=0):
    v = d[i]
    if isinstance(v, list):
        if v and v[0] in ("Reactive", "ShallowReactive", "Set", "Ref", "ShallowRef"):
            return _resolve(d, v[1]) if len(v) > 1 and isinstance(v[1], int) else None
        return [_resolve(d, x) for x in v]
    if isinstance(v, dict):
        return {k: _resolve(d, x) for k, x in v.items()}
    return v


def fetch_axa() -> list:
    r = requests.get(BOARD, headers=UA, timeout=25)
    if r.status_code != 200:
        raise RuntimeError(f"AXA Luxembourg (Skeeled): HTTP {r.status_code}")
    m = NUXT.search(r.text)
    if not m:
        raise RuntimeError("AXA Luxembourg: __NUXT_DATA__ absent (structure changée ?)")
    try:
        d = json.loads(m.group(1))
    except ValueError as exc:
        raise RuntimeError("AXA Luxembourg: __NUXT_DATA__ JSON invalide (structure changée ?)") from exc
    # le noeud pinia (dernier dict racine) contient board.offers ; on le retrouve par sa clé
    root = d[0] if isinstance(d[0], dict) else None
    try:
        pinia_idx = next(i for i, v in enumerate(d) if isinstance(v, dict) and "board" in v and len(v) == 1)
        offers = _resolve(d, pinia_idx)["board"]["offers"]
    except (StopIteration, KeyError, TypeError, IndexError):
        raise RuntimeError("AXA Luxembourg: offres introuvables dans le payload (structure changée ?)")
    if not offers:
        raise RuntimeError("AXA Luxembourg: 0 offre au total (structure changée ?)")
    if not isinstance(offers, list):
        raise RuntimeError("AXA Luxembourg: offers n'est pas une liste (structure changée ?)")
    out = []
    no_id = 0
    for o in offers:
        if not isinstance(o, dict) or not o.get("_id"):
            no_id += 1  # offre sans _id : ignorée, comptée
            continue
        info = o.get("information") or {}
        titles = info.get("title") or {}
        title = next(iter(titles.values()), "") if isinstance(titles, dict) else ""
        title = title.strip() if isinstance(title, str) else ""
        addr = info.get("address") or {}
        types = (info.get("contract") or {}).get("employmentTypes") or []
        if addr.get("country") != "LU" or not title:
            continue
        if ("internship" in types or is_internship(title)) and not not_internship(title):  # types : champ contrat du site
            url = (o.get("url") or {}).get("canonical", BOARD)
            out.append({"id": o["_id"], "title": title, "location": addr.get("city") or "Luxembourg", "url": url})
    if no_id == len(offers):
        raise RuntimeError(f"AXA Luxembourg: aucune des {no_id} offres n'a d'_id (structure changée ?)")
    return out


if __name__ == "__main__":
    for j in fetch_axa():
        print(j)
