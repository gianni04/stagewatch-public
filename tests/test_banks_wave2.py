"""Vague 2 banques (2026-12) : lecteurs Lever, SmartRecruiters liste plate, Guidecom, Intervieweb, SuccessFactors (vide Mizuho). Aucun réseau."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ats_util  # noqa: E402
import bank_sources  # noqa: E402
import http_util  # noqa: E402
from sources import ats_guidecom, ats_intervieweb, ats_lever, ats_sr_flat, ats_successfactors  # noqa: E402


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self.encoding, self._body = status, "utf-8", body

    @property
    def text(self):
        return self._body if isinstance(self._body, str) else json.dumps(self._body)

    def json(self):
        return json.loads(self._body) if isinstance(self._body, str) else self._body


@pytest.fixture
def net(monkeypatch):
    calls = []

    def install(handler):
        def fake_get(url, params=None, headers=None, timeout=None):
            calls.append((url, params))
            return handler(url, params)
        monkeypatch.setattr(ats_util.requests, "get", fake_get)
        monkeypatch.setattr(ats_util, "PAUSE", 0)
        return calls
    return install


def test_lever_lu_only_and_stage_filter(net):
    data = [
        {"id": "a", "text": "Compliance Intern | SEB Luxembourg", "hostedUrl": "https://jobs.eu.lever.co/seb/a", "country": "LU",
         "categories": {"location": "Luxembourg", "allLocations": ["Luxembourg"]}},
        {"id": "b", "text": "AML Officer", "hostedUrl": "https://jobs.eu.lever.co/seb/b", "country": "LU", "categories": {"location": "Luxembourg"}},
        {"id": "c", "text": "Intern Stockholm", "hostedUrl": "https://jobs.eu.lever.co/seb/c", "country": "SE", "categories": {"location": "Stockholm"}},
        {"id": "d", "text": "Multi-site Intern", "hostedUrl": "https://jobs.eu.lever.co/seb/d", "country": "SE",
         "categories": {"location": "Stockholm", "allLocations": ["Stockholm", "Luxembourg"]}},
    ]
    calls = net(lambda u, p: Resp(data))
    assert [j["id"] for j in ats_lever.list_lever("api.eu.lever.co", "seb", "SEB")] == ["a", "b", "d"]
    assert [j["id"] for j in ats_lever.fetch_lever("api.eu.lever.co", "seb", "SEB")] == ["a", "d"]
    assert calls[0] == ("https://api.eu.lever.co/v0/postings/seb", {"mode": "json"})


def test_lever_schema_errors(net):
    net(lambda u, p: Resp({"error": "x"}))
    with pytest.raises(RuntimeError):
        ats_lever.list_lever("api.eu.lever.co", "seb", "SEB")
    net(lambda u, p: Resp([{"id": "z"}]))
    with pytest.raises(RuntimeError):
        ats_lever.list_lever("api.eu.lever.co", "seb", "SEB")
    net(lambda u, p: Resp("", 404))
    with pytest.raises(RuntimeError):
        ats_lever.list_lever("api.eu.lever.co", "seb", "SEB")


def sr_row(i, title, loc):
    return (f'<li class="opening-job job column wide-1of2"><a href="https://jobs.smartrecruiters.com/Co/{i}-x" class="link--block details">'
            f'<h4 class="details-title">{title}</h4><ul class="job-list"><li class="job-desc">{loc}</li><li class="job-desc">Finance</li></ul></a></li>')


SR_PAGINATION = '<li class="opening-job job column sr-nojs"><ul class="list--dotted"><li>Previous page</li></ul></li>'


def test_sr_flat_parse_ignores_pagination_row():
    html = sr_row(1, "Credit &amp; Risk Intern", "Luxembourg, Luxembourg") + sr_row(2, "Dev", "Dublin, Ireland") + SR_PAGINATION
    jobs = ats_sr_flat.parse_sr_flat(html)
    assert [(j["id"], j["title"], j["location"]) for j in jobs] == [("1", "Credit & Risk Intern", "Luxembourg, Luxembourg"), ("2", "Dev", "Dublin, Ireland")]
    with pytest.raises(RuntimeError):  # ligne d'offre sans lieu lisible
        ats_sr_flat.parse_sr_flat('<li class="opening-job job"><a href="https://jobs.smartrecruiters.com/Co/9-x"><span>?</span></a></li>')


def test_sr_flat_list_paginates_and_filters(net):
    first = ('<div class="openings-body js-openings" data-more="/CO/api/more">' + sr_row(1, "Risk Intern", "Luxembourg, Luxembourg")
             + sr_row(2, "Dev", "Dublin, Ireland") + "</div>")
    more = {1: sr_row(3, "Treasury Intern", "Luxembourg, Luxembourg"), 2: ""}
    calls = net(lambda u, p: Resp(first if u.endswith("/Co/") else more[p["page"]]))
    assert [j["id"] for j in ats_sr_flat.list_sr_flat("Co", "X")] == ["1", "3"]
    assert [j["id"] for j in ats_sr_flat.fetch_sr_flat("Co", "X")] == ["1", "3"]
    assert calls[0][1] == {"search": "Luxembourg"}
    with pytest.raises(RuntimeError):
        net(lambda u, p: Resp("<html>autre</html>"))
        ats_sr_flat.list_sr_flat("Co", "X")


def guide_card(i, title, loc):
    return (f'<div class="row overviewRow " style=""><div class="col-md-4"><div class="card"><a class="card-title-a"\n'
            f'href="https://jobs.guidecom.de/jobportal/p/viewAusschreibung/{i}.html">\n<h5 class="card-title liste-ausschreibung-titel">{title}</h5></a></div>'
            f'<standorte class="not-visible">{loc}</standorte></div></div>')


def test_guidecom_parse_and_stage_filter(net):
    html = ('<div class="container" id="container-ausschreibungen">' + guide_card("2026-1", "Praktikum Fund Accounting (m/w/d)", "Luxemburg")
            + guide_card("2026-2", "Analyst", "Frankfurt, Luxemburg") + guide_card("2026-3", "Praktikum Berlin", "Berlin") + "</div><footer></footer>")
    net(lambda u, p: Resp(html))
    assert [j["id"] for j in ats_guidecom.list_guidecom("p", "H")] == ["2026-1", "2026-2"]
    assert [j["id"] for j in ats_guidecom.fetch_guidecom("p", "H")] == ["2026-1"]
    assert ats_guidecom.parse_guidecom('<div id="container-ausschreibungen"></div>', "p", "H") == []
    with pytest.raises(RuntimeError):
        ats_guidecom.parse_guidecom("<html>login</html>", "p", "H")
    with pytest.raises(RuntimeError):
        ats_guidecom.parse_guidecom('<div id="container-ausschreibungen"><div class="row overviewRow "><b>x</b></div></div></body>', "p", "H")


def test_intervieweb_lu_filter(net):
    data = [{"id": 1, "title": "Stage Treasury", "url": "u1", "city": "Luxembourg", "nation": "Lussemburgo", "location": "Luxembourg"},
            {"id": 2, "title": "Stage Milano", "url": "u2", "city": "Milano", "nation": "Italia", "location": "Milano"},
            {"id": 3, "title": "Analyst", "url": "u3", "city": None, "nation": "Luxembourg", "location": None}]
    calls = net(lambda u, p: Resp(data))
    assert [j["id"] for j in ats_intervieweb.list_intervieweb("h.intervieweb.it", "d", "k", "M")] == ["1", "3"]
    assert [j["id"] for j in ats_intervieweb.fetch_intervieweb("h.intervieweb.it", "d", "k", "M")] == ["1"]
    assert calls[0][1]["format"] == "json_en"
    net(lambda u, p: Resp({"x": 1}))
    with pytest.raises(RuntimeError):
        ats_intervieweb.list_intervieweb("h", "d", "k", "M")


def test_successfactors_mizuho_empty_message():
    assert ats_successfactors.parse_successfactors("<p>Search results. There are currently no open positions.</p>", "h", "N")[0] == []
    with pytest.raises(RuntimeError):
        ats_successfactors.parse_successfactors("<html>autre</html>", "h", "N")


def test_registry_wave2_banks_and_workday_routing():
    names = ["SEB Luxembourg", "RiverBank Luxembourg", "MUFG Investor Services Luxembourg", "Hauck Aufhäuser Lampe Luxembourg",
             "Mediobanca International (Luxembourg)", "Riverty Bank Luxembourg", "Mizuho Luxembourg", "Brown Brothers Harriman Luxembourg", "Rakuten Europe Bank"]
    for n in names:
        assert callable(bank_sources.SOURCES[n]), n
    assert {n for n in names if http_util.source_uses_workday(bank_sources.SOURCES[n])} == {"Brown Brothers Harriman Luxembourg", "Rakuten Europe Bank"}
