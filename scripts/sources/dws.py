"""DWS Luxembourg : stages publies sur dws-earlycareers.groupgti.com (Webflow / Group GTI).

Source : /sitemap.xml (1 requete). Chaque offre est /roles/<slug> ; le lieu se lit a la fin du slug
(« ---luxembourg »). Les fiches ne sont pas ouvertes (le slug suffit ; certaines pages peuvent etre expirees).
Leve si le sitemap n'a plus de /roles/ (structure changee).
"""
import html
import re
from urllib.parse import unquote

import requests

import scope
from internship_filter import keep_internship  # noqa: E402

BASE = "https://www.dws-earlycareers.groupgti.com"
SITEMAP = BASE + "/sitemap.xml"
TIMEOUT = (10, 30)
LOC = re.compile(r"<loc>(.*?)</loc>")
ROLE = re.compile(r"^" + re.escape(BASE) + r"/roles/([^/?#]+)/?$")
NOT_STAGE = re.compile(r"graduate[- ]p[- ]a[- ]c[- ]e[- ]program|graduate[- ]programme?|working[- ]student", re.I)


def _title(slug: str) -> str:
    parts = [x.replace("-", " ").strip().title() for x in slug.split("---")[:-1]]  # sans le lieu final
    return " - ".join(parts)


def fetch_dws() -> list:
    r = requests.get(SITEMAP, timeout=TIMEOUT)
    r.raise_for_status()
    urls = [html.unescape(u).strip() for u in LOC.findall(r.text)]
    roles = [(m, u) for u in urls if (m := ROLE.match(u))]
    if not roles:
        raise RuntimeError("DWS: aucune URL /roles/<slug> dans le sitemap (structure changee ?)")
    out = []
    for m, u in roles:
        slug = unquote(m.group(1))
        base, _, place = slug.rpartition("---")
        if not base:
            continue
        if not (place.lower() == "luxembourg" or scope.is_luxembourg(place.replace("-", " "))):
            continue
        if keep_internship(base.replace("-", " ")):
            out.append({"id": slug, "title": _title(slug), "location": place.replace("-", " ").title(), "url": u})
    return out


if __name__ == "__main__":
    import http_util
    http_util.install()
    for j in fetch_dws():
        print(j)
