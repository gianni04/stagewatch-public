"""Pages carrières HTML de deux employeurs luxembourgeois (vague 2, hors banques) : Bonn Steichen & Partners (BSP) et OneLife.

Les deux sites sont des Drupal standard : robots.txt n'interdit que /core/, /profiles/, /admin/, /user/... (pas /lu/careers ni /en/join-us).
Toutes les offres sont par nature luxembourgeoises (cabinet et assureur de Luxembourg) ; le filtre de stage est la règle commune.
Les parseurs lèvent si la page n'a plus ni offre ni message « aucune offre » (jamais de liste vide sur changement de structure)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, stages  # noqa: E402

BSP_PAGE = "https://www.bsp.lu/lu/careers"
BSP_RE = re.compile(r'<a href="(/lu/careers/our-vacant-positions/(?P<slug>[^"/]+))"[^>]*>\s*<h3[^>]*>(?P<title>.*?)</h3>', re.S)
ONELIFE_PAGE = "https://www.onelife.com/en/join-us"
ONELIFE_RE = re.compile(r'"url":\s*"(https://www\.onelife\.com/en/join-us/(?P<slug>[^"/]+))"')
ONELIFE_EMPTY = "Current career opportunities with OneLife"


def parse_bsp(text: str) -> list[dict]:
    jobs = [{"id": m.group("slug"), "title": clean(m.group("title")), "location": "Luxembourg", "country": "LU",
             "url": "https://www.bsp.lu" + m.group(1), "entity": "Bonn Steichen & Partners Luxembourg"} for m in BSP_RE.finditer(text)]
    if not jobs and "our-vacant-positions" not in text:
        raise RuntimeError("BSP: ni offre ni section « our-vacant-positions » (structure changée ?)")
    return jobs


def parse_onelife(text: str) -> list[dict]:
    """Offres = liste JSON-LD ItemList de la page ; titre lu dans la page détail (une requête par offre, 1 à 5 offres)."""
    if ONELIFE_EMPTY not in text:
        raise RuntimeError("OneLife: section « Current career opportunities » absente (structure changée ?)")
    return [{"id": m.group("slug"), "url": m.group(1)} for m in ONELIFE_RE.finditer(text)]


def list_bsp() -> list[dict]:
    return parse_bsp(get(BSP_PAGE, "BSP carrières").text)


def list_onelife() -> list[dict]:
    out = []
    for j in parse_onelife(get(ONELIFE_PAGE, "OneLife carrières").text):
        page = get(j["url"], f"OneLife {j['id']}").text
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S)
        title = clean(h1.group(1)) if h1 else ""
        if not title:
            raise RuntimeError(f"OneLife {j['id']}: titre introuvable (structure changée ?)")
        out.append({**j, "title": title, "location": "Luxembourg", "country": "LU", "entity": "OneLife"})
    return out


def fetch_bsp() -> list[dict]:
    return stages(list_bsp())


def fetch_onelife() -> list[dict]:
    return stages(list_onelife())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for fn in (fetch_bsp, fetch_onelife):
        print(fn.__name__, fn())
