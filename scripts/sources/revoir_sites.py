"""Sites propres lus lors de la revue des catalogues (2026-12) : IEE (Bissen/Echternach), liste HTML serveur iee-sensing.com/iee-jobs/.

robots.txt iee-sensing.com : aucune règle visant /iee-jobs/ (revérifié le 15/12/2026). Chaque ligne porte son lieu ; seuls les lieux LU sont gardés,
puis les titres de stage (règle unique internship_filter). Lève si la liste est présente sans offre lisible."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, stages  # noqa: E402
from scope import is_luxembourg  # noqa: E402

IEE_URL = "https://iee-sensing.com/iee-jobs/"
ITEM_RE = re.compile(r'<li class="jobs__item">\s*<a href="(?P<url>[^"]+)"[^>]*>.*?<h1 class="jobs_item__title">(?P<title>.*?)</h1>'
                     r'.*?<p class="jobs_item__location">(?P<loc>.*?)</p>', re.S)


def parse_iee(text: str) -> list[dict]:
    """Offres (tous lieux) de la liste ; lève si des lignes existent sans être lisibles ou si la liste est absente."""
    if 'class="jobs__listing"' not in text:
        raise RuntimeError("IEE: liste d'offres absente (structure changée ?)")
    rows = text.count('<li class="jobs__item">')
    jobs = [{"id": m.group("url").rstrip("/").rsplit("/", 1)[-1], "title": clean(m.group("title")), "location": clean(m.group("loc")),
             "url": m.group("url"), "entity": "IEE Luxembourg"} for m in ITEM_RE.finditer(text)]
    if len(jobs) != rows:
        raise RuntimeError(f"IEE: {rows} lignes mais {len(jobs)} lues (structure changée ?)")
    return jobs


def list_iee() -> list[dict]:
    return [j for j in parse_iee(get(IEE_URL, "IEE").text) if is_luxembourg(j["location"])]


def fetch_iee() -> list[dict]:
    return stages(list_iee())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print([(j["title"], j["location"]) for j in list_iee()], fetch_iee())
