"""Stibbe Luxembourg : liste statique des vacances https://www.stibbe.com/careers/luxembourg/vacancies (Drupal, une requête).

Le 2026-12-15 : 1 offre, « Internship Luxembourg » (id = chemin /careers/luxembourg/vacancies/internship-luxembourg), plus un
formulaire de candidature spontanée (pas une offre). Offre durable : la source sert à signaler une NOUVELLE offre de stage.
robots.txt : « User-agent: * / Allow: / » (les interdictions visent des robots d'IA nommés). Pas d'anti-robot.
Lève si le bloc view-vacancy-overview a disparu ; [] si le bloc est là et vide.
"""
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from internship_filter import keep_internship  # noqa: E402

URL = "https://www.stibbe.com/careers/luxembourg/vacancies"
TIMEOUT = (10, 30)


def parse_page(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    view = soup.select_one(".view-vacancy-overview")
    if view is None:
        raise RuntimeError("Stibbe: bloc .view-vacancy-overview absent (structure changée ?)")
    out = []
    for row in view.select(".views-row"):
        a, h = row.select_one("a[href]"), row.select_one("h2")
        if not (a and h):
            raise RuntimeError("Stibbe: ligne de vacance sans lien ou titre (structure changée ?)")
        title = h.get_text(" ", strip=True)
        if keep_internship(title):
            out.append({"id": a["href"].split("?")[0].rstrip("/"), "title": title, "location": "Luxembourg",
                        "url": urljoin(URL, a["href"]), "entity": "Stibbe"})
    return out


def fetch_stibbe() -> list[dict]:
    r = requests.get(URL, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = "utf-8"
    return parse_page(r.text)


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    for job in fetch_stibbe():
        print(job)
