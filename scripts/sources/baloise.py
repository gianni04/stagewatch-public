"""Baloise Luxembourg : stages via Avature (careers.baloise.com/en_US/careers/SearchJobs/Luxembourg), HTML serveur.

robots.txt (lu le 2026-11-12) : Allow /careers et /*/careers ; seul /*/careers/*qtvc= est interdit (jamais utilise ici).
La recherche « Luxembourg » ramene aussi des offres belges (Namur/Liege) et le lieu n'est pas dans la liste : on lit la
fiche JobDetail?jobId=<id> des seules offres dont le titre est un stage (plafond MAX_DETAILS). Liste : 6 par page
(jobOffset), ~17 resultats ; 1 s de pause entre requetes.
"""
from __future__ import annotations

import html
import os
import re
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

NAME = "Baloise Luxembourg"
BASE = "https://careers.baloise.com/en_US/careers"
SEARCH = BASE + "/SearchJobs/Luxembourg"
DETAIL = BASE + "/JobDetail"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
MAX_PAGES = 10
MAX_DETAILS = 25
TOTAL = re.compile(r'aria-label="([\d,]+)\s+results?"')
JOB = re.compile(r'href="https://careers\.baloise\.com/en_US/careers/JobDetail\?jobId=(\d+)[^"]*"[^>]*>\s*([^<]+?)\s*</a>', re.S)
LOC = re.compile(
    r'article__content__view__field__label">\s*Location\s*</div>\s*'
    r'<div class="article__content__view__field__value">\s*([^<]+?)\s*</div>', re.S)


def _get(url, **kw):
    return requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT, **kw)


def fetch_baloise() -> list[dict]:
    jobs: dict[str, str] = {}
    offset, total, pages = 0, None, 0
    while pages < MAX_PAGES:
        r = _get(SEARCH, params={"jobOffset": offset} if offset else None)
        if r.status_code != 200:
            raise RuntimeError(f"{NAME}: HTTP {r.status_code} (offset={offset})")
        if total is None:
            m = TOTAL.search(r.text)
            if not m:
                raise RuntimeError(f"{NAME}: compteur de resultats introuvable (structure changee ?)")
            total = int(m.group(1).replace(",", ""))
        found = JOB.findall(r.text)
        if not found:
            if offset < total:
                raise RuntimeError(f"{NAME}: page vide a offset={offset} alors que total={total}")
            break
        for jid, title in found:
            jobs.setdefault(jid, html.unescape(title).strip())
        offset += len({f[0] for f in found})
        pages += 1
        if offset >= total:
            break
        time.sleep(1)
    else:
        raise RuntimeError(f"{NAME}: MAX_PAGES={MAX_PAGES} atteint")
    if not jobs:
        raise RuntimeError(f"{NAME}: 0 offre au total (structure changee ?)")
    cands = [(j, t) for j, t in jobs.items() if keep_internship(t)][:MAX_DETAILS]
    out, errors = [], []
    for jid, title in cands:
        time.sleep(1)
        try:
            d = _get(DETAIL, params={"jobId": jid})
            if d.status_code != 200:
                raise RuntimeError(f"HTTP {d.status_code}")
            loc = LOC.search(d.text)
            if not loc:
                raise RuntimeError("lieu introuvable (structure changee ?)")
        except (RuntimeError, requests.RequestException) as exc:
            errors.append(f"{jid}: {exc}")
            continue
        location = html.unescape(loc.group(1)).strip()
        if is_luxembourg(location):
            out.append({"id": jid, "title": title, "location": location, "url": f"{DETAIL}?jobId={jid}"})
    if cands and len(errors) == len(cands):
        raise RuntimeError(f"{NAME}: toutes les fiches ont echoue ({errors[0]})")
    return out


if __name__ == "__main__":
    for j in fetch_baloise():
        print(j)
