"""HSBC Luxembourg : stages publiés sur le portail carrière HSBC (Eightfold, portal.careers.hsbc.com).

robots.txt (portal.careers.hsbc.com) : Disallow: / mais Allow: /api/apply et Allow: /careers. La règle
la plus longue gagne (RFC 9309) : /api/apply/v2/jobs est donc autorisé. mycareer.hsbc.com (Avature) n'est
pas utilisé : son flux ne donne pas la localisation. Aucun login, aucun contournement, 1 s de pause entre
requêtes, 1 à 5 requêtes par passage (10 offres par page).
"""
import re
import time

import requests
from internship_filter import keep_internship  # noqa: E402

BASE = "https://portal.careers.hsbc.com"
API = BASE + "/api/apply/v2/jobs"
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
    "Accept": "application/json",
}
PAGE, MAX_PAGES = 10, 5
LU = re.compile(r"Letzebuerg|Luxembourg|Kirchberg|Munsbach|Leudelange|Belval|\bEsch\b|Strassen|Bertrange|Howald|Senningerberg|Findel|Windhof|Bettembourg|Gasperich|Contern|Mamer|Capellen|\bLUX?\b", re.I)


def _get(start: int, location: str = "Luxembourg") -> dict:
    r = requests.get(
        API,
        params={"domain": "hsbc.com", "location": location, "start": start, "num": PAGE},
        headers=UA,
        timeout=20,
    )
    if r.status_code != 200:
        raise RuntimeError(f"HSBC: HTTP {r.status_code} sur l'API Eightfold")
    try:
        data = r.json()
    except ValueError as exc:
        raise RuntimeError("HSBC: réponse Eightfold non JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("positions"), list) or not isinstance(data.get("count"), int):
        raise RuntimeError("HSBC: structure JSON changée (positions/count absents)")
    return data


FR = re.compile(r"\bFrance\b|\bParis\b|La D[ée]fense|Lyon|Marseille|Lille|Bordeaux|Toulouse|Nantes|Strasbourg|Rennes", re.I)


def _collect(location: str, seen: set) -> list:
    jobs, start = [], 0
    for page in range(MAX_PAGES):
        if page:
            time.sleep(1)
        data = _get(start, location)
        items = data["positions"]
        if not items:
            break
        for x in items:
            if x["id"] not in seen:
                seen.add(x["id"])
                jobs.append(x)
        start += len(items)
        if start >= data["count"]:
            break
    else:
        raise RuntimeError(f"HSBC: plafond de {MAX_PAGES * PAGE} offres atteint (count={data['count']})")
    return jobs


def fetch_hsbc() -> list:
    seen: set = set()
    jobs = _collect("Luxembourg", seen)
    time.sleep(1)
    jobs += _collect("France", seen)  # +1 à 4 requêtes (33 offres FR, 10 par page) ; filtre métier FR : banks_scanner
    if not jobs:
        # 0 offre LU est legitime (constate le 2026-12-07 : count=0 pour Luxembourg) ; 0 offre LU ET FR = API cassee
        raise RuntimeError("HSBC: 0 offre Luxembourg et France sur la liste (anomalie ?)")
    if jobs and not any(x.get("location") or x.get("locations") for x in jobs):
        raise RuntimeError("HSBC: aucun lieu dans les offres (champ renommé ?)")
    out = []
    for x in jobs:
        title = (x.get("name") or "").strip()
        loc = x.get("location") or ", ".join(x.get("locations") or [])
        if not (LU.search(loc) or FR.search(loc)) or not keep_internship(title):
            continue
        url = x.get("canonicalPositionUrl") or f"{BASE}/careers/job/{x['id']}"
        out.append({"id": str(x["id"]), "title": title, "location": loc or "Luxembourg", "url": url})
    return out


if __name__ == "__main__":
    for j in fetch_hsbc():
        print(j)
