"""PayPal Europe : Eightfold (paypal.eightfold.ai/api/pcsx/search, lieu Luxembourg).

robots.txt : Disallow / mais Allow /api/pcsx (la plus longue regle gagne). Pagination par start jusqu'a count.
Leve si data.positions / data.count absents.
"""
import time

import requests
from internship_filter import keep_internship  # noqa: E402

BASE = "https://paypal.eightfold.ai"
API = BASE + "/api/pcsx/search"
TIMEOUT = (10, 30)
MAX_PAGES = 5


def _get(start: int) -> dict:
    r = requests.get(API, params={"domain": "paypal.com", "location": "Luxembourg", "start": start},
                     headers={"Accept": "application/json"}, timeout=TIMEOUT)
    r.raise_for_status()
    try:
        d = r.json()["data"]
        pos, count = d["positions"], d["count"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("PayPal: schema JSON inattendu (data.positions/count absents)") from exc
    if not isinstance(pos, list) or not isinstance(count, int):
        raise RuntimeError("PayPal: positions/count de type inattendu")
    return d


def fetch_paypal() -> list:
    rows, start = [], 0
    for page in range(MAX_PAGES):
        if page:
            time.sleep(2)
        d = _get(start)
        rows += d["positions"]
        start += len(d["positions"])
        if not d["positions"] or start >= d["count"]:
            break
    else:
        raise RuntimeError(f"PayPal: pagination non terminee apres {MAX_PAGES} pages")
    if not all(isinstance(x, dict) and "name" in x and "id" in x for x in rows):
        raise RuntimeError("PayPal: positions sans id/name (champ renomme ?)")
    out = []
    for x in rows:
        title = (x.get("name") or "").strip()
        if keep_internship(title):
            locs = x.get("locations") or []
            loc = ", ".join(locs) if isinstance(locs, list) else str(locs)
            url = x.get("canonicalPositionUrl") or f"{BASE}/careers/job/{x['id']}"
            out.append({"id": str(x["id"]), "title": title, "location": loc or "Luxembourg", "url": url})
    return out


if __name__ == "__main__":
    import http_util
    http_util.install()
    for j in fetch_paypal():
        print(j)
