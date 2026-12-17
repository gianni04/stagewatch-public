"""Tests hors reseau des sources Ayvens, Tenaris, PwC (site Experienced) :
stage LU retenu, non-stage / hors LU ecartes, structure cassee -> leve."""
import json
import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "sources"))

from sources import ayvens, tenaris  # noqa: E402
import pwc  # noqa: E402


class Resp:
    def __init__(self, status=200, data=None, text=None):
        self.status_code = status
        self._data = data
        self.text = text if text is not None else (json.dumps(data) if data is not None else "")
        self.headers = {"Content-Type": "application/json"}

    def json(self):
        if self._data is None:
            raise ValueError("pas de JSON")
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)


def _post(path, title, req, loc="Strassen, Luxembourg"):
    return {"title": title, "externalPath": path, "locationsText": loc, "bulletFields": [req]}


# ---------------------------------------------------------------- Ayvens

AY_FACETS = [
    {"facetParameter": "locationCountry", "values": [{"id": "LU1", "descriptor": "Luxembourg"}, {"id": "FR1", "descriptor": "France"}]},
    {"facetParameter": "workerSubType", "values": [{"id": "INT1", "descriptor": "Intern (Fixed Term) (Trainee)"},
                                                   {"id": "REG", "descriptor": "Regular"}]},
]


def _ayvens(monkeypatch, postings, interns=(), facets=AY_FACETS):
    def post(self, url, json=None, **k):
        a = json["appliedFacets"]
        if json["limit"] == 1:
            return Resp(200, {"jobPostings": [], "total": 0, "facets": facets})
        rows = [p for p in postings if "workerSubType" not in a or p["externalPath"] in interns]
        return Resp(200, {"jobPostings": rows, "total": len(rows)})
    monkeypatch.setattr(requests.Session, "post", post)


def test_ayvens_intern_by_title_and_subtype(monkeypatch):
    posts = [
        _post("/job/Strassen/Intern-Risk_JR001", "Risk Intern", "JR001"),
        _post("/job/Strassen/Data-Analyst_JR002", "Data Analyst", "JR002"),
        _post("/job/Strassen/Fleet-Controller_JR003", "Fleet Controller", "JR003"),
        _post("/job/Paris/Stage-Finance_JR004", "Stage Finance", "JR004", "Paris, France"),
    ]
    _ayvens(monkeypatch, posts, interns={"/job/Strassen/Data-Analyst_JR002"})
    out = ayvens.fetch_ayvens()
    assert [j["id"] for j in out] == ["JR001", "JR002"]
    assert out[1]["title"] == "Stage - Data Analyst"
    assert out[0]["url"] == "https://ayvens.wd3.myworkdayjobs.com/AyvensCareers/job/Strassen/Intern-Risk_JR001"


def test_ayvens_no_internship_returns_empty(monkeypatch):
    _ayvens(monkeypatch, [_post("/job/Strassen/X_JR010", "Fleet Controller", "JR010")])
    assert ayvens.fetch_ayvens() == []


def test_ayvens_broken_raises(monkeypatch):
    monkeypatch.setattr(requests.Session, "post", lambda self, url, **k: Resp(200, {"unexpected": 1}))
    with pytest.raises(RuntimeError, match="schema"):
        ayvens.fetch_ayvens()
    _ayvens(monkeypatch, [], facets=[])
    with pytest.raises(RuntimeError, match="Luxembourg"):
        ayvens.fetch_ayvens()


# ---------------------------------------------------------------- Tenaris

def _row(title, loc, oid):
    return (f'<tr class="data-row"><td><a href="/job/Luxembourg-{title.replace(" ", "-")}/{oid}/" class="jobTitle-link">{title}</a>'
            f'<span class="jobLocation">{loc}</span></td></tr>')


def _tenaris(monkeypatch, text, status=200):
    monkeypatch.setattr(tenaris.requests.Session, "get", lambda self, *a, **k: Resp(status, text=text))


def test_tenaris_internship_kept_others_dropped(monkeypatch):
    html = ('<div>Results 1 - 4 of <b>4</b></div>' + _row("Finance Intern", "Luxembourg, Luxembourg", "1001")
            + _row("Reporting Specialist", "Luxembourg, Luxembourg", "1002")
            + _row("Intern Treasury", "Buenos Aires, Argentina", "1003")
            + _row("Working Student Tax", "Luxembourg, Luxembourg", "1004"))
    _tenaris(monkeypatch, html)
    out = tenaris.fetch_tenaris()
    assert [j["id"] for j in out] == ["1001"]
    assert out[0]["url"].startswith("https://recruitment.tenaris.com/job/")


def test_tenaris_noresults_empty_and_broken_raises(monkeypatch):
    _tenaris(monkeypatch, '<div id="noresults">No jobs</div>')
    assert tenaris.fetch_tenaris() == []
    _tenaris(monkeypatch, "<html><body>maintenance</body></html>")
    with pytest.raises(RuntimeError, match="structure"):
        tenaris.fetch_tenaris()


# ---------------------------------------------------------------- PwC Experienced

def _pwc(monkeypatch, campus, exp, exp_status=200):
    monkeypatch.setattr(pwc.requests, "get", lambda *a, **k: Resp(404, text=""))
    facets = [
        {"facetParameter": "locations", "values": [{"id": pwc.LUX_LOCATION_ID, "descriptor": "Luxembourg"}]},
        {"facetParameter": "workerSubType", "values": [{"id": i, "descriptor": "Intern"} for i in pwc.INTERN_TYPE_IDS]},
    ]

    def post(self, url, json=None, **k):
        if url == pwc.EXP_CXS_JOBS:
            if exp_status != 200:
                return Resp(exp_status, text="")
            return Resp(200, {"jobPostings": exp, "total": len(exp)} if exp is not None else {"oops": 1})
        if json["limit"] == 1:
            return Resp(200, {"jobPostings": [], "total": 0, "facets": facets})
        if "workerSubType" in json["appliedFacets"]:
            return Resp(200, {"jobPostings": [], "total": 0})
        return Resp(200, {"jobPostings": campus, "total": len(campus)})
    monkeypatch.setattr(requests.Session, "post", post)


def _pp(title, n, loc="Luxembourg"):
    city = "Luxembourg" if loc == "Luxembourg" else "Paris"
    return {"title": title, "externalPath": f"/job/{city}/x_{n}", "locationsText": loc, "bulletFields": [f"R{n}"]}


def test_pwc_experienced_internship_kept_and_deduped(monkeypatch):
    campus = [_pp("Audit Intern", 1)]
    exp = [_pp("Tax Internship 2027", 2), _pp("Audit Intern", 1), _pp("Senior Manager", 3), _pp("Stage Advisory", 4, "Paris, France")]
    _pwc(monkeypatch, campus, exp)
    out = pwc.fetch_pwc()
    assert sorted(o["id"] for o in out) == ["R1", "R2"]
    r2 = next(o for o in out if o["id"] == "R2")
    assert r2["url"] == "https://pwc.wd3.myworkdayjobs.com/Global_Experienced_Careers/job/Luxembourg/x_2"


def test_pwc_experienced_broken_raises(monkeypatch):
    _pwc(monkeypatch, [_pp("Audit Intern", 1)], None)
    with pytest.raises(RuntimeError, match="PwC"):
        pwc.fetch_pwc()
    _pwc(monkeypatch, [_pp("Audit Intern", 1)], [], exp_status=500)
    with pytest.raises(requests.HTTPError):
        pwc.fetch_pwc()
