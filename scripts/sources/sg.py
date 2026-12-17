"""Société Générale Luxembourg + France : API de recherche du site carrière."""
import re

import requests


SG_MAX_OFFERS = 500


def _sg_location(geo: str) -> str:
    """geo = "PAYS;Pays;nums;nums;REGION;Région;nums;nums;..." : noms (champ 2 de chaque bloc de 4), sans doublon."""
    segs = geo.split(";")
    names = [segs[i] for i in range(1, len(segs), 4) if segs[i].strip()]
    return ", ".join(dict.fromkeys(names)) or "Luxembourg"


def fetch_sg():
    """Société Générale Luxembourg : API de recherche du site carrière (token anonyme du front)."""
    import banks_scanner  # import local : banks_scanner importe les sources
    site = "https://careers.societegenerale.com"
    s = requests.Session()
    home = s.get(site + "/", headers=banks_scanner.UA, timeout=30)
    home.raise_for_status()
    m = re.search(r'"csrfToken":"([0-9a-f]+)"', home.text)
    if not m:
        raise RuntimeError("SG : csrfToken introuvable sur la page d'accueil (site modifié ?)")
    tr = s.get(site + "/sg-careers-offers/get-token", timeout=30,
               headers={**banks_scanner.UA, "X-Requested-With": "XMLHttpRequest", "X-CSRF-Token": m.group(1)})
    tr.raise_for_status()
    try:
        token = tr.json().get("token")
    except (ValueError, AttributeError):
        token = None
    if not token:
        raise RuntimeError("SG : token anonyme introuvable dans /sg-careers-offers/get-token (site modifié ?)")
    api = "https://api.socgen.com/business-support/it-for-it-support/cognitive-service-knowledge/api/v1/search-profile"
    jobs, skip = [], 0
    while True:
        body = {"profile": "ces_profile_sgcareers", "lang": "fr", "responseType": "SearchResult",
                "query": {"advanced": [{"type": "simple", "name": "sourcestr6", "op": "eq", "value": "job"},
                                       {"type": "multi", "name": "sourcecsv1", "op": "eq", "values": ["LUX_A01", "LUX", "FRA"]},  # "FRA" = France (racine hiérarchie pays)
                                       {"type": "multi", "name": "sourcestr8", "op": "eq", "values": ["INTERNSHIP"]}],
                          "skipCount": 100, "skipFrom": skip, "sort": "sourcedatetime1.desc"}}
        r = requests.post(api, json=body, headers={**banks_scanner.UA, "Authorization": "Bearer " + token}, timeout=60)
        r.raise_for_status()
        d = r.json()
        docs = d["Result"]["Docs"]
        skip += len(docs)
        # contrat INTERNSHIP filtré côté serveur : on force un mot-clé stage pour passer is_internship()
        jobs += [{"id": x["sourcestr4"], "title": x["title"] if banks_scanner.is_internship(x["title"]) else f"Stage - {x['title']}",
                  "location": _sg_location(x["geo"]), "url": x["url1"]}
                 for x in docs]
        if not docs and skip < d["TotalCount"]:
            raise RuntimeError(f"SG : page vide après {skip} offres sur {d['TotalCount']} annoncées")
        if skip >= d["TotalCount"]:
            return jobs
        if skip >= SG_MAX_OFFERS:  # plafond France+LU (≈224 stages au 09/11/2026) atteint, liste incomplète : erreur
            raise RuntimeError(f"SG : plafond SG_MAX_OFFERS={SG_MAX_OFFERS} atteint ({skip} lues sur {d['TotalCount']})")
