"""Intervieweb (Zucchetti) : flux JSON public <sous-domaine>.intervieweb.it/annunci.php?d=<domaine>&k=<clé du widget>&format=json_en.

La clé k est celle du widget publié sur la page carrières de l'entreprise (lue sur cette page, non secrète). robots.txt de l'hôte : 404
(aucune restriction). Chaque offre porte nation/ville/lieu ; on ne garde que les lieux LU/FR."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, json_of, lu_or_fr, stages  # noqa: E402

API = "https://{host}/annunci.php"


def list_intervieweb(host: str, domain: str, key: str, entity: str) -> list[dict]:
    what = f"Intervieweb {host}"
    data = json_of(get(API.format(host=host), what, params={"lang": "it", "d": domain, "k": key, "format": "json_en"}), what)
    if not isinstance(data, list):
        raise RuntimeError(f"{what}: schéma inattendu (liste attendue)")
    out, seen = [], set()
    for j in data:
        try:
            jid, title, url = str(j["id"]), j["title"], j["url"]
        except (KeyError, TypeError) as exc:
            raise RuntimeError(f"{what}: offre sans id/title/url") from exc
        place = clean(", ".join(str(j.get(k) or "") for k in ("city", "location", "nation") if j.get(k)))
        if jid not in seen and lu_or_fr(place, str(j.get("nation") or "")):
            seen.add(jid)
            out.append({"id": jid, "title": clean(title), "location": place, "url": url, "entity": entity})
    return out


def fetch_intervieweb(host: str, domain: str, key: str, entity: str) -> list[dict]:
    return stages(list_intervieweb(host, domain, key, entity))


def fetch_mediobanca() -> list[dict]:
    return fetch_intervieweb("mediobanca.intervieweb.it", "mediobanca.com", "5d5fe2bade7b20b3eeff504912a9afa0", "Mediobanca International (Luxembourg)")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(list_intervieweb("mediobanca.intervieweb.it", "mediobanca.com", "5d5fe2bade7b20b3eeff504912a9afa0", "Mediobanca"))
    print(fetch_mediobanca())
