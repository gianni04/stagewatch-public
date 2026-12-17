"""Veille stages Utmost (ex-Lombard International, Findel) via BambooHR.

GET utmost.bamboohr.com/careers/list (JSON public utilise par la page carriere).
robots.txt de utmost.bamboohr.com n'interdit pas /careers. 1 requete par passage.
"""

from __future__ import annotations

import re
import sys

import requests
from internship_filter import keep_internship  # noqa: E402

BASE = "https://utmost.bamboohr.com/careers"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
LU = re.compile(r"Luxembourg|Kirchberg|Munsbach|Leudelange|Belval|\bEsch\b|Strassen|Bertrange|Howald|Senningerberg|Findel|Windhof|Bettembourg|Gasperich|Contern|Mamer|Capellen|\bLUX?\b", re.I)


def fetch_utmost() -> list[dict]:
    r = requests.get(BASE + "/list", headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                     timeout=TIMEOUT)
    r.raise_for_status()
    try:
        data = r.json()
        jobs = data["result"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Utmost: schéma JSON inattendu (result absent)") from exc
    if not isinstance(jobs, list):
        raise RuntimeError("Utmost: schéma JSON inattendu (result n'est pas une liste)")
    meta_total = (data.get("meta") or {}).get("totalCount")
    if isinstance(meta_total, int) and meta_total != len(jobs):
        raise RuntimeError(f"Utmost: {len(jobs)} offres reçues pour totalCount={meta_total}")
    if not jobs:  # structure correcte (cle result = liste) : 0 offre ouverte est legitime
        return []
    if not any(isinstance(j.get("location"), dict) and any(j["location"].values()) for j in jobs):
        raise RuntimeError("Utmost: aucun lieu dans les offres (champ renommé ?)")
    out = []
    for j in jobs:
        loc = j.get("location") or {}
        where = " ".join(str(v) for v in loc.values() if v)
        if LU.search(where):
            title = (j.get("jobOpeningName") or "").strip()
            if keep_internship(title):
                out.append({"id": str(j["id"]), "title": title, "location": loc.get("city") or "Luxembourg",
                            "url": f"{BASE}/{j['id']}"})
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_utmost():
        print(job)
