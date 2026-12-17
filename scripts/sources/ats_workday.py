"""Workday (API CXS publique des sites carrières *.myworkdayjobs.com) : lecteur générique, un tenant par entreprise.

Barclays : robots.txt « Allow: /External_Career_Site_Barclays/ » ; Bank of America (tenant ghr) : site lateral-emea autorisé
(« Allow: /lateral-emea/ »), le volet campus est sur Tal.net (non couvert). Recherche « Luxembourg » puis filtre côté client sur
locationsText (offres « N Locations » : retenues seulement si titre ou chemin nomme Luxembourg).
Le limiteur Workday de http_util (une requête en vol, 429 = refroidi) s'applique automatiquement à ce module (littéral myworkday)."""
from __future__ import annotations

import logging
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import get, json_of, lu_or_fr, pause, stages  # noqa: E402
from scope import is_luxembourg  # noqa: E402

log = logging.getLogger("ats_workday")
PAGE_SIZE = 20
MAX_PAGES = 15
MULTI_LOC_RE = re.compile(r"^\s*\d+\s+locations?\s*$", re.I)
BULLET_ID_RE = re.compile(r"(?:JR|R)-?\d+|\d{5,}")
PATH_ID_RE = re.compile(r"_([A-Za-z]{0,2}-?\d+)(?:-\d+)?$")


def _post(host: str, tenant: str, site: str, offset: int, search: str = "Luxembourg") -> dict:
    url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    body = {"appliedFacets": {}, "limit": PAGE_SIZE, "offset": offset, "searchText": search}
    what = f"Workday {tenant}/{site} offset={offset}"
    data = json_of(get(url, what, json_body=body), what)
    if not isinstance(data, dict) or not isinstance(data.get("jobPostings"), list) or not isinstance(data.get("total"), int):
        raise RuntimeError(f"{what}: schéma inattendu")
    return data


def _req_id(posting: dict, path: str) -> str:
    for b in posting.get("bulletFields") or []:
        if isinstance(b, str) and BULLET_ID_RE.fullmatch(b):
            return b
    m = PATH_ID_RE.search(path)
    if not m:
        raise RuntimeError(f"Workday: identifiant de requisition introuvable ({path!r})")
    return m.group(1)


def _location(p: dict, path: str) -> str:
    """locationsText sinon, pour les sites qui ne le renvoient pas (Accenture) : puces non-identifiant, puis
    segment de ville du chemin /job/<Ville>/... Chaîne vide si rien."""
    loc = p.get("locationsText")
    if isinstance(loc, str) and loc.strip():
        return loc
    bullets = [b.strip() for b in p.get("bulletFields") or [] if isinstance(b, str) and b.strip() and not BULLET_ID_RE.fullmatch(b.strip())]
    seg = path.split("/")[2] if path.count("/") >= 3 else ""
    return ", ".join(dict.fromkeys(bullets + ([seg.replace("-", " ")] if seg else [])))


def list_workday(host: str, tenant: str, sites: list[str], entity: str, search: str = "Luxembourg") -> list[dict]:
    """`search` autre que « Luxembourg » (ex. « Paris ») : LU et FR gardées, lieu laissé tel que Workday le donne (scope tranche ensuite)."""
    lu_only = search == "Luxembourg"
    out: dict[str, dict] = {}
    for si, site in enumerate(sites):
        raw, total, offset = [], None, 0
        for _ in range(MAX_PAGES):
            data = _post(host, tenant, site, offset, search)
            total = data["total"] if total is None else total
            if not data["jobPostings"]:
                break
            raw += data["jobPostings"]
            offset += len(data["jobPostings"])
            if offset >= total:
                break
            pause()
        else:
            raise RuntimeError(f"Workday {tenant}/{site}: MAX_PAGES atteint sans fin de liste")
        if len(raw) != total:
            raise RuntimeError(f"Workday {tenant}/{site}: {len(raw)} offres lues sur {total}")
        no_loc = 0
        for p in raw:
            title, path = p.get("title"), p.get("externalPath")
            if not all(isinstance(x, str) and x.strip() for x in (title, path)) or not path.startswith("/"):
                raise RuntimeError(f"Workday {tenant}/{site}: offre incomplète {str(p)[:160]}")
            loc = _location(p, path)
            if not loc:
                no_loc += 1
                log.warning("Workday %s/%s: offre sans lieu ignorée (%s)", tenant, site, path)
                continue
            keep = is_luxembourg if lu_only else lu_or_fr
            lu = keep(loc) or (bool(MULTI_LOC_RE.match(loc)) and keep(title + " " + re.sub(r"[-/]", " ", path)))
            if lu:
                jid = _req_id(p, path)
                out.setdefault(jid, {"id": jid, "title": title.strip(), "url": f"https://{host}/{site}{path}", "entity": entity,
                                     "location": loc.strip() if (keep(loc) or not lu_only) else loc.strip() + ", Luxembourg"})
        if no_loc * 2 > len(raw):
            raise RuntimeError(f"Workday {tenant}/{site}: {no_loc} offres sur {len(raw)} sans lieu (champ renommé ?)")
        if si + 1 < len(sites):
            pause()
    return list(out.values())


def fetch_workday(host: str, tenant: str, sites: list[str], entity: str, search: str = "Luxembourg") -> list[dict]:
    return stages(list_workday(host, tenant, sites, entity, search))


def fetch_barclays() -> list[dict]:
    return fetch_workday("barclays.wd3.myworkdayjobs.com", "barclays", ["External_Career_Site_Barclays"], "Barclays Luxembourg")


def fetch_bankofamerica() -> list[dict]:
    return fetch_workday("ghr.wd1.myworkdayjobs.com", "ghr", ["lateral-emea"], "Bank of America Luxembourg")


def fetch_bbh() -> list[dict]:
    return fetch_workday("bbh.wd5.myworkdayjobs.com", "bbh", ["BBH"], "Brown Brothers Harriman Luxembourg")


def fetch_accenture() -> list[dict]:
    # robots.txt (15/12/2026) : « Allow: /AccentureCareers/ » ; l'API ne renvoie pas locationsText : lieu déduit des puces / du chemin
    return fetch_workday("accenture.wd103.myworkdayjobs.com", "accenture", ["AccentureCareers"], "Accenture Luxembourg")


def fetch_rakuten() -> list[dict]:
    return fetch_workday("rakuten.wd1.myworkdayjobs.com", "rakuten", ["RakutenEurope"], "Rakuten Europe Bank")


def fetch_lloyds() -> list[dict]:
    # robots.txt (15/12/2026) : Allow /LBG_Careers/ (seul /refreshFacet/ interdit)
    return fetch_workday("lbg.wd3.myworkdayjobs.com", "lbg", ["LBG_Careers"], "Lloyds Bank Corporate Markets Luxembourg")


def fetch_postbank() -> list[dict]:
    # BHW Bausparkasse (Postbank) : robots.txt (15/12/2026) « Allow: /PBWebsite/ »
    return fetch_workday("db.wd3.myworkdayjobs.com", "db", ["PBWebsite"], "BHW Bausparkasse Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for fn in (fetch_barclays, fetch_bankofamerica):
        print(fn.__name__, fn())
