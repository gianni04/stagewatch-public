"""Workable : API publique des sites carrières apply.workable.com/api/v3/accounts/<compte>/jobs (POST, robots.txt de l'hôte : aucune interdiction)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import get, json_of, lu_or_fr, pause, stages  # noqa: E402

API = "https://apply.workable.com/api/v3/accounts/{account}/jobs"
MAX_PAGES = 10


def list_workable(account: str, entity: str) -> list[dict]:
    body = {"query": "", "location": [], "department": [], "worktype": [], "remote": []}
    out, seen = [], set()
    for page in range(MAX_PAGES):
        data = json_of(get(API.format(account=account), f"Workable {account}", json_body=body), f"Workable {account}")
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise RuntimeError(f"Workable {account}: schéma inattendu (clé results absente)")
        for j in data["results"]:
            try:
                code, title, loc = j["shortcode"], j["title"], j.get("location") or {}
            except (KeyError, TypeError) as exc:
                raise RuntimeError(f"Workable {account}: offre sans shortcode/title") from exc
            place = ", ".join(x for x in (loc.get("city"), loc.get("country")) if x)
            if code not in seen and lu_or_fr(place, loc.get("countryCode") or ""):
                seen.add(code)
                out.append({"id": code, "title": title.strip(), "location": place, "country": loc.get("countryCode") or "",
                            "url": f"https://apply.workable.com/{account}/j/{code}/", "entity": entity})
        token = data.get("nextPage")
        if not token:
            return out
        body = {**body, "token": token}
        pause()
    raise RuntimeError(f"Workable {account}: pagination non terminée après {MAX_PAGES} pages")


def fetch_workable(account: str, entity: str) -> list[dict]:
    return stages(list_workable(account, entity))


def fetch_eurobank() -> list[dict]:
    return fetch_workable("eurobank", "Eurobank Private Bank Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(fetch_eurobank())
