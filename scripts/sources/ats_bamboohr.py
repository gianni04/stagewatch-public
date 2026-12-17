"""BambooHR : API publique https://<compte>.bamboohr.com/careers/list (JSON ; robots.txt de blueorchard.bamboohr.com : « Disallow: » vide, aucune restriction).

Lecteur générique (compte + entité). Lieu lu sur location.city/state et atsLocation.country ; LU et FR gardés côté code (scope tranche ensuite)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import get, json_of, lu_or_fr, stages  # noqa: E402

API = "https://{account}.bamboohr.com/careers/list"
JOB = "https://{account}.bamboohr.com/careers/{id}"


def parse_bamboohr(data, account: str, entity: str) -> list[dict]:
    """Offres LU/FR d'une réponse /careers/list (sans filtre de titre). Lève sur schéma inattendu."""
    what = f"BambooHR {account}"
    if not isinstance(data, dict) or not isinstance(data.get("result"), list):
        raise RuntimeError(f"{what}: schéma inattendu (clé result absente)")
    total = (data.get("meta") or {}).get("totalCount")
    if isinstance(total, int) and total != len(data["result"]):
        raise RuntimeError(f"{what}: {len(data['result'])} offres lues sur {total} annoncées (liste tronquée ?)")
    out, seen = [], set()
    for j in data["result"]:
        try:
            jid, title = j["id"], j["jobOpeningName"]
        except (KeyError, TypeError) as exc:
            raise RuntimeError(f"{what}: offre sans id/jobOpeningName") from exc
        loc = j.get("location") or {}
        ats = j.get("atsLocation") or {}
        place = ", ".join(p for p in (loc.get("city"), loc.get("state")) if p)
        if str(jid) not in seen and lu_or_fr(place, ats.get("country") or ""):
            seen.add(str(jid))
            out.append({"id": str(jid), "title": title.strip(), "location": place, "url": JOB.format(account=account, id=jid), "entity": entity})
    return out


def list_bamboohr(account: str, entity: str) -> list[dict]:
    what = f"BambooHR {account}"
    return parse_bamboohr(json_of(get(API.format(account=account), what), what), account, entity)


def fetch_bamboohr(account: str, entity: str) -> list[dict]:
    return stages(list_bamboohr(account, entity))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(list_bamboohr("blueorchard", "BlueOrchard"))
