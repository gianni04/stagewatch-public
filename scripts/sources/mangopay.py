"""Veille stages Mangopay (Luxembourg) via le flux RSS Teamtailor https://mangopay.teamtailor.com/jobs.rss.

robots.txt (lu le 2026-11-13) : memes regles que Trustmoore (/app/ /messages/ /jobs/internal/ interdits) ; /jobs.rss autorise.
Parseur partage avec trustmoore.py. Lieu = champs tt:location, pas la description. Requetes par passage : 1.
"""

from __future__ import annotations

import os
import sys

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from trustmoore import TIMEOUT, USER_AGENT, parse_teamtailor_rss  # noqa: E402

URL = "https://mangopay.teamtailor.com/jobs.rss"


def fetch_mangopay() -> list[dict]:
    r = requests.get(URL, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    r.raise_for_status()
    return parse_teamtailor_rss(r.content, "mangopay", "Mangopay")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_mangopay():
        print(job)
