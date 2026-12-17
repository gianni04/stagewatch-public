"""Teamtailor : page publique <compte>.teamtailor.com/jobs (HTML serveur, liste ul#jobs_list_container).

robots.txt de l'hôte (keplercheuvreux) : Disallow seulement /app/, /messages/, /messenger/, /facebook/tab/, /jobs/internal/ ;
/jobs n'est pas visé. Une ligne = <li> avec le lien /jobs/<id>-<slug>, le titre et, dans la ligne grise, « Société · Lieu · Mode ».
Le compteur « N jobs » doit égaler le nombre de lignes lues (sinon on lève : pagination « show more » ou structure changée)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, lu_or_fr, stages  # noqa: E402

COUNT_RE = re.compile(r"(\d+)\s+jobs?\b")
ROW_RE = re.compile(r'<li class="w-full">(.*?)</li>', re.S)
LINK_RE = re.compile(r'<a [^>]*href="(?P<url>https://[^"]+/jobs/(?P<id>\d+)-[^"]*)"[^>]*>(?P<title>.*?)</a>', re.S)
META_RE = re.compile(r"<span>([^<]*)</span>")


def parse_teamtailor(text: str, entity: str) -> list[dict]:
    """Offres LU/FR de la page. Lève si le compteur ou les lignes sont absents ou incohérents."""
    if 'id="jobs_list_container"' not in text:
        if re.search(r"\b0\s+jobs?\b|no open positions", text, re.I):
            return []
        raise RuntimeError(f"Teamtailor {entity}: liste jobs_list_container absente (structure changée ?)")
    count = COUNT_RE.search(text)
    rows = ROW_RE.findall(text[text.find('id="jobs_list_container"'):])
    if not count or len(rows) != int(count.group(1)):
        raise RuntimeError(f"Teamtailor {entity}: {len(rows)} lignes lues sur {count.group(1) if count else '?'} annoncées")
    out = []
    for r in rows:
        link = LINK_RE.search(r)
        if not link:
            raise RuntimeError(f"Teamtailor {entity}: ligne sans lien /jobs/<id> (structure changée ?)")
        spans = [clean(s) for s in META_RE.findall(r) if clean(s) and clean(s) != "·"]
        loc = ", ".join(spans[1:2]) or ""  # [0] = département/société, [1] = lieu
        title = clean(link.group("title"))
        if lu_or_fr(loc) or lu_or_fr(title):
            out.append({"id": link.group("id"), "title": title, "location": loc or title, "url": link.group("url"), "entity": entity})
    return out


def list_teamtailor(account: str, entity: str) -> list[dict]:
    return parse_teamtailor(get(f"https://{account}.teamtailor.com/jobs", f"Teamtailor {account}").text, entity)


def fetch_teamtailor(account: str, entity: str) -> list[dict]:
    return stages(list_teamtailor(account, entity))


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    print([(j["title"], j["location"]) for j in list_teamtailor("keplercheuvreux", "Kepler Cheuvreux")])
