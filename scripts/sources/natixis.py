"""Veille stages Natixis / BPCE (Luxembourg) via l'API REST WordPress publique de recrutement.natixis.com.

robots.txt lu le 2026-10-29 sur recrutement.natixis.com (meme fichier que recrutement.bpce.fr) : groupe `User-agent: *`,
Disallow: /lieu/ /location/ /emploi/ /entreprise/ /recherche-d'offres /categorie/ /emplois/ /category/.
Les pages HTML d'offres (/emploi/, /emplois/) restent INTERDITES et ne sont jamais appelees. Voie utilisee : le
endpoint JSON du site, /app/wp-json/bpce/v1/search/jobs (route publique documentee dans /app/wp-json/bpce/v1),
chemin /app/ non interdit (plus longue regle gagne). Le code relit robots.txt a chaque passage (RFC 9309 : 4xx = libre,
5xx/injoignable = on s'abstient). Requetes par passage : 2 (robots + recherche filtree tax_place=luxembourg) + 2 pour la France (tax_country=france, tax_contract=stage).
"""
from __future__ import annotations

import html
import re
import sys

import requests
from internship_filter import keep_internship, not_internship  # noqa: E402

HOST = "recrutement.natixis.com"
BASE = f"https://{HOST}"
API_PATH = "/app/wp-json/bpce/v1/search/jobs"
USER_AGENT = ("Mozilla/5.0 (compatible; StageWatch/1.0; veille de stages etudiants Luxembourg; "
              "respecte robots.txt)")
TIMEOUT = (10, 30)
PAGE_SIZE = 50  # filtre Luxembourg : liste courte ; total > page = anomalie



def _check_robots(session: requests.Session) -> None:
    try:
        resp = session.get(f"{BASE}/robots.txt", timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"Natixis: robots.txt injoignable: {exc}") from exc
    if 400 <= resp.status_code < 500:
        return
    if resp.status_code != 200:
        raise RuntimeError(f"Natixis: robots.txt HTTP {resp.status_code}, on s'abstient")
    rules, in_star = [], False
    for raw in resp.content.decode("utf-8", "replace").splitlines():
        field, _, value = raw.split("#", 1)[0].partition(":")
        field, value = field.strip().lower(), value.strip()
        if field == "user-agent":
            in_star = value == "*"
        elif in_star and field in ("allow", "disallow") and value:
            rules.append((field == "allow", value))
    hits = [(len(p), allow) for allow, p in rules
            if re.match(re.escape(p.rstrip("$")).replace(r"\*", ".*") + ("$" if p.endswith("$") else ""), API_PATH)]
    if hits and not max(hits)[1]:
        raise RuntimeError(f"Natixis: robots.txt interdit {API_PATH}")


def _is_stage(title: str, contract: list[str]) -> bool:
    if not_internship(title):
        return False
    return any(str(c).strip().lower() == "stage" for c in contract) or keep_internship(title)  # contract : champ du site


def fetch_natixis() -> list[dict]:
    """Stages Luxembourg (contrat « Stage » ou intern/stage/traineeship dans le titre ; VIE exclu)."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        _check_robots(session)
        try:
            resp = session.post(f"{BASE}{API_PATH}", params={"lang": "fr", "tax_place": "luxembourg",
                                                             "from": 0, "size": PAGE_SIZE}, timeout=TIMEOUT)
        except requests.RequestException as exc:
            raise RuntimeError(f"Natixis: requete echouee: {exc}") from exc
    finally:
        session.close()
    if resp.status_code != 200:
        raise RuntimeError(f"Natixis HTTP {resp.status_code}")
    try:
        data = resp.json()["data"]
        items, total, filters = data["items"], data["total"], data["filters"]["list"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"Natixis schema inattendu: {exc}") from exc
    if not isinstance(items, list) or not isinstance(total, int):
        raise RuntimeError("Natixis schema inattendu")
    place = next((f for f in filters if f.get("id") == "tax_place"), None)
    if not place or "luxembourg" not in [c.get("value") for c in place.get("choices", [])]:
        raise RuntimeError("Natixis: filtre Luxembourg introuvable (structure changee ?)")
    if len(items) != total or total > PAGE_SIZE:
        raise RuntimeError(f"Natixis: recu {len(items)} offres pour total={total}")
    # France : filtre serveur tax_country=france + contrat « stage » (79 offres, 2 pages de 50) ; filtre métier FR : banks_scanner
    fr_items, fr_total, frm = [], None, 0
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        while fr_total is None or (frm < fr_total and frm < 3 * PAGE_SIZE):
            try:
                r2 = session.post(f"{BASE}{API_PATH}", params={"lang": "fr", "tax_country": "france", "tax_contract": "stage",
                                                               "from": frm, "size": PAGE_SIZE}, timeout=TIMEOUT)
                r2.raise_for_status()
                d2 = r2.json()["data"]
                fr_total = d2["total"]
                page = d2["items"]
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                raise RuntimeError(f"Natixis France: {exc}") from exc
            if not page:
                break
            fr_items += page
            frm += PAGE_SIZE
    finally:
        session.close()
    if fr_total is not None and len(fr_items) < fr_total:
        raise RuntimeError(f"Natixis France: {len(fr_items)} offres recues pour total={fr_total} (pagination tronquee)")
    for it in fr_items:
        it["_fr"] = True
    stages = []
    for it in items + fr_items:
        title = html.unescape(str(it.get("title") or "")).strip()
        job_id = str(it.get("job_number") or "").strip()
        url = (it.get("link") or {}).get("url")
        if not (title and job_id and isinstance(url, str) and url.startswith("/")):
            raise RuntimeError(f"Natixis offre incomplete: {str(it)[:200]}")
        if _is_stage(title, it.get("contract") or []):
            stages.append({"id": job_id, "title": title,
                           "location": (str(it.get("localisation") or "") + ", France") if it.get("_fr") else "Luxembourg",
                           "country": "FR" if it.get("_fr") else "LU", "url": BASE + url})
    return stages


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for job in fetch_natixis():
        print(job)
