"""Skeeled (ATS luxembourgeois, très répandu chez les employeurs LU) : lecteur générique des pages carrières « board ».

La page https://app.skeeled.com/board/<id> (aussi servie sous le domaine propre de l'employeur, ex. auchan-jobs.lu) est une
application Nuxt rendue côté serveur : la liste complète des offres est dans <script id="__NUXT_DATA__"> (format « devalue » :
tableau plat dont les valeurs sont des indices). Aucune API privée ni JavaScript : une seule requête GET HTML par employeur.
robots.txt de app.skeeled.com (vérifié le 15/12/2026) : « User-agent: * / Disallow: » (aucune interdiction).
Lève sur page non reconnue (charge utile absente, offres absentes, offre sans titre ni lien) : jamais de liste vide sur erreur.
Filtre : Luxembourg/France (adresse de l'offre) puis stage (keep_internship, ou type de contrat « internship » non exclu)."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import get, lu_or_fr, stages  # noqa: E402
from internship_filter import job_excluded, not_internship  # noqa: E402

BOARD = "https://app.skeeled.com/board/{board}"
DATA_RE = re.compile(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.S)
WRAPPERS = ("Reactive", "ShallowReactive", "Ref", "ShallowRef")
MAX_DEPTH = 8
LANGS = ("fr", "en", "de", "lb")


def _resolver(data: list):
    def res(i, depth=0):
        if depth > MAX_DEPTH:
            return None
        v = data[i]
        if isinstance(v, list):
            if len(v) == 2 and v[0] in WRAPPERS and isinstance(v[1], int):
                return res(v[1], depth + 1)
            return [res(x, depth + 1) if isinstance(x, int) else x for x in v]
        if isinstance(v, dict):
            return {k: (res(x, depth + 1) if isinstance(x, int) else x) for k, x in v.items()}
        return v
    return res


def _title(info: dict) -> str:
    t = info.get("title")
    if isinstance(t, str):
        return t.strip()
    if isinstance(t, dict):
        for lang in LANGS + tuple(t):
            if isinstance(t.get(lang), str) and t[lang].strip():
                return t[lang].strip()
    return ""


def parse_board(text: str, entity: str) -> list[dict]:
    """Offres LU/FR (toutes natures) de la page board ; lève si la structure n'est pas reconnue."""
    m = DATA_RE.search(text)
    if not m:
        raise RuntimeError(f"Skeeled {entity}: charge utile __NUXT_DATA__ absente (structure changée ?)")
    try:
        data = json.loads(m.group(1))
    except ValueError as exc:
        raise RuntimeError(f"Skeeled {entity}: charge utile illisible") from exc
    res = _resolver(data)
    offers = None
    for i, v in enumerate(data):
        if isinstance(v, dict) and "offers" in v and "resource" in v:
            offers = res(v["offers"]) if isinstance(v["offers"], int) else None
            break
    if not isinstance(offers, list):
        raise RuntimeError(f"Skeeled {entity}: liste d'offres absente (structure changée ?)")
    if not offers and any(isinstance(v, str) and "vulcan-api" in v and " 404 " in v for v in data):
        raise RuntimeError(f"Skeeled {entity}: board introuvable (404 de l'API Skeeled, identifiant erroné ?)")
    out = []
    for o in offers:
        try:
            info, url, oid = o["information"], o["url"]["canonical"], o["_id"]
        except (KeyError, TypeError) as exc:
            raise RuntimeError(f"Skeeled {entity}: offre sans information/lien (structure changée ?)") from exc
        title = _title(info)
        if not title:
            raise RuntimeError(f"Skeeled {entity}: offre sans titre (structure changée ?)")
        addr = info.get("address") or {}
        place = ", ".join(x for x in (addr.get("city"), addr.get("country")) if x)
        country = addr.get("country") or ""
        if lu_or_fr(place, country):
            out.append({"id": oid, "title": title, "location": place, "country": country, "url": url, "entity": entity,
                        "contract": (info.get("contract") or {}).get("type") or ""})
    return out


def list_skeeled(board: str, entity: str) -> list[dict]:
    return parse_board(get(BOARD.format(board=board), f"Skeeled {entity}").text, entity)


STUDENT_TYPE = "student_contract"  # type de contrat Skeeled « job étudiant » : marqué kind=job_etudiant (internship_filter.job_excluded)
KIND_JOB = "job_etudiant"  # marqueur lu par internship_filter.job_excluded et banks_scanner.format_card (cf. studentlu.py)


def fetch_skeeled(board: str, entity: str) -> list[dict]:
    """Stages (titre ou contrat « internship ») + jobs étudiants (contrat « student_contract », kind=job_etudiant)."""
    jobs = list_skeeled(board, entity)
    kept = {j["id"] for j in stages(jobs)}
    out = []
    for j in jobs:
        if j["id"] in kept or (j["contract"] == "internship" and not not_internship(j["title"])):
            out.append(j)
        elif j["contract"] == STUDENT_TYPE and not job_excluded({**j, "kind": KIND_JOB}):
            out.append({**j, "kind": KIND_JOB})
    return out


def _board(board: str, entity: str):
    return lambda: fetch_skeeled(board, entity)


# Boards (identifiant = resource._id de la page ; robots.txt de app.skeeled.com vérifié le 15/12/2026 : aucune interdiction).
fetch_auchan = _board("648030e325b8d641424f30bd", "Auchan Luxembourg")
fetch_luxlait = _board("6749e0d946dbe4c7646964c8", "Luxlait")
fetch_delhaize = _board("656ef793f7bf3b9c719a0758", "Delhaize Luxembourg")
fetch_arcus = _board("630391210fcd4f4d2f68d11a", "Arcus (Kanner Jugend a Famill)")
fetch_autopolis = _board("68498537bc0dc967cd616a6b", "Autopolis")
fetch_socom = _board("653783527334d82564aa8423", "Socom")
fetch_cjf = _board("6322c52a8fd0526d2a404edf", "CJF")
fetch_rotarex = _board("63ee3ab8400dbd70170731ee", "Rotarex")
fetch_onet = _board("69735ca35d7345c92ae70626", "ONET Luxembourg")
fetch_chdn = _board("654234b5f5038f18f8c97b13", "Centre Hospitalier du Nord")
fetch_kraizbierg = _board("690333dca69dc659e0d53bf5", "Fondation Kräizbierg")
fetch_kannerduerf = _board("650018c1c99cc54f47115474", "Fondation Lëtzebuerger Kannerduerf")
fetch_fondsdulogement = _board("66699f5c27626f2969b5e889", "Fonds du Logement")


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    for fn in (fetch_auchan, fetch_delhaize, fetch_kannerduerf):
        print([(j["title"], j.get("kind")) for j in fn()])
