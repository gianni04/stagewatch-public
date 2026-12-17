"""SES (Betzdorf) : stages Luxembourg (careers.ses.com, SAP SuccessFactors jobs2web).

Source : /sitemap.xml (autorise par robots.txt ; /services/, /search n'est pas utilise). Chaque URL est
/job/<Lieu>-<titre>/<id>/ : lieu et titre se lisent dans le slug (une seule requete). La recherche ?q=intern est floue
(elle matche les descriptions) : non utilisee. Leve si le sitemap n'a plus le format attendu.
"""
import html
import re
from urllib.parse import unquote

import requests

import scope
from internship_filter import keep_internship  # noqa: E402

BASE = "https://careers.ses.com"
SITEMAP = BASE + "/sitemap.xml"
TIMEOUT = (10, 30)
LOC = re.compile(r"<loc>(.*?)</loc>")
JOB = re.compile(r"^" + re.escape(BASE) + r"/job/([^/]+)/(\d+)/?$")


def _is_lu(place: str) -> bool:
    # repli explicite : scope.is_luxembourg ne connait pas Betzdorf (siege de SES) -> a ajouter a scope.py
    return place.lower() == "betzdorf" or scope.is_luxembourg(place)


def fetch_ses() -> list:
    r = requests.get(SITEMAP, timeout=TIMEOUT)
    r.raise_for_status()
    urls = [html.unescape(u) for u in LOC.findall(r.text)]
    jobs = [(m, u) for u in urls if (m := JOB.match(u))]
    if not jobs:
        raise RuntimeError("SES: aucune URL /job/<lieu-titre>/<id>/ dans le sitemap (structure changee ?)")
    out, n_lu = [], 0
    for m, u in jobs:
        slug = unquote(m.group(1))
        place, _, title = slug.partition("-")
        if not _is_lu(place):
            continue
        n_lu += 1
        if keep_internship(title):
            out.append({"id": m.group(2), "title": title.replace("-", " "),
                        "location": place, "url": u})
    if n_lu == 0:
        raise RuntimeError("SES: aucune offre Betzdorf/Luxembourg dans le sitemap (format du slug change ?)")
    return out


if __name__ == "__main__":
    import http_util
    http_util.install()
    for j in fetch_ses():
        print(j)
