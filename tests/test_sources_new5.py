"""Tests hors reseau des sources Workday Ardian, Wellington, Linklaters, Invesco :
stage LU retenu, CDI / hors LU ecartes, structure cassee -> leve."""
import pytest
import requests

from sources import ardian, invesco, linklaters, wellington

ROBOTS = "User-agent: *\nAllow: /\nDisallow: /refreshFacet/\n"


class R:
    def __init__(self, text="", body=None, status=200):
        self.text, self._body, self.status_code = text, body, status

    def json(self):
        if self._body is None:
            raise ValueError("pas de JSON")
        return self._body


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)


def _post(title, loc, path, bullets=None):
    p = {"title": title, "locationsText": loc, "externalPath": path}
    if bullets is not None:
        p["bulletFields"] = bullets
    return p


def _wire(monkeypatch, pages, robots=ROBOTS):
    """pages : {site: [postings]} ; renvoie la liste des corps POST recus."""
    sent = []

    def get(self, url, **kw):
        return R(text=robots)

    def post(self, url, json=None, **kw):
        site = url.split("/jobs")[0].rsplit("/", 1)[1]
        sent.append((site, json))
        allp = pages[site]
        if isinstance(allp, R):
            return allp
        chunk = allp[json["offset"]:json["offset"] + json["limit"]]
        return R(body={"total": len(allp), "jobPostings": chunk})

    monkeypatch.setattr(requests.Session, "get", get)
    monkeypatch.setattr(requests.Session, "post", post)
    return sent


# ---------------------------------------------------------------- Ardian

def test_ardian_lu_intern_kept_others_dropped(monkeypatch):
    _wire(monkeypatch, {"ArdianCareers": [
        _post("Infrastructure Intern - Luxembourg - March 2027", "Luxembourg",
              "/job/Luxembourg/Infra-Intern_JR1002223"),
        _post("Fund Finance Stage - Mars 2027 I Paris", "Paris", "/job/Paris/Stage_JR1002106"),
        _post("Senior Associate - Luxembourg", "Luxembourg", "/job/Luxembourg/Senior_JR1000001"),
        _post("Alternance Finance - Luxembourg", "Luxembourg", "/job/Luxembourg/Alt_JR1000002"),
    ]})
    out = ardian.fetch_ardian()
    assert [j["id"] for j in out] == ["JR1002223"]
    assert out[0]["url"] == ("https://ardian.wd103.myworkdayjobs.com/ArdianCareers"
                             "/job/Luxembourg/Infra-Intern_JR1002223")


def test_ardian_broken_raises(monkeypatch):
    _wire(monkeypatch, {"ArdianCareers": R(body={"unexpected": 1})})
    with pytest.raises(RuntimeError, match="schema"):
        ardian.fetch_ardian()


# ---------------------------------------------------------------- Wellington

def test_wellington_lu_intern_kept_others_dropped(monkeypatch):
    _wire(monkeypatch, {"External": [
        _post("Compliance Internship - Luxembourg", "Luxembourg, Luxembourg",
              "/job/Luxembourg-Luxembourg/Compliance-Internship---Luxembourg_R94939-3", ["R94939"]),
        _post("Senior Fund Controller", "Luxembourg, Luxembourg",
              "/job/Luxembourg-Luxembourg/Senior-Fund-Controller_R94277-1", ["R94277"]),
        _post("Summer Intern", "Boston, MA, United States", "/job/Boston/Intern_R90000-1", ["R90000"]),
        _post("Summer Intern, Funds", "2 Locations", "/job/Boston-MA-United-States/Intern_R90001-1", ["R90001"]),
    ]})
    out = wellington.fetch_wellington()
    assert [j["id"] for j in out] == ["R94939"]


def test_wellington_total_mismatch_raises(monkeypatch):
    def post(self, url, json=None, **kw):
        return R(body={"total": 5, "jobPostings": []})

    monkeypatch.setattr(requests.Session, "get", lambda self, url, **kw: R(text=ROBOTS))
    monkeypatch.setattr(requests.Session, "post", post)
    with pytest.raises(RuntimeError, match="total"):
        wellington.fetch_wellington()


# ---------------------------------------------------------------- Linklaters

def test_linklaters_lu_intern_kept_others_dropped(monkeypatch):
    _wire(monkeypatch, {"Linklaters": [
        _post("Legal Intern - Litigation as from July 2027", "Luxembourg",
              "/job/Luxembourg/Legal-Intern_R00015166", ["R00015166"]),
        _post("Legal Intern Luxembourg - 6-month internship", "2 Locations",
              "/job/Luxembourg/Legal-Intern-Luxembourg_R00003880", ["R00003880"]),
        _post("Legal Intern", "2 Locations", "/job/Frankfurt/Legal-Intern_R00000007", ["R00000007"]),
        _post("Investment Funds Lawyer", "Luxembourg", "/job/Luxembourg/Lawyer_R00015867", ["R00015867"]),
    ]})
    out = linklaters.fetch_linklaters()
    assert sorted(j["id"] for j in out) == ["R00003880", "R00015166"]


def test_linklaters_broken_raises(monkeypatch):
    _wire(monkeypatch, {"Linklaters": [{"title": "Legal Intern", "locationsText": "Luxembourg"}]})
    with pytest.raises(RuntimeError, match="incomplete"):
        linklaters.fetch_linklaters()


# ---------------------------------------------------------------- Invesco

def test_invesco_two_sites_lu_intern_kept(monkeypatch):
    sent = _wire(monkeypatch, {
        "IVZ": [_post("Senior Controller", "Luxembourg, Luxembourg", "/job/L/Senior_R-15497", ["R-15497"])],
        "IVZearlycareers": [
            _post("Summer Internship", "Luxembourg, Luxembourg", "/job/L/Summer_R-16000", ["R-16000"]),
            _post("Summer Internship", "London, United Kingdom", "/job/London/Summer_R-16001", ["R-16001"]),
            _post("Fixed-Term Intern", "Luxembourg, Luxembourg", "/job/L/Fixed_R-16002", ["R-16002"]),
        ]})
    out = invesco.fetch_invesco()
    assert [j["id"] for j in out] == ["R-16000", "R-16002"]  # « Fixed-Term Intern » est un stage : règle centrale
    assert out[0]["url"].startswith("https://invesco.wd1.myworkdayjobs.com/IVZearlycareers/")
    assert {s for s, _ in sent} == {"IVZ", "IVZearlycareers"}


def test_invesco_empty_valid_list_is_ok(monkeypatch):
    _wire(monkeypatch, {"IVZ": [], "IVZearlycareers": []})
    assert invesco.fetch_invesco() == []


def test_invesco_broken_raises(monkeypatch):
    _wire(monkeypatch, {"IVZ": R(status=500), "IVZearlycareers": []})
    with pytest.raises(RuntimeError, match="HTTP 500"):
        invesco.fetch_invesco()


def test_robots_disallow_raises(monkeypatch):
    _wire(monkeypatch, {"IVZ": [], "IVZearlycareers": []},
          robots="User-agent: *\nDisallow: /wday/\n")
    with pytest.raises(RuntimeError, match="BLOQUE"):
        invesco.fetch_invesco()


def test_multi_location_lu_path_gets_recognised_location(monkeypatch):
    import banks_scanner
    from scope import is_luxembourg
    _wire(monkeypatch, {"Linklaters": [
        _post("Legal Intern Luxembourg - 6-month internship", "2 Locations",
              "/job/Luxembourg/Legal-Intern-Luxembourg_R00003880", ["R00003880"]),
    ]})
    (job,) = linklaters.fetch_linklaters()
    assert job["location"] == "2 Locations, Luxembourg"
    assert is_luxembourg(job["location"])
    assert banks_scanner.job_in_scope(job)
