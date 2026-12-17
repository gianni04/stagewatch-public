"""Veille stages Amazon au Luxembourg, finance / tax / treasury / accounting uniquement.

Source : API JSON de recherche amazon.jobs (/en/search.json, filtre country=LUX), 2 pages max (hits = 128).
robots.txt (www.amazon.jobs) : seuls /internal (et variantes par langue) et AhrefsBot (Disallow: /) sont interdits ;
/en/search.json est autorisé. Lecture seule, sans login ni contournement. 1 s entre les requêtes.
Un stage = titre avec intern/internship/stage/praktikum/trainee. Finance = catégorie ou titre
finance/tax/treasury/accounting (+ audit, controlling, FP&A, fiscal).
"""
import re
import time

import requests
from internship_filter import keep_internship  # noqa: E402

BASE = "https://www.amazon.jobs"
SEARCH = BASE + "/en/search.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
      "Accept": "application/json"}
PAGE = 100
MAX_PAGES = 3
PAUSE = 1.0
# (d) perimetre metier propre a la source : finance / tax / treasury uniquement
FINANCE = re.compile(r"financ|\btax|treasur|accounting|accountan|audit|controll|fp&a|fiscal", re.I)


def _page(offset: int, country: str = "LUX", query: str = "") -> tuple[int, list]:
    params = {"country": country, "result_limit": PAGE, "offset": offset}
    if query:
        params["base_query"] = query
    r = requests.get(SEARCH, params=params,
                     headers=UA, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"Amazon HTTP {r.status_code} (offset={offset})")
    try:
        d = r.json()
        return int(d["hits"]), d["jobs"]
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError(f"Amazon: réponse JSON inattendue (offset={offset})") from exc


LU = re.compile(r"Luxembourg|Kirchberg|Munsbach|Leudelange|Belval|\bEsch\b|Strassen|Bertrange|Howald|Senningerberg"
                r"|Findel|Windhof|Bettembourg|Gasperich|Contern|Mamer|Capellen|\bLUX?\b", re.I)


def _is_lu(job: dict) -> bool:
    if job.get("country_code") in ("LUX", "LU", "FRA", "FR"):  # LU + FR (France : requêtes « intern » / « stage », filtre finance ci-dessous)
        return True
    return bool(LU.search(" ".join(str(job.get(k) or "") for k in ("location", "normalized_location", "city"))))


def fetch_amazon() -> list:
    jobs, hits, offset = {}, None, 0
    for _ in range(MAX_PAGES):
        if offset:
            time.sleep(PAUSE)
        hits, page = _page(offset)
        if hits == 0 and offset == 0:
            raise RuntimeError("Amazon: 0 offre au total pour LUX (structure changée ?)")
        for j in page:
            jobs[str(j.get("id_icims") or j.get("id"))] = j
        offset += PAGE
        if not page or offset >= hits:
            break
    else:
        raise RuntimeError(f"Amazon: MAX_PAGES={MAX_PAGES} atteint sans fin de liste (hits={hits})")
    for query in ("intern", "stage"):  # France : 2 petites requêtes ciblées (15 + 40 offres), paginées si hits > page
        fr_off = 0
        for _ in range(MAX_PAGES):
            time.sleep(PAUSE)
            fr_hits, page = _page(fr_off, "FRA", query)
            for j in page:
                jobs[str(j.get("id_icims") or j.get("id"))] = j
            fr_off += PAGE
            if not page or fr_off >= fr_hits:
                break
        else:
            raise RuntimeError(f"Amazon: FRA {query!r} MAX_PAGES={MAX_PAGES} atteint (hits={fr_hits})")
    if hits and not any(_is_lu(j) for j in jobs.values()):
        raise RuntimeError(f"Amazon: {hits} offres mais aucune reconnue comme LU (champ pays changé ?)")
    out = []
    for jid, j in jobs.items():
        if not _is_lu(j):
            continue
        title = (j.get("title") or "").strip()
        cat = j.get("job_category") or ""
        if not keep_internship(title):
            continue
        if not FINANCE.search(title + " " + cat):
            continue
        out.append({"id": jid, "title": title, "location": j.get("normalized_location") or j.get("location") or "Luxembourg",
                    "country": j.get("country_code") or "", "url": BASE + (j.get("job_path") or f"/en/jobs/{jid}")})
    return out


if __name__ == "__main__":
    for j in fetch_amazon():
        print(j)
