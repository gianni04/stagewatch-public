"""Veille stages - BDO Luxembourg (ATS: Skeeled).

Source: board Skeeled publique (rendu serveur Nuxt). Les offres sont dans le
payload JSON `<script id="__NUXT_DATA__">` (format devalue). Pas de XHR,
pas de login. Dependance: requests (stdlib pour le reste).
"""

from __future__ import annotations

import json
import re
import os
import sys
import urllib.robotparser

import requests
from internship_filter import keep_internship, is_internship  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402

BOARD_URL = "https://app.skeeled.com/board/61e92ef92333ca83d80eecb2"
ROBOTS_URL = "https://app.skeeled.com/robots.txt"
USER_AGENT = "StageVeilleBot/1.0 (+personal job watch; low frequency)"
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 30

NUXT_RE = re.compile(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.S)
# (d) types de contrat du site (champ API) : un CDI temps plein/partiel sans signal de stage est ecarte
CDI_TYPES = {"full_time", "part_time"}
REF_WRAPPERS = ("ShallowReactive", "Reactive", "Ref", "ShallowRef")


def _check_robots(session: requests.Session) -> None:
    """Leve PermissionError si robots.txt interdit BOARD_URL pour notre UA."""
    try:
        resp = session.get(ROBOTS_URL, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
    except requests.RequestException as exc:
        raise RuntimeError(f"BDO: robots.txt injoignable: {exc}") from exc
    if resp.status_code in (401, 403):
        raise PermissionError("BLOQUE robots.txt (acces refuse)")
    if resp.status_code >= 500:
        resp.raise_for_status()  # indisponible: on ne devine pas
    if resp.status_code >= 400:
        return  # 404 etc.: pas de robots.txt -> pas d'interdiction (RFC 9309)
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(resp.text.splitlines())
    if not rp.can_fetch(USER_AGENT, BOARD_URL):
        raise PermissionError(f"BLOQUE robots.txt: {BOARD_URL}")


def _decode_devalue(flat: list) -> object:
    """Decode le format devalue/Nuxt: tableau plat, entiers = references."""
    cache: dict[int, object] = {}

    def res(i: object) -> object:
        if isinstance(i, bool) or not isinstance(i, int):
            return i
        if i < 0:
            return None
        if i in cache:
            return cache[i]
        v = flat[i]
        if isinstance(v, dict):
            out: dict = {}
            cache[i] = out  # avant recursion: gere les cycles
            for k, x in v.items():
                out[k] = res(x)
            return out
        if isinstance(v, list):
            if v and isinstance(v[0], str) and v[0] in REF_WRAPPERS:
                r = res(v[1])
                cache[i] = r
                return r
            out_l: list = []
            cache[i] = out_l
            out_l.extend(res(x) for x in v)
            return out_l
        cache[i] = v
        return v

    return res(0)


def _collect_offers(node: object, found: dict) -> None:
    """Collecte les objets offre (cles `information` + `url.canonical`)."""
    if isinstance(node, dict):
        info = node.get("information")
        url = node.get("url")
        if isinstance(info, dict) and isinstance(url, dict) and url.get("canonical"):
            found[url["canonical"]] = node
            return
        for v in node.values():
            _collect_offers(v, found)
    elif isinstance(node, list):
        for v in node:
            _collect_offers(v, found)


def _pick_title(info: dict) -> str:
    t = info.get("title") or {}
    if isinstance(t, dict):
        return str(t.get("en") or next(iter(t.values()), "") or "").strip()
    return str(t or "").strip()


def _to_row(offer: dict, canonical: str) -> dict:
    info = offer.get("information", {})
    address = info.get("address") or {}
    location = ", ".join(
        x for x in (address.get("city") or "", address.get("country") or "") if x
    )
    return {
        "id": canonical.rstrip("/").rsplit("/", 1)[-1],
        "title": _pick_title(info),
        "location": location,
        "url": canonical,
    }


def _is_intern_luxembourg(offer: dict) -> bool:
    info = offer.get("information", {})
    contract = info.get("contract") or {}
    types = set(contract.get("employmentTypes") or [])
    ctype = contract.get("type")
    address = info.get("address") or {}
    country = (address.get("country") or "").upper()
    city = address.get("city") or ""

    in_lux = country in ("LU", "LUX", "LUXEMBOURG") or is_luxembourg(city, country) or city.strip().lower() in ("lu", "lux")
    intern_signal = (
        "internship" in types
        or ctype == "student_contract"
        or is_internship(_pick_title(info))
    )
    title = _pick_title(info)
    title_stage = keep_internship(title)
    stage_signal = "internship" in types or ctype == "student_contract" or title_stage
    is_cdi = ctype == "permanent_contract" or (bool(types & CDI_TYPES) and not stage_signal)
    return in_lux and intern_signal and not is_cdi


def _load_board_offers(session: requests.Session) -> list[tuple[str, dict]]:
    """Telecharge le board et renvoie [(canonical_url, offer_dict)] (toutes offres)."""
    session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en,fr;q=0.8"})
    _check_robots(session)
    try:
        resp = session.get(BOARD_URL, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(f"BDO: board illisible: {exc}") from exc
    m = NUXT_RE.search(resp.text)
    if not m:
        raise RuntimeError("payload __NUXT_DATA__ introuvable (structure changee ?)")
    try:
        root = _decode_devalue(json.loads(m.group(1)))
    except (ValueError, IndexError, TypeError, KeyError, RecursionError) as exc:
        raise RuntimeError(f"BDO: __NUXT_DATA__ illisible (structure changee ?): {exc}") from exc
    found: dict[str, dict] = {}
    _collect_offers(root, found)
    if not found:
        raise RuntimeError("aucune offre decodee dans __NUXT_DATA__ (structure changee ?)")
    return list(found.items())


def fetch_bdo() -> list[dict]:
    """Stages/trainee au Luxembourg, CDI exclus.

    Renvoie une liste de dicts {id, title, location, url}.
    Leve PermissionError (robots), requests.RequestException (reseau),
    RuntimeError (structure de page changee).
    """
    offers = _load_board_offers(requests.Session())
    if not any(((o.get("information") or {}).get("address") or {}).get("country")
               or ((o.get("information") or {}).get("address") or {}).get("city") for _, o in offers):
        raise RuntimeError("BDO: aucune offre avec address.country/city, structure changee ?")
    return [_to_row(o, c) for c, o in offers if _is_intern_luxembourg(o)]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _all = _load_board_offers(requests.Session())
    _rows = [_to_row(o, c) for c, o in _all if _is_intern_luxembourg(o)]
    print(f"offres totales sur le board: {len(_all)}")
    print(f"stages Luxembourg (hors CDI): {len(_rows)}")
    for r in _rows[:3]:
        print(f"- {r['title']} | {r['url']}")
