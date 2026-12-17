"""POST Luxembourg (careers.postgroup.lu, SAP SuccessFactors jobs2web).

Source : /sitemap.xml (autorise par robots.txt ; /applybutton/, /talentcommunity/, /services/, /preapply/ non utilises).
Chaque URL est /job/<Lieu>-<titre>/<id>/ : titre et lieu lus dans le slug (une seule requete). Filtre a mot entier
(« International » ne matche pas « intern »). POST est une entreprise luxembourgeoise : lieu LU par defaut, sauf ville
etrangere explicite (scope._FOREIGN) ou francaise (scope.is_france). Leve si le sitemap change de format.
"""
import html
import re
from urllib.parse import unquote

import requests

import scope
from internship_filter import keep_internship  # noqa: E402

BASE = "https://careers.postgroup.lu"
SITEMAP = BASE + "/sitemap.xml"
TIMEOUT = (10, 30)
LOC = re.compile(r"<loc>(.*?)</loc>")
JOB = re.compile(r"^" + re.escape(BASE) + r"/job/([^/]+)/(\d+)/?$")


def _is_lu(place: str) -> bool:
    return scope.is_luxembourg(place) or not (scope._FOREIGN.search(scope._norm(place)) or scope.is_france(place))


def fetch_post() -> list:
    r = requests.get(SITEMAP, timeout=TIMEOUT)
    r.raise_for_status()
    urls = [html.unescape(u) for u in LOC.findall(r.text)]
    jobs = [(m, u) for u in urls if (m := JOB.match(u))]
    if not jobs:
        raise RuntimeError("POST: aucune URL /job/<lieu-titre>/<id>/ dans le sitemap (structure changee ?)")
    out = []
    for m, u in jobs:
        place, _, title = unquote(m.group(1), errors="replace").partition("-")
        if title and keep_internship(title) and _is_lu(place):
            out.append({"id": m.group(2), "title": title.replace("-", " "), "location": place, "url": u})
    return out


if __name__ == "__main__":
    import http_util
    http_util.install()
    for j in fetch_post():
        print(j)
