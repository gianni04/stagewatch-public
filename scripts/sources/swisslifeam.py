"""Swiss Life Asset Managers Luxembourg : jobs.swisslife-am.com (HTML serveur, ~50 offres sur une page).

1 requete GET /. Cartes <a class="job" href=".../offene-stellen/<slug>/<uuid>"> avec <h2>titre</h2> et
<span>... Ville, Land</span>. Leve si aucune carte a.job n'est lue (structure changee).
"""
import re

import requests
from bs4 import BeautifulSoup

import scope
from internship_filter import keep_internship  # noqa: E402

URL = "https://jobs.swisslife-am.com/"
TIMEOUT = (10, 30)
UUID = re.compile(r"/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/?(?:[?#].*)?$", re.I)


def fetch_swisslifeam() -> list:
    r = requests.get(URL, timeout=TIMEOUT)
    r.raise_for_status()
    cards = BeautifulSoup(r.text, "html.parser").select("a.job")
    if not cards:
        raise RuntimeError("Swiss Life AM: aucune carte a.job (structure changee ?)")
    out, parsed = [], 0
    for a in cards:
        m = UUID.search(a.get("href") or "")
        h2, span = a.find("h2"), a.find("span")
        if not (m and h2):
            continue
        parsed += 1
        title = h2.get_text(" ", strip=True)
        loc = span.get_text(" ", strip=True) if span else ""
        if scope.is_luxembourg(loc) and keep_internship(title):
            href = a["href"]
            url = href if href.startswith("http") else URL.rstrip("/") + "/" + href.lstrip("/")
            out.append({"id": m.group(1), "title": title, "location": loc, "url": url})
    if not parsed:
        raise RuntimeError("Swiss Life AM: cartes sans uuid/titre (structure changee ?)")
    return out


if __name__ == "__main__":
    import http_util
    http_util.install()
    for j in fetch_swisslifeam():
        print(j)
