"""Tests hors reseau des sources DWS, Swiss Life AM, Waystone, Cargolux, PayPal :
stage LU retenu, structure cassee -> leve, non-stage / hors LU ecarte."""
import pytest

from sources import cargolux, dws, paypal, swisslifeam, waystone


class R:
    def __init__(self, text="", body=None, status=200):
        self.text, self._body, self.status_code = text, body, status

    def json(self):
        if self._body is None:
            raise ValueError("pas de JSON")
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)


def _get(monkeypatch, mod, resp):
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: resp)


# ---------------------------------------------------------------- DWS

def _sitemap(*slugs):
    base = "https://www.dws-earlycareers.groupgti.com"
    return "<urlset>" + "".join(f"<url><loc>{base}/roles/{s}</loc></url>" for s in slugs) + "</urlset>"


def test_dws_lu_internship_kept_others_dropped(monkeypatch):
    _get(monkeypatch, dws, R(_sitemap(
        "2027-spring-internship---legal---luxembourg",
        "2027-spring-internship---legal---frankfurt",
        "graduate-p-a-c-e-program---luxembourg",
        "senior-analyst---luxembourg",
        "internal-audit-manager---luxembourg")))
    out = dws.fetch_dws()
    assert [j["id"] for j in out] == ["2027-spring-internship---legal---luxembourg"]
    assert out[0]["title"] == "2027 Spring Internship - Legal"


def test_dws_broken_raises(monkeypatch):
    _get(monkeypatch, dws, R("<urlset><url><loc>https://www.dws-earlycareers.groupgti.com/about</loc></url></urlset>"))
    with pytest.raises(RuntimeError, match="roles"):
        dws.fetch_dws()


# ---------------------------------------------------------------- Swiss Life AM

def _card(uuid, title, loc):
    return (f'<a class="job" href="https://jobs.swisslife-am.com/offene-stellen/x/{uuid}">'
            f"<h2>{title}</h2><span>{loc}</span></a>")


U1, U2, U3 = ("11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222",
              "33333333-3333-3333-3333-333333333333")


def test_swisslifeam_lu_internship_kept_others_dropped(monkeypatch):
    html = (_card(U1, "Praktikum Asset Management", "Luxembourg, Luxemburg")
            + _card(U2, "Intern Real Estate", "Paris, Frankreich")
            + _card(U3, "Portfolio Manager", "Luxembourg, Luxemburg"))
    _get(monkeypatch, swisslifeam, R(html))
    out = swisslifeam.fetch_swisslifeam()
    assert [j["id"] for j in out] == [U1]


def test_swisslifeam_broken_raises(monkeypatch):
    _get(monkeypatch, swisslifeam, R("<html><div class='x'>rien</div></html>"))
    with pytest.raises(RuntimeError, match="a.job"):
        swisslifeam.fetch_swisslifeam()


# ---------------------------------------------------------------- Waystone

def _w(i, name, city, state):
    return {"id": i, "jobOpeningName": name, "location": {"city": city, "state": state}}


def test_waystone_lu_internship_kept_others_dropped(monkeypatch):
    res = [_w("1", "Fund Accounting Intern", "Luxembourg", "Luxembourg"),
           _w("2", "Compliance Intern", "Dublin", "Ireland"),
           _w("3", "Fund Administrator", "Luxembourg", "Luxembourg")]
    _get(monkeypatch, waystone, R(body={"meta": {"totalCount": 3}, "result": res}))
    out = waystone.fetch_waystone()
    assert [j["id"] for j in out] == ["1"]
    assert out[0]["url"].endswith("/careers/1")


def test_waystone_broken_raises(monkeypatch):
    _get(monkeypatch, waystone, R(body={"meta": {"totalCount": 2}, "result": [_w("1", "x", "Luxembourg", "Luxembourg")]}))
    with pytest.raises(RuntimeError):
        waystone.fetch_waystone()
    _get(monkeypatch, waystone, R(body={"rows": []}))
    with pytest.raises(RuntimeError, match="schema"):
        waystone.fetch_waystone()


def test_waystone_zero_is_legit(monkeypatch):
    _get(monkeypatch, waystone, R(body={"meta": {"totalCount": 0}, "result": []}))
    assert waystone.fetch_waystone() == []


# ---------------------------------------------------------------- Cargolux

def test_cargolux_internship_kept_others_dropped(monkeypatch):
    import banks_scanner
    jobs = [{"id": 1, "title": "Cargo Operations Intern", "location": "Luxembourg", "url": "u1"},
            {"id": 2, "title": "Pilot", "location": "Luxembourg", "url": "u2"},
            {"id": 3, "title": "Apprentice Mechanic", "location": "Luxembourg", "url": "u3"}]
    seen = {}
    monkeypatch.setattr(banks_scanner, "fetch_oracle_ce", lambda *a: seen.setdefault("args", a) and jobs)
    out = cargolux.fetch_cargolux()
    assert [j["id"] for j in out] == ["1"]
    assert seen["args"] == ("cargolux-iajigs.fa.ocs.oraclecloud.com", "CargoluxGroundStaff", "300000000470365")


def test_cargolux_broken_propagates(monkeypatch):
    import banks_scanner

    def boom(*a):
        raise RuntimeError("API modifiee")
    monkeypatch.setattr(banks_scanner, "fetch_oracle_ce", boom)
    with pytest.raises(RuntimeError):
        cargolux.fetch_cargolux()


# ---------------------------------------------------------------- PayPal

def _p(i, name, locs=("Luxembourg, Luxembourg",)):
    return {"id": i, "name": name, "locations": list(locs)}


def test_paypal_internship_kept_others_dropped(monkeypatch):
    pos = [_p(1, "Risk Intern"), _p(2, "Senior Engineer"), _p(3, "Apprentice Analyst (alternance)")]
    _get(monkeypatch, paypal, R(body={"data": {"positions": pos, "count": 3}}))
    assert [j["id"] for j in paypal.fetch_paypal()] == ["1"]


def test_paypal_paginates(monkeypatch):
    pages = {0: [_p(1, "Risk Intern")], 1: [_p(2, "Finance Intern")]}
    monkeypatch.setattr(paypal.requests, "get",
                        lambda url, params=None, **k: R(body={"data": {"positions": pages.get(params["start"], []), "count": 2}}))
    assert [j["id"] for j in paypal.fetch_paypal()] == ["1", "2"]


def test_paypal_broken_raises(monkeypatch):
    _get(monkeypatch, paypal, R(body={"data": {"count": 1}}))
    with pytest.raises(RuntimeError, match="schema"):
        paypal.fetch_paypal()
