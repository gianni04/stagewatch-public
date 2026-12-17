"""Portails carrières Avature : flux RSS public <portail>/SearchJobs/feed/ filtré par pays (facette numérique).

Baker McKenzie (careers.bakermckenzie.com), portail « opportunities » : facette pays 887, Luxembourg = 9179
(valeur lue dans le formulaire de recherche le 2026-12-15). Le flux est plafonné à 20 offres : s'il en renvoie 20, le filtre
pays est ignoré (facette changée) et la source lève. LU le 2026-12-15 : 2 offres, dont 1 stage
(« Legal Traineeship Opportunities - Spontaneous Application »).
robots.txt (2026-12-15) : seules des règles /…/<module>/*qtvc= (onboarding, agency, docusign...) ; /opportunities/SearchJobs/feed/
n'est pas visé. Pas d'anti-robot. Id = numéro final du lien JobDetail (stable). Le flux ne donne pas le lieu : celui du filtre.
"""
import re
import xml.etree.ElementTree as ET

import requests

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from internship_filter import keep_internship  # noqa: E402

TIMEOUT = (10, 30)
FEED_CAP = 20
ID_RE = re.compile(r"/(\d+)/?$")


def parse_feed(xml_text: str, entity: str, location: str) -> list[dict]:
    """Stages du flux RSS. Lève si ce n'est pas un RSS ou si le plafond est atteint (filtre pays ignoré)."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        raise RuntimeError(f"{entity}: flux Avature illisible (structure changée ?)") from e
    chan = root.find("channel")
    if root.tag != "rss" or chan is None:
        raise RuntimeError(f"{entity}: flux Avature sans <channel> (structure changée ?)")
    items = chan.findall("item")
    if len(items) >= FEED_CAP:
        raise RuntimeError(f"{entity}: {len(items)} offres = plafond du flux, filtre pays ignoré ? (structure changée ?)")
    out = []
    for it in items:
        title, link = (it.findtext("title") or "").strip(), (it.findtext("link") or "").strip()
        m = ID_RE.search(link)
        if not (title and m):
            raise RuntimeError(f"{entity}: item Avature sans titre ou lien JobDetail/<id> (structure changée ?)")
        if keep_internship(title):
            out.append({"id": m.group(1), "title": title, "location": location, "url": link, "entity": entity})
    return out


def fetch_avature(feed_url: str, entity: str, location: str) -> list[dict]:
    r = requests.get(feed_url, timeout=TIMEOUT)
    r.raise_for_status()
    return parse_feed(r.text, entity, location)


def fetch_bakermckenzie() -> list[dict]:
    return fetch_avature("https://careers.bakermckenzie.com/en_US/opportunities/SearchJobs/feed/"
                         "?887=9179&listFilterMode=1&jobRecordsPerPage=100", "Baker McKenzie", "Luxembourg")


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    for job in fetch_bakermckenzie():
        print(job)
