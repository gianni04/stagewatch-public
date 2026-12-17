"""Breezy HR : flux JSON public <société>.breezy.hr/json (liste des offres publiées, sans authentification).

Lecteur générique (compte + entité). Le lieu LU est lu sur chaque entrée de `locations` (une offre peut avoir plusieurs lieux) ;
LU et FR gardés côté code. Le contrôle robots.txt est imposé globalement par http_util.install(). Lève sur schéma inattendu."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import get, json_of, lu_or_fr, stages  # noqa: E402

API = "https://{account}.breezy.hr/json"


def list_breezy(account: str, entity: str) -> list[dict]:
    """Toutes les offres LU/FR publiées (sans filtre de titre)."""
    what = f"Breezy {account}"
    data = json_of(get(API.format(account=account), what), what)
    if not isinstance(data, list):
        raise RuntimeError(f"{what}: schéma inattendu (liste attendue)")
    out, seen = [], set()
    for j in data:
        try:
            jid, title, url = j["id"], j["name"], j["url"]
        except (KeyError, TypeError) as exc:
            raise RuntimeError(f"{what}: offre sans id/name/url") from exc
        places = [p for p in (j.get("locations") or [j.get("location")]) if isinstance(p, dict)]
        hit = next((p for p in places if lu_or_fr(p.get("name") or p.get("city") or "", (p.get("country") or {}).get("id") or "")), None)
        if hit is not None and jid not in seen:
            seen.add(jid)
            out.append({"id": str(jid), "title": title.strip(), "location": hit.get("name") or hit.get("city") or "", "url": url, "entity": entity})
    return out


def fetch_breezy(account: str, entity: str) -> list[dict]:
    return stages(list_breezy(account, entity))


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    print([(j["title"], j["location"]) for j in list_breezy("cronoseuropa", "Cronos Europa Luxembourg")])
