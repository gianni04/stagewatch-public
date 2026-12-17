"""Sites carrières propulsés par Pinpoint (pinpointhq) : flux JSON public <site>/postings.json (un seul appel, toutes les offres).

Ogier (careers.ogier.com) : 37 offres le 2026-12-15 dont 3 à Luxembourg, 1 stage (« Legal Trainee - Funds »).
robots.txt de careers.ogier.com (2026-12-15) : Disallow /mydata, /admin, /companies et quelques /postings/<uuid> précis ;
/postings.json n'est pas concerné. Pas de défi anti-robot. Id = id Pinpoint de l'offre (stable).
Champs : data[] = {id, title, url, location{name, city}, employment_type_text...}. Structure sans « data » -> lève ([] = 0 offre réelle).
"""
import requests

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from internship_filter import keep_internship  # noqa: E402
from scope import is_luxembourg  # noqa: E402

TIMEOUT = (10, 30)


def parse_postings(payload, entity: str, base: str) -> list[dict]:
    """Offres LU dont le titre est un stage. Lève si la structure a changé."""
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise RuntimeError(f"{entity}: postings.json sans liste « data » (structure changée ?)")
    out = []
    for p in payload["data"]:
        if not (isinstance(p, dict) and p.get("id") and p.get("title") is not None and isinstance(p.get("location"), dict)):
            raise RuntimeError(f"{entity}: offre Pinpoint sans id/title/location (structure changée ?)")
        loc = ", ".join(x for x in (p["location"].get("city"), p["location"].get("name")) if x)
        if not (is_luxembourg(loc) and keep_internship(p["title"])):
            continue
        url = p.get("url") or base + (p.get("path") or "")
        out.append({"id": str(p["id"]), "title": p["title"].strip(), "location": loc, "url": url, "entity": entity})
    return out


def fetch_pinpoint(base: str, entity: str) -> list[dict]:
    r = requests.get(base + "/postings.json", timeout=TIMEOUT)
    r.raise_for_status()
    try:
        payload = r.json()
    except ValueError as e:
        raise RuntimeError(f"{entity}: postings.json n'est pas du JSON (structure changée ?)") from e
    return parse_postings(payload, entity, base)


def fetch_ogier() -> list[dict]:
    return fetch_pinpoint("https://careers.ogier.com", "Ogier")


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    for job in fetch_ogier():
        print(job)
