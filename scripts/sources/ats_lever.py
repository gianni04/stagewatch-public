"""Lever : API publique api[.eu].lever.co/v0/postings/<société>?mode=json (robots.txt des deux hôtes : « Allow: / », Crawl-delay 1).

Lecteur générique (hôte API + société + entité). Le lieu LU est lu sur country / categories.location / allLocations."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import get, json_of, lu_or_fr, stages  # noqa: E402

API = "https://{host}/v0/postings/{company}"


def list_lever(host: str, company: str, entity: str) -> list[dict]:
    """Toutes les offres LU/FR du tableau (sans filtre de titre). Lève sur schéma inattendu."""
    what = f"Lever {company}"
    data = json_of(get(API.format(host=host, company=company), what, params={"mode": "json"}), what)
    if not isinstance(data, list):
        raise RuntimeError(f"{what}: schéma inattendu (liste attendue)")
    out, seen = [], set()
    for j in data:
        try:
            jid, title, url, cat = j["id"], j["text"], j["hostedUrl"], j.get("categories") or {}
        except (KeyError, TypeError, AttributeError) as exc:
            raise RuntimeError(f"{what}: offre sans id/text/hostedUrl") from exc
        places = [p for p in [cat.get("location"), *(cat.get("allLocations") or [])] if p]
        country = j.get("country") or ""
        hit = next((p for p in places if lu_or_fr(p, country)), None)
        if hit is None and not places and lu_or_fr("", country):
            hit = country
        if hit is not None and jid not in seen:
            seen.add(jid)
            out.append({"id": str(jid), "title": title.strip(), "location": hit, "country": country, "url": url, "entity": entity})
    return out


def fetch_lever(host: str, company: str, entity: str) -> list[dict]:
    return stages(list_lever(host, company, entity))


def fetch_seb() -> list[dict]:
    return fetch_lever("api.eu.lever.co", "seb", "SEB Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(list_lever("api.eu.lever.co", "seb", "SEB Luxembourg"))
    print(fetch_seb())
