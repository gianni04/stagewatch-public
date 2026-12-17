"""Waystone Luxembourg : BambooHR (waystone.bamboohr.com/careers/list, JSON public, 1 requete).

Leve si result/totalCount absents ou si len(result) != totalCount. 0 stage est legitime.
"""

import requests

import scope
from internship_filter import keep_internship  # noqa: E402

BASE = "https://waystone.bamboohr.com/careers"
TIMEOUT = (10, 30)


def fetch_waystone() -> list:
    r = requests.get(BASE + "/list", headers={"Accept": "application/json"}, timeout=TIMEOUT)
    r.raise_for_status()
    try:
        data = r.json()
        jobs, total = data["result"], data["meta"]["totalCount"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Waystone: schema JSON inattendu (result/meta.totalCount absents)") from exc
    if not isinstance(jobs, list) or not isinstance(total, int) or len(jobs) != total:
        raise RuntimeError(f"Waystone: result invalide ou nombre d'offres != totalCount={total}")
    if not all(isinstance(j, dict) and "id" in j and "jobOpeningName" in j for j in jobs):
        raise RuntimeError("Waystone: offres sans id/jobOpeningName (champ renomme ?)")
    out = []
    for j in jobs:
        loc = j.get("location") or {}
        city = loc.get("city") or ""
        if not (loc.get("state") == "Luxembourg" or scope.is_luxembourg(city)):
            continue
        title = (j["jobOpeningName"] or "").strip()
        if keep_internship(title):
            out.append({"id": str(j["id"]), "title": title, "location": city or "Luxembourg",
                        "url": f"{BASE}/{j['id']}"})
    return out


if __name__ == "__main__":
    import http_util
    http_util.install()
    for j in fetch_waystone():
        print(j)
