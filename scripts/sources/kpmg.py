"""KPMG Luxembourg internship/trainee watcher.

Source: https://careers.kpmg.lu/sitemap_index.xml (Google-style RSS feed of
all current postings, with g:id / g:location). Path checked against
robots.txt before fetching.
"""

from __future__ import annotations

import re
import sys
import urllib.robotparser
import xml.etree.ElementTree as ET

import os
import requests
from internship_filter import EXPLICIT_STAGE, keep_internship  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scope import is_luxembourg  # noqa: E402

BASE = "https://careers.kpmg.lu"
FEED_URL = f"{BASE}/sitemap_index.xml"
ROBOTS_URL = f"{BASE}/robots.txt"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) bot-veille/1.0"
TIMEOUT = (10, 30)  # (connect, read) seconds
LOCATION = "Luxembourg"

G_NS = "{http://base.google.com/ns/1.0}"
_SUMMER = r"summer[- ](?:analyst|intern|associate)s?|off[- ]cycle"

TRAINEE_RE = re.compile(r"\btrainees?\b", re.IGNORECASE)
LU_LOC_RE = re.compile(
    r"\b(luxembourg|kirchberg|munsbach|leudelange|belval|esch-sur-alzette|strassen|bertrange|howald"
    r"|senningerberg|findel|windhof|bettembourg|gasperich|contern|mamer|capellen|lu|lux)\b", re.IGNORECASE)


class RobotsBlocked(RuntimeError):
    pass


def _check_robots() -> None:
    """Raise RobotsBlocked if robots.txt disallows the feed URL."""
    try:
        resp = requests.get(ROBOTS_URL, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        if resp.status_code == 404:
            return  # no robots.txt: nothing disallowed
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(f"KPMG: robots.txt unreachable: {exc}") from exc
    rp = urllib.robotparser.RobotFileParser()
    rp.parse(resp.text.splitlines())
    if not rp.can_fetch(USER_AGENT, FEED_URL):
        raise RobotsBlocked(f"BLOQUE robots.txt: {FEED_URL}")


def _job_id_from_item(item: ET.Element) -> str:
    gid = item.findtext(G_NS + "id") or ""
    return gid.strip() or (item.findtext("guid") or "").strip()


def fetch_kpmg() -> list[dict]:
    """Return internship/trainee postings as dicts {id, title, location, url}."""
    _check_robots()
    try:
        resp = requests.get(FEED_URL, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        resp.raise_for_status()
        root = ET.fromstring(resp.content)
    except (requests.RequestException, ET.ParseError) as exc:
        raise RuntimeError(f"KPMG: feed unreadable: {exc}") from exc
    channel = root.find("channel")
    if channel is None or not channel.findall("item"):
        raise RuntimeError("KPMG: flux sans <channel>/<item> (structure changee ?)")

    seen: set[str] = set()
    n_loc = n_lu = n_valid = 0
    out: list[dict] = []
    for item in channel.findall("item"):
        raw_loc = (item.findtext(G_NS + "location") or "").strip()
        n_loc += bool(raw_loc)
        n_lu += bool(LU_LOC_RE.search(raw_loc) or is_luxembourg(raw_loc))
        title = (item.findtext("title") or "").strip()
        url = (item.findtext("link") or "").strip()
        job_id = _job_id_from_item(item)
        if not title or not url or not job_id:
            continue
        n_valid += 1
        if not keep_internship(title):
            continue
        # (d) propre a KPMG : « Trainee » seul = souvent un CDI junior -> 2e signal (stage/intern) dans le titre ou la description
        if TRAINEE_RE.search(title) and not (EXPLICIT_STAGE.search(title) or EXPLICIT_STAGE.search(item.findtext("description") or "")):
            continue
        if raw_loc and not (LU_LOC_RE.search(raw_loc) or is_luxembourg(raw_loc)):
            continue
        if job_id in seen:
            continue
        seen.add(job_id)
        out.append({"id": job_id, "title": title, "location": LOCATION, "url": url})
    if n_valid == 0:
        raise RuntimeError("KPMG: aucun item avec title/link/id exploitables (structure changee ?)")
    if n_loc and not n_lu:  # le flux est 100 % Luxembourg : aucun lieu reconnu = format du lieu change
        raise RuntimeError("KPMG: g:location sans aucun lieu luxembourgeois reconnu, format change ?")
    return out


if __name__ == "__main__":
    try:
        jobs = fetch_kpmg()
    except RobotsBlocked as exc:
        print(exc)
        sys.exit(2)
    print(f"{len(jobs)} stage(s)/trainee(s) KPMG Luxembourg")
    for j in jobs[:3]:
        print(f"{j['title']} | {j['url']}")
