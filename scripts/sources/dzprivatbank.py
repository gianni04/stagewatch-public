"""DZ PRIVATBANK (Strassen) : stages Luxembourg (jobs.dz-privatbank.com, SAP SuccessFactors jobs2web).

Source : /sitemap.xml (autorise par robots.txt ; /applybutton/, /talentcommunity/, /services/, /preapply/ non utilises).
Chaque URL est /job/<Ort>-<titre>/<id>/ : lieu et titre se lisent dans le slug (une seule requete, aucune fiche ouverte).
Garde : regle centrale internship_filter.keep_internship (Praktikum, Pflichtpraktikum, Intern, Stage, Stagiaire...) ;
« PraktikantWerkstudent » est ecarte par la regle centrale (Werkstudent), comme en aval depuis toujours.
Exclut : Werkstudent seul, Duales Studium, Ausbildung, programmes « Trainee ». Leve si le sitemap change de format.
"""
import html
import re
from urllib.parse import unquote

import requests

import scope
from internship_filter import keep_internship  # noqa: E402

BASE = "https://jobs.dz-privatbank.com"
SITEMAP = BASE + "/sitemap.xml"
TIMEOUT = (10, 30)
LOC = re.compile(r"<loc>(.*?)</loc>")
JOB = re.compile(r"^" + re.escape(BASE) + r"/job/([^/]+)/(\d+)/?$")


def fetch_dzprivatbank() -> list:
    r = requests.get(SITEMAP, timeout=TIMEOUT)
    r.raise_for_status()
    urls = [html.unescape(u) for u in LOC.findall(r.text)]
    jobs = [(m, u) for u in urls if (m := JOB.match(u))]
    if not jobs:
        raise RuntimeError("DZ Privatbank: aucune URL /job/<lieu-titre>/<id>/ dans le sitemap (structure changee ?)")
    out = []
    for m, u in jobs:
        place, _, title = unquote(m.group(1)).partition("-")
        if not title or not scope.is_luxembourg(place):
            continue  # la France / l'Allemagne sont ecartees ici (Francfort : hors perimetre)
        if keep_internship(title) and not title.lower().startswith("trainee"):  # propre a DZ : « Trainee » = programme, pas un stage
            out.append({"id": m.group(2), "title": title.replace("-", " "), "location": place, "url": u})
    return out


if __name__ == "__main__":
    import http_util
    http_util.install()
    for j in fetch_dzprivatbank():
        print(j)
