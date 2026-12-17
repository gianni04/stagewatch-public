"""Ashby : API publique api.ashbyhq.com/posting-api/job-board/<tableau> (documentée pour les sites carrières ; robots.txt de l'hôte : 401, aucune restriction publiée).

La réponse contient les descriptions complètes (~1,3 Mo pour Satispay) : une seule requête par passage."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import get, json_of, lu_or_fr, stages  # noqa: E402

API = "https://api.ashbyhq.com/posting-api/job-board/{board}"


def list_ashby(board: str, entity: str) -> list[dict]:
    data = json_of(get(API.format(board=board), f"Ashby {board}"), f"Ashby {board}")
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise RuntimeError(f"Ashby {board}: schéma inattendu (clé jobs absente)")
    out = []
    for j in data["jobs"]:
        try:
            title, url, jid, loc = j["title"], j["jobUrl"], j["id"], j["location"] or ""
        except (KeyError, TypeError) as exc:
            raise RuntimeError(f"Ashby {board}: offre sans title/jobUrl/id/location") from exc
        if j.get("isListed") is False:
            continue
        alts = [s.get("location", "") for s in j.get("secondaryLocations") or [] if isinstance(s, dict)]
        country = ((j.get("address") or {}).get("postalAddress") or {}).get("addressCountry") or ""
        place = next((x for x in [loc, *alts] if x and lu_or_fr(x)), None)
        if place is None and country and lu_or_fr("", country):
            place = country
        if place is not None:
            out.append({"id": str(jid), "title": title.strip(), "location": place, "url": url, "entity": entity})
    return out


def fetch_ashby(board: str, entity: str) -> list[dict]:
    return stages(list_ashby(board, entity))


def fetch_satispay() -> list[dict]:
    return fetch_ashby("satispay", "Satispay Europe")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(fetch_satispay())
