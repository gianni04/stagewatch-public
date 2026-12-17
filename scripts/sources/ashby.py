"""Sites carrières Ashby : API publique de tableau d'offres https://api.ashbyhq.com/posting-api/job-board/<board> (un appel).

Satispay Europe (board « satispay », entité luxembourgeoise) : 84 offres le 2026-12-15, 16 à Luxembourg, 0 stage LU
(1 stage à Milan) : source en veille, comme tous les sites sans stage ouvert. robots.txt de api.ashbyhq.com : aucune
restriction sur ce chemin (contrôlé par http_util). Pas d'anti-robot. Id = uuid Ashby (stable). Réponse ~1,2 Mo.
"""
import requests

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from internship_filter import keep_internship  # noqa: E402
from scope import is_luxembourg  # noqa: E402

TIMEOUT = (10, 60)


def _locations(j: dict) -> list[str]:
    sec = [s if isinstance(s, str) else (s or {}).get("location", "") for s in j.get("secondaryLocations") or []]
    return [x for x in [j.get("location") or ""] + sec if x]


def parse_board(payload, entity: str) -> list[dict]:
    """Stages localisés à Luxembourg. Lève si la structure a changé."""
    if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
        raise RuntimeError(f"{entity}: réponse Ashby sans liste « jobs » (structure changée ?)")
    out = []
    for j in payload["jobs"]:
        if not (isinstance(j, dict) and j.get("id") and j.get("title") is not None and j.get("jobUrl")):
            raise RuntimeError(f"{entity}: offre Ashby sans id/title/jobUrl (structure changée ?)")
        lieux = _locations(j)
        loc = next((x for x in lieux if is_luxembourg(x)), None)
        if loc and j.get("isListed", True) and keep_internship(j["title"]):
            out.append({"id": str(j["id"]), "title": j["title"].strip(), "location": loc, "url": j["jobUrl"], "entity": entity})
    return out


def fetch_ashby(board: str, entity: str) -> list[dict]:
    r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{board}", timeout=TIMEOUT)
    r.raise_for_status()
    try:
        payload = r.json()
    except ValueError as e:
        raise RuntimeError(f"{entity}: réponse Ashby non JSON (structure changée ?)") from e
    return parse_board(payload, entity)


def fetch_satispay() -> list[dict]:
    return fetch_ashby("satispay", "Satispay Europe")


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    for job in fetch_satispay():
        print(job)
