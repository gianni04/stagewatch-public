"""Recruitee : API publique <hôte>/api/offers/ (hôte = <société>.recruitee.com ou domaine personnalisé, ex. apply.finologee.com).

robots.txt (apply.finologee.com, ikpartners.recruitee.com, 15/12/2026) : seul « Disallow: /v/ » ; /api/offers/ n'est pas concerné ; pas d'anti-robot.
Lecteur générique (hôte + entité). Le lieu LU est lu sur country_code / location ; LU et FR gardés côté code (scope tranche ensuite)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import get, json_of, lu_or_fr, stages  # noqa: E402

API = "https://{host}/api/offers/"


def list_recruitee(host: str, entity: str) -> list[dict]:
    """Toutes les offres LU/FR publiées (sans filtre de titre). Lève sur schéma inattendu."""
    what = f"Recruitee {host}"
    data = json_of(get(API.format(host=host), what), what)
    if not isinstance(data, dict) or not isinstance(data.get("offers"), list):
        raise RuntimeError(f"{what}: schéma inattendu (clé offers absente)")
    out, seen = [], set()
    for j in data["offers"]:
        try:
            jid, title, url = j["id"], j["title"], j["careers_url"]
        except (KeyError, TypeError) as exc:
            raise RuntimeError(f"{what}: offre sans id/title/careers_url") from exc
        if j.get("status", "published") != "published" or jid in seen:
            continue
        loc = j.get("location") or j.get("city") or ""
        if lu_or_fr(loc, j.get("country_code") or ""):
            seen.add(jid)
            out.append({"id": str(jid), "title": title.strip(), "location": loc, "url": url, "entity": entity})
    return out


def fetch_recruitee(host: str, entity: str) -> list[dict]:
    return stages(list_recruitee(host, entity))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(list_recruitee("apply.finologee.com", "Finologee"))
