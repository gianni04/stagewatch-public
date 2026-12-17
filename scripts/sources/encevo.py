"""Encevo / Creos / Enovos (jobs.encevo.eu, SAP SuccessFactors jobs2web).

Source : /sitemap.xml (autorise par robots.txt ; /applybutton/, /talentcommunity/, /services/, /preapply/ non utilises).
URL : /<Encevo|Enovos|Creos>/job/<Lieu>-<titre>[-Appr|-Ausb|-Befr|-CDD|-Fixe]/<id>/. Le suffixe final marque une variante
(contrat/langue) de la MEME offre republiee sous plusieurs ids : on le retire, puis on deduplique sur (titre normalise,
lieu) en gardant l'id le plus petit parmi les variantes SANS suffixe (sinon le plus petit tout court), donc stable.
Les offres dont seules des variantes suffixees existent sont gardees (le titre dit bien « Internship »/« Stage »).
Encevo est luxembourgeois : lieu LU par defaut (communes rares : Wiltzermuhle, Schlindermanderscheid), sauf ville
etrangere explicite (scope._FOREIGN) ou francaise (scope.is_france). Leve si le sitemap change de format.
"""
import html
import re
from urllib.parse import unquote

import requests

import scope
from internship_filter import keep_internship  # noqa: E402

BASE = "https://jobs.encevo.eu"
SITEMAP = BASE + "/sitemap.xml"
TIMEOUT = (10, 30)
LOC = re.compile(r"<loc>(.*?)</loc>")
JOB = re.compile(r"^" + re.escape(BASE) + r"/(?:Encevo|Enovos|Creos)/job/([^/]+)/(\d+)/?$")
SUFFIX = re.compile(r"-(?:Appr|Ausb|Befr|CDD|Fixe)$", re.I)
PLACE = re.compile(r"^(Esch-sur-Alzette|Mondorf-les-Bains)-", re.I)  # communes composees ; sinon 1er mot du slug


def _is_lu(place: str) -> bool:
    return scope.is_luxembourg(place) or not (scope._FOREIGN.search(scope._norm(place)) or scope.is_france(place))


def fetch_encevo() -> list:
    r = requests.get(SITEMAP, timeout=TIMEOUT)
    r.raise_for_status()
    urls = [html.unescape(u) for u in LOC.findall(r.text)]
    jobs = [(m, u) for u in urls if (m := JOB.match(u))]
    if not jobs:
        raise RuntimeError("Encevo: aucune URL /<Societe>/job/<lieu-titre>/<id>/ dans le sitemap (structure changee ?)")
    best = {}  # (titre normalise, lieu) -> (variante suffixee ?, id, offre)
    for m, u in jobs:
        slug = unquote(m.group(1))
        suffixed = bool(SUFFIX.search(slug))
        slug = SUFFIX.sub("", slug)
        pm = PLACE.match(slug)
        place, title = (pm.group(1), slug[pm.end():]) if pm else slug.partition("-")[::2]
        if not title or not keep_internship(title) or not _is_lu(place):
            continue
        key = (scope._norm(title), scope._norm(place))
        cand = (suffixed, int(m.group(2)), {"id": m.group(2), "title": title.replace("-", " "), "location": place, "url": u})
        if key not in best or cand[:2] < best[key][:2]:
            best[key] = cand
    return [c[2] for c in best.values()]


if __name__ == "__main__":
    import http_util
    http_util.install()
    for j in fetch_encevo():
        print(j)
