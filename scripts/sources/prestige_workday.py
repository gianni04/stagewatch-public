"""Vague Prestige 2026-12 : Workday (lecteur générique ats_workday, recherche « Paris »). Module classé « Workday » (hôtes myworkdayjobs.com ci-dessous) :
limiteur sériel de http_util. robots.txt : kearney.wd504 et freshfields.wd3 n'interdisent pas /wday/cxs/. Lectures réelles du 2026-12-17 :
Kearney (site external) : 2 stages à Paris ; Freshfields (site FBD_101) : 9 stages à Paris (les stages hors finance sont filtrés par scope)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.ats_workday import fetch_workday  # noqa: E402


def fetch_kearney() -> list[dict]:
    return fetch_workday("kearney.wd504.myworkdayjobs.com", "kearney", ["external"], "Kearney Paris", "Paris")


def fetch_freshfields() -> list[dict]:
    return fetch_workday("freshfields.wd3.myworkdayjobs.com", "freshfields", ["FBD_101"], "Freshfields Paris", "Paris")


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    for fn in (fetch_kearney, fetch_freshfields):
        print(fn.__name__, [(j["title"], j["location"]) for j in fn()], flush=True)
