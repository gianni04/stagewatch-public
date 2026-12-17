"""Tests hors réseau des sources « sites propres / agrégateurs / institutions » de 2026-12 : iAgora, Ogier (Pinpoint),
Baker McKenzie (Avature), Satispay (Ashby), Stibbe, Blue Book (Commission). Fixtures : tests/fixtures/*.txt."""
import json
import os

import pytest

import banks_scanner as bs
import dedup
from sources import ashby, avature, bluebook, iagora, pinpoint, stibbe

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def _read(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


class R:
    def __init__(self, text="", status=200, js=None):
        self.text, self.status_code, self.encoding, self._js = text, status, None, js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        if self._js is None:
            raise ValueError("pas du JSON")
        return self._js


def _get(monkeypatch, mod, *resps):
    it = iter(resps)
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: next(it))


# ---------------------------------------------------------------- Ogier (Pinpoint)

def test_ogier_keeps_luxembourg_internship_only():
    jobs = pinpoint.parse_postings(json.loads(_read("ogier_postings.json.txt")), "Ogier", "https://careers.ogier.com")
    assert [(j["id"], j["title"], j["location"], j["entity"]) for j in jobs] == [("636465", "Legal Trainee - Funds", "Luxembourg", "Ogier")]
    assert jobs[0]["url"].startswith("https://careers.ogier.com/en/postings/")  # Associate LU, Cayman, Jersey écartés


def test_ogier_structure_changed_raises(monkeypatch):
    with pytest.raises(RuntimeError, match="data"):
        pinpoint.parse_postings({"jobs": []}, "Ogier", "https://x")
    with pytest.raises(RuntimeError, match="sans id"):
        pinpoint.parse_postings({"data": [{"id": "1", "title": "Intern"}]}, "Ogier", "https://x")
    assert pinpoint.parse_postings({"data": []}, "Ogier", "https://x") == []  # 0 offre réelle : pas une erreur
    _get(monkeypatch, pinpoint, R("<html>", js=None))
    with pytest.raises(RuntimeError, match="JSON"):
        pinpoint.fetch_ogier()


# ---------------------------------------------------------------- Baker McKenzie (Avature)

def test_bakermckenzie_feed_traineeship_kept():
    jobs = avature.parse_feed(_read("bakermckenzie_feed.xml.txt"), "Baker McKenzie", "Luxembourg")
    assert [(j["id"], j["location"]) for j in jobs] == [("3781", "Luxembourg")]  # « Lawyer Opportunities » n'est pas un stage
    assert "Traineeship" in jobs[0]["title"] and jobs[0]["url"].endswith("/3781")


def test_bakermckenzie_structure_changed_raises():
    with pytest.raises(RuntimeError, match="illisible"):
        avature.parse_feed("<html><body>maintenance", "Baker McKenzie", "Luxembourg")
    with pytest.raises(RuntimeError, match="channel"):
        avature.parse_feed("<rss version='2.0'></rss>", "Baker McKenzie", "Luxembourg")
    item = "<item><title>Intern</title><link>https://x/y</link></item>"
    with pytest.raises(RuntimeError, match="JobDetail"):
        avature.parse_feed(f"<rss><channel>{item}</channel></rss>", "Baker McKenzie", "Luxembourg")
    full = "".join(f"<item><title>Intern {i}</title><link>https://x/JobDetail/a/{i}</link></item>" for i in range(avature.FEED_CAP))
    with pytest.raises(RuntimeError, match="plafond"):  # filtre pays ignoré : 20 offres mondiales
        avature.parse_feed(f"<rss><channel>{full}</channel></rss>", "Baker McKenzie", "Luxembourg")
    assert avature.parse_feed("<rss><channel></channel></rss>", "Baker McKenzie", "Luxembourg") == []


# ---------------------------------------------------------------- Satispay (Ashby)

def test_satispay_luxembourg_internship_only():
    jobs = ashby.parse_board(json.loads(_read("ashby_satispay.json.txt")), "Satispay Europe")
    assert [(j["title"], j["location"]) for j in jobs] == [("Finance Intern", "Luxembourg, Luxembourg")]  # Milan et postes seniors écartés
    assert jobs[0]["url"].startswith("https://jobs.ashbyhq.com/satispay/")


def test_satispay_structure_changed_raises(monkeypatch):
    with pytest.raises(RuntimeError, match="jobs"):
        ashby.parse_board({"results": []}, "Satispay Europe")
    with pytest.raises(RuntimeError, match="jobUrl"):
        ashby.parse_board({"jobs": [{"id": "1", "title": "Intern"}]}, "Satispay Europe")
    assert ashby.parse_board({"jobs": []}, "Satispay Europe") == []
    _get(monkeypatch, ashby, R("x", js=None))
    with pytest.raises(RuntimeError, match="JSON"):
        ashby.fetch_satispay()


# ---------------------------------------------------------------- Stibbe

def test_stibbe_internship_listed():
    jobs = stibbe.parse_page(_read("stibbe_vacancies.html.txt"))
    assert jobs == [{"id": "/careers/luxembourg/vacancies/internship-luxembourg", "title": "Internship Luxembourg",
                     "location": "Luxembourg", "url": "https://www.stibbe.com/careers/luxembourg/vacancies/internship-luxembourg",
                     "entity": "Stibbe"}]


def test_stibbe_structure_changed_raises_and_empty_ok():
    with pytest.raises(RuntimeError, match="view-vacancy-overview"):
        stibbe.parse_page("<html><body>Maintenance</body></html>")
    with pytest.raises(RuntimeError, match="sans lien"):
        stibbe.parse_page('<div class="view-vacancy-overview"><div class="views-row"><p>x</p></div></div>')
    assert stibbe.parse_page('<div class="view-vacancy-overview"><div class="view-content"></div></div>') == []


# ---------------------------------------------------------------- Blue Book

def test_bluebook_one_item_per_session():
    jobs = bluebook.parse_calendar(_read("bluebook_calendar.html.txt"))
    assert [j["id"] for j in jobs] == ["bluebook-2027-03", "bluebook-2027-10"]
    assert "22 July 2026" in jobs[0]["title"] and "12 March 2027" in jobs[1]["title"]
    from scope import in_scope
    assert all(in_scope(j["location"], j["title"]) and bs.is_internship(j["title"]) for j in jobs)


def test_bluebook_structure_changed_raises():
    html = _read("bluebook_calendar.html.txt")
    with pytest.raises(RuntimeError, match="session"):
        bluebook.parse_calendar("<html><body><p>Calendar</p></body></html>")
    broken = html.replace("Applications", "Candidatures", 1)  # une fenêtre en moins que de sessions
    with pytest.raises(RuntimeError, match="fenêtre"):
        bluebook.parse_calendar(broken)


# ---------------------------------------------------------------- iAgora

def test_iagora_parse_internships_only():
    jobs, n, total = iagora.parse_page(_read("iagora_page1.html.txt"))
    assert (n, total) == (5, 151)
    assert [j["id"] for j in jobs] == ["6320706", "6684451", "6693134", "6888888"]  # la ligne « job- » est écartée
    assert jobs[0]["entity"] == "" and jobs[0]["location"] == "Luxembourg"  # « Company not shown » -> entité vide
    assert jobs[3]["entity"] == "Acme Bank SA" and jobs[1]["url"].startswith("https://www.iagora.com/work/en/offer/internship-")


def test_iagora_fetch_paginates_with_crawl_delay(monkeypatch):
    sleeps = []
    monkeypatch.setattr(iagora.time, "sleep", lambda s: sleeps.append(s))
    page = _read("iagora_page1.html.txt")
    page2 = page.replace("6320706", "7000001").replace("6684451", "7000002").replace("6693134", "7000003").replace("6888888", "7000004")
    _get(monkeypatch, iagora, R(page), R(page2), R(page2.replace("7000", "8000")), R(page2.replace("7000", "9000")))
    jobs = iagora.fetch_iagora()
    assert len(jobs) == 16 and sleeps == [iagora.PAUSE] * 3 and iagora.PAUSE >= 10  # 151 offres = 4 pages de 50, Crawl-Delay 10


def test_iagora_structure_changed_raises(monkeypatch):
    monkeypatch.setattr(iagora.time, "sleep", lambda s: None)
    _get(monkeypatch, iagora, R("<html><body><p>Maintenance</p></body></html>"))
    with pytest.raises(RuntimeError, match="aucune ligne"):
        iagora.fetch_iagora()
    with pytest.raises(RuntimeError, match="sans lien"):
        iagora.parse_page('<div id="offer-list"><div class="listings-row"><p>x</p></div></div>')


# ---------------------------------------------------------------- registre et base silencieuse

NAMES = {"iAgora", "Ogier Luxembourg", "Baker McKenzie Luxembourg", "Satispay Europe", "Stibbe Luxembourg",
         "Commission européenne (Blue Book)"}


def test_registry_has_new_sources_and_iagora_is_aggregator():
    from bank_sources import SOURCES
    assert NAMES <= set(SOURCES) and all(callable(SOURCES[n]) for n in NAMES)
    assert "iAgora" in dedup.AGGREGATORS and dedup.AGGREGATORS <= set(SOURCES)
    assert not (NAMES - {"iAgora"}) & dedup.AGGREGATORS  # seuls les agrégateurs sont traités en dernier
    assert len(set(SOURCES)) == len(SOURCES)


def test_new_source_first_run_is_silent_then_new_offer_alerts(monkeypatch):
    out = []
    monkeypatch.setattr(bs, "send_telegram_message", lambda text, **k: out.append(text) or True)
    monkeypatch.setattr(bs, "record_health", lambda *a, **k: None)
    monkeypatch.setattr(bs, "record_raw_count", lambda *a, **k: None)
    monkeypatch.setattr(bs, "_watch", lambda *a: None)
    monkeypatch.setattr(bs.time, "sleep", lambda s: None)
    known = {}
    jobs = ashby.parse_board(json.loads(_read("ashby_satispay.json.txt")), "Satispay Europe")
    assert bs.process_bank(known, "Satispay Europe", lambda: jobs) == 0 and out == []  # clé absente de known : base silencieuse
    assert known["Satispay Europe"] == [j["id"] for j in jobs]
    new = jobs + [dict(jobs[0], id="new-1", title="Risk Intern")]
    assert bs.process_bank(known, "Satispay Europe", lambda: new) == 1 and len(out) == 1
