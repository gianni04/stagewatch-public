"""Stages Blue Book de la Commission européenne (Eurostat, Office des publications et autres DG à Luxembourg compris).

Page calendrier https://traineeships.ec.europa.eu/about/calendar-sessions_en : une colonne par session (« MARCH 2027 »,
« OCTOBER 2027 ») avec « Applications From <date> To <date> ». Une source = une session annoncée, id « bluebook-AAAA-MM » : alerte
quand une NOUVELLE session apparaît au calendrier (premier passage = base silencieuse). Lieu affiché « Luxembourg / Bruxelles »
(le stage a lieu à Bruxelles ou Luxembourg selon l'affectation) pour passer le périmètre.
robots.txt (2026-12-15) : seuls /core/, /profiles/, /admin/, /search/, /user/... interdits. Pas d'anti-robot. Une requête.
Lève si aucune session / fenêtre n'est trouvée ou si leur nombre diffère (structure changée ?).
"""
import re

import requests
from bs4 import BeautifulSoup

URL = "https://traineeships.ec.europa.eu/about/calendar-sessions_en"
TIMEOUT = (10, 30)
SESSION_RE = re.compile(r"\b(MARCH|OCTOBER)\s+(\d{4})\b")  # majuscules : les lignes « Traineeship 1 March 2027 » ne comptent pas
WINDOW_RE = re.compile(r"Applications\s+From\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4})\s*,.*?\bTo\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4})", re.S)
MONTH = {"MARCH": "03", "OCTOBER": "10"}


def parse_calendar(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    for x in soup(["script", "style"]):
        x.extract()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    sessions, windows = SESSION_RE.findall(text), WINDOW_RE.findall(text)
    if not sessions or len(sessions) != len(windows):
        raise RuntimeError(f"Blue Book: {len(sessions)} session(s) pour {len(windows)} fenêtre(s) de candidature (structure changée ?)")
    out = []
    for (month, year), (start, end) in zip(sessions, windows):
        out.append({"id": f"bluebook-{year}-{MONTH[month]}",
                    "title": f"Blue Book (Commission européenne) : stage / traineeship, session {month.capitalize()} {year} "
                             f"(candidatures du {start} au {end})",
                    "location": "Luxembourg / Bruxelles", "url": URL, "entity": "Commission européenne (Blue Book)"})
    return out


def fetch_bluebook() -> list[dict]:
    r = requests.get(URL, timeout=TIMEOUT)
    r.raise_for_status()
    r.encoding = "utf-8"
    return parse_calendar(r.text)


if __name__ == "__main__":
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    for job in fetch_bluebook():
        print(job)
