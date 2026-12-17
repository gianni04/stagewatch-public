"""Greenhouse : API publique boards-api.greenhouse.io/v1/boards/<jeton>/jobs (robots.txt de l'hôte : seul /embed/ interdit).

Lecteur générique (jeton + entité) ; fonctions par entreprise en bas. LU et FR gardés côté code (scope.in_scope tranche ensuite)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import get, json_of, lu_or_fr, stages  # noqa: E402

API = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"


def list_greenhouse(token: str, entity: str) -> list[dict]:
    """Toutes les offres LU/FR du tableau (sans filtre de titre). [] seulement si le tableau n'en a aucune."""
    data = json_of(get(API.format(token=token), f"Greenhouse {token}"), f"Greenhouse {token}")
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise RuntimeError(f"Greenhouse {token}: schéma inattendu (clé jobs absente)")
    out = []
    for j in data["jobs"]:
        try:
            loc, title, url, jid = j["location"]["name"], j["title"], j["absolute_url"], j["id"]
        except (KeyError, TypeError) as exc:
            raise RuntimeError(f"Greenhouse {token}: offre sans location/title/absolute_url/id") from exc
        if lu_or_fr(loc or ""):
            out.append({"id": str(jid), "title": title.strip(), "location": loc, "url": url, "entity": entity})
    return out


def fetch_greenhouse(token: str, entity: str) -> list[dict]:
    return stages(list_greenhouse(token, entity))


def fetch_permira() -> list[dict]:
    return fetch_greenhouse("permiraexternalprivate", "Permira")


def fetch_eqt() -> list[dict]:
    return fetch_greenhouse("eqtpartners", "EQT")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for fn in (fetch_permira, fetch_eqt):
        print(fn.__name__, fn())
