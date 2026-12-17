"""Veille stages Loyens & Loeff Luxembourg (WordPress, loyensloeffcareers.com).

robots.txt (Yoast) : "User-agent: *" / "Disallow:" vide = tout autorise.
Sitemap https://loyensloeffcareers.com/vacancy-lux-sitemap.xml : une URL par offre LU (par construction).
On garde les URL dont le slug evoque un stage, puis on lit la page (1 s entre requetes) pour le titre
et l'id : le slug de l'URL (stable). Le post id WordPress (postid-N / ?p=N) change quand l'offre est
re-creee cote ATS : il n'est renvoye que dans "legacy_ids" (migration des anciens ids deja memorises).
"""
from __future__ import annotations

import re
import sys
import time

import requests
from bs4 import BeautifulSoup
from internship_filter import keep_internship  # noqa: E402

SITEMAP = "https://loyensloeffcareers.com/vacancy-lux-sitemap.xml"
ROBOTS = "https://loyensloeffcareers.com/robots.txt"
USER_AGENT = "StageWatch/1.0 (personal internship watch; robots-aware)"
TIMEOUT = (10, 30)
LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
VACANCY_RE = re.compile(r"^https://loyensloeffcareers\.com/vacancy-lux/([^/]+)/?$")
POSTID_RE = re.compile(r"\bpostid-(\d+)\b")
SHORTLINK_RE = re.compile(r"[?&]p=(\d+)")
TITLE_SUFFIX = re.compile(r"\s*[-|]\s*Loyens\s*(?:&|&amp;)\s*Loeff Careers\s*$", re.I)


def _get(s: requests.Session, url: str) -> requests.Response:
    try:
        r = s.get(url, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"Loyens & Loeff: requete echouee {url}: {exc}") from exc
    if r.status_code != 200:
        raise RuntimeError(f"Loyens & Loeff: HTTP {r.status_code} sur {url}")
    return r


def _robots_ok(s: requests.Session) -> None:
    try:
        r = s.get(ROBOTS, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise RuntimeError(f"Loyens & Loeff: robots.txt injoignable: {exc}") from exc
    if 400 <= r.status_code < 500:
        return
    if r.status_code != 200:
        raise RuntimeError(f"Loyens & Loeff: robots.txt HTTP {r.status_code}")
    ua_all = False
    for raw in r.text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        k, v = (p.strip() for p in line.split(":", 1))
        k = k.lower()
        if k == "user-agent":
            ua_all = v == "*"
        elif ua_all and k == "disallow" and v and ("/vacancy-lux/".startswith(v) or v == "/"):
            raise RuntimeError("Loyens & Loeff: robots.txt interdit /vacancy-lux/")


def _parse_page(html: str, url: str) -> tuple[str, str | None]:
    soup = BeautifulSoup(html, "html.parser")
    title = ""
    h1 = soup.find("h1")
    if h1 and h1.get_text(strip=True):
        title = h1.get_text(" ", strip=True)
    else:
        og = soup.find("meta", property="og:title")
        if og and og.get("content"):
            title = TITLE_SUFFIX.sub("", og["content"]).strip()
    if not title:
        raise RuntimeError(f"Loyens & Loeff: titre introuvable sur {url} (structure changee ?)")
    pid = None
    body = soup.find("body")
    if body:
        m = POSTID_RE.search(" ".join(body.get("class") or []))
        pid = m.group(1) if m else None
    if pid is None:
        link = soup.find("link", rel="shortlink")
        m = SHORTLINK_RE.search(link.get("href", "")) if link else None
        pid = m.group(1) if m else None
    return title, pid


def fetch_loyensloeff() -> list[dict]:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT})
    try:
        _robots_ok(s)
        time.sleep(1)
        xml = _get(s, SITEMAP).text
        if "<urlset" not in xml:
            raise RuntimeError("Loyens & Loeff: sitemap non XML / sans urlset")
        locs = LOC_RE.findall(xml)
        if not locs:
            raise RuntimeError("Loyens & Loeff: sitemap sans <loc> (structure changee ?)")
        urls = []
        for u in locs:
            m = VACANCY_RE.match(u)
            if m and keep_internship(m.group(1).replace("-", " ")):
                urls.append(u)
        out = []
        for u in urls:
            time.sleep(1)
            title, pid = _parse_page(_get(s, u).text, u)
            slug = VACANCY_RE.match(u).group(1)
            if not keep_internship(title):
                continue
            out.append({"id": slug, "title": title, "location": "Luxembourg", "url": u,
                        "legacy_ids": [pid] if pid else []})
        return out
    finally:
        s.close()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for j in fetch_loyensloeff():
        print(j["id"], "|", j["title"], "|", j["location"], "|", j["url"])
