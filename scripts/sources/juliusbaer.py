"""Veille stages Julius Baer (Luxembourg) via l'API CXS Workday (juliusbaer.wd3.myworkdayjobs.com).

robots.txt lu le 2026-10-29 sur juliusbaer.wd3.myworkdayjobs.com : groupe `User-agent: *`, liste d'Allow
(/External/, /Internships/, ...), seul `Disallow: /refreshFacet/`. Le endpoint /wday/cxs/ n'est pas interdit ;
le code relit pourtant robots.txt a chaque passage (RFC 9309 : 4xx = libre, 5xx/injoignable = on s'abstient,
plus longue regle gagne, Allow a egalite). www.juliusbaer.com/en/careers n'a pas de liste d'offres (renvoi vers Workday).
Requetes par passage : 1 (robots) + 2 sondes (sites External, Internships) + 1 liste LU = 4 (max ~6).
Le site Internships n'a aucune offre LU a ce jour (facette Location_Country sans Luxembourg) ; le site External en a.
"""
from __future__ import annotations

import re
import sys
import time
from urllib.parse import urlsplit

import requests
from internship_filter import keep_internship  # noqa: E402

HOST = "juliusbaer.wd3.myworkdayjobs.com"
TENANT = "juliusbaer"
SITES = ("External", "Internships")
USER_AGENT = ("Mozilla/5.0 (compatible; StageWatch/1.0; veille de stages etudiants Luxembourg; "
              "respecte robots.txt)")
TIMEOUT = (10, 30)
PAGE_SIZE = 20
MAX_PAGES = 5
PAUSE = 1.0



def _check_robots(session: requests.Session, path: str) -> None:
    try:
        resp = session.get(f"https://{HOST}/robots.txt", timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"JuliusBaer: robots.txt injoignable: {exc}") from exc
    if 400 <= resp.status_code < 500:
        return
    if resp.status_code != 200:
        raise RuntimeError(f"JuliusBaer: robots.txt HTTP {resp.status_code}, on s'abstient")
    rules, in_star = [], False
    for raw in resp.text.splitlines():
        field, _, value = raw.split("#", 1)[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            in_star = value == "*"
        elif in_star and field in ("allow", "disallow") and value:
            rules.append((field == "allow", value))
    hits = [(len(p), allow) for allow, p in rules
            if re.match(re.escape(p.rstrip("$")).replace(r"\*", ".*") + ("$" if p.endswith("$") else ""), path)]
    if hits and not max(hits)[1]:
        raise RuntimeError(f"JuliusBaer: robots.txt interdit {path}")


def _post(session: requests.Session, site: str, applied: dict, offset: int, limit: int) -> dict:
    url = f"https://{HOST}/wday/cxs/{TENANT}/{site}/jobs"
    try:
        r = session.post(url, json={"appliedFacets": applied, "limit": limit, "offset": offset,
                                    "searchText": ""}, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"JuliusBaer {site}: requete echouee: {exc}") from exc
    if r.status_code != 200:
        raise RuntimeError(f"JuliusBaer {site}: HTTP {r.status_code}")
    try:
        data = r.json()
    except ValueError as exc:
        raise RuntimeError(f"JuliusBaer {site}: reponse non JSON") from exc
    if not isinstance(data.get("jobPostings"), list) or not isinstance(data.get("total"), int):
        raise RuntimeError(f"JuliusBaer {site}: schema Workday inattendu")
    return data


def _lu_facet(data: dict, site: str) -> str | None:
    facets = [f for f in data.get("facets") or [] if f.get("facetParameter") == "Location_Country"]
    if not facets:
        raise RuntimeError(f"JuliusBaer {site}: facette Location_Country absente (structure changee ?)")
    for value in facets[0].get("values") or []:
        if value.get("descriptor") == "Luxembourg" and isinstance(value.get("id"), str):
            return value["id"]
    return None  # aucune offre LU sur ce site : normal


def _is_stage(title: str) -> bool:
    return keep_internship(title)


def fetch_juliusbaer() -> list[dict]:
    """Stages Luxembourg (intern/internship/stage...) sur les sites Workday External et Internships."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    offers: dict[str, dict] = {}
    try:
        _check_robots(session, f"/wday/cxs/{TENANT}/{SITES[0]}/jobs")
        total_global = 0
        for site in SITES:
            probe = _post(session, site, {}, 0, 1)
            total_global += probe["total"]
            lu_id = _lu_facet(probe, site)
            time.sleep(PAUSE)
            if not lu_id:
                if site == SITES[0]:  # le site External a toujours des offres LU : facette disparue = structure changee
                    raise RuntimeError(f"JuliusBaer {site}: facette Luxembourg absente (structure changee ?)")
                continue
            offset, total = 0, None
            for _ in range(MAX_PAGES):
                data = _post(session, site, {"Location_Country": [lu_id]}, offset, PAGE_SIZE)
                total = data["total"] if total is None else total
                page = data["jobPostings"]
                if not page:
                    break
                for p in page:
                    path, title, loc = p.get("externalPath"), p.get("title"), p.get("locationsText")
                    if not (isinstance(path, str) and path.startswith("/") and isinstance(title, str)
                            and isinstance(loc, str)):
                        raise RuntimeError(f"JuliusBaer: offre incomplete: {str(p)[:200]}")
                    req = next((b for b in p.get("bulletFields") or [] if isinstance(b, str)), path)
                    offers[req] = {"id": req, "title": title.strip(), "location": loc.strip(),
                                   "url": f"https://{HOST}/{site}{path}"}
                offset += len(page)
                if offset >= total:
                    break
                time.sleep(PAUSE)
            else:
                raise RuntimeError(f"JuliusBaer {site}: MAX_PAGES atteint sans fin de liste")
            if total is None or sum(1 for o in offers.values() if o["url"].split("/")[3] == site) != total:
                raise RuntimeError(f"JuliusBaer {site}: nb d'offres recues != total={total}")
        if total_global == 0:
            raise RuntimeError("JuliusBaer: 0 offre au total sur Workday (anomalie)")
    finally:
        session.close()
    return [o for o in offers.values() if _is_stage(o["title"])]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_juliusbaer():
        print(job)
