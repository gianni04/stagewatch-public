"""Lecteurs ATS génériques (sources/ats_*.py) : fixtures locales et faux requests, aucun réseau."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ats_util  # noqa: E402
import bank_sources  # noqa: E402
import http_util  # noqa: E402
from sources import (ats_ashby, ats_greenhouse, ats_jobvite, ats_oracle, ats_smartrecruiters,  # noqa: E402
                     ats_successfactors, ats_talentbrew, ats_workable, ats_workday)

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def fixture(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self.encoding = status, "utf-8"
        self._body = body

    @property
    def text(self):
        return self._body if isinstance(self._body, str) else json.dumps(self._body)

    def json(self):
        if isinstance(self._body, str):
            return json.loads(self._body)
        return self._body


@pytest.fixture
def net(monkeypatch):
    """net(handler) : handler(url, params, body) -> Resp ; enregistre les appels."""
    calls = []

    def install(handler):
        def fake_get(url, params=None, headers=None, timeout=None):
            calls.append((url, params, None))
            return handler(url, params, None)

        def fake_post(url, json=None, headers=None, timeout=None):
            calls.append((url, None, json))
            return handler(url, None, json)
        monkeypatch.setattr(ats_util.requests, "get", fake_get)
        monkeypatch.setattr(ats_util.requests, "post", fake_post)
        monkeypatch.setattr(ats_util, "PAUSE", 0)
        return calls
    return install


def test_greenhouse_lu_fr_and_title_filter(net):
    jobs = {"jobs": [
        {"id": 1, "title": "Fund Finance Intern", "location": {"name": "Luxembourg"}, "absolute_url": "https://x/1"},
        {"id": 2, "title": "Associate, Fund Finance", "location": {"name": "Luxembourg"}, "absolute_url": "https://x/2"},
        {"id": 3, "title": "Summer Intern", "location": {"name": "Stockholm, Sweden"}, "absolute_url": "https://x/3"},
        {"id": 4, "title": "Stagiaire Risques", "location": {"name": "Paris, France"}, "absolute_url": "https://x/4"}]}
    calls = net(lambda u, p, b: Resp(jobs))
    assert [j["id"] for j in ats_greenhouse.list_greenhouse("tok", "E")] == ["1", "2", "4"]
    out = ats_greenhouse.fetch_greenhouse("tok", "Permira")
    assert [j["id"] for j in out] == ["1", "4"] and out[0]["entity"] == "Permira" and out[0]["url"] == "https://x/1"
    assert calls[0][0] == "https://boards-api.greenhouse.io/v1/boards/tok/jobs"


def test_greenhouse_empty_board_ok_and_broken_raises(net):
    net(lambda u, p, b: Resp({"jobs": []}))
    assert ats_greenhouse.fetch_greenhouse("tok", "E") == []
    net(lambda u, p, b: Resp({"oops": 1}))
    with pytest.raises(RuntimeError):
        ats_greenhouse.fetch_greenhouse("tok", "E")
    net(lambda u, p, b: Resp({"jobs": [{"id": 1, "title": "x"}]}))
    with pytest.raises(RuntimeError):
        ats_greenhouse.fetch_greenhouse("tok", "E")
    net(lambda u, p, b: Resp("", 503))
    with pytest.raises(RuntimeError):
        ats_greenhouse.fetch_greenhouse("tok", "E")


def test_ashby_secondary_location_and_unlisted(net):
    data = {"jobs": [
        {"id": "a", "title": "Compliance Intern", "location": "Milan, Italy", "secondaryLocations": [{"location": "Luxembourg, Luxembourg"}],
         "jobUrl": "https://j/a", "isListed": True},
        {"id": "b", "title": "Finance Intern", "location": "Luxembourg, Luxembourg", "secondaryLocations": [], "jobUrl": "https://j/b", "isListed": False},
        {"id": "c", "title": "Data Intern", "location": "Milan, Italy", "secondaryLocations": [], "jobUrl": "https://j/c", "isListed": True},
        {"id": "d", "title": "Legal Counsel", "location": "Luxembourg, Luxembourg", "secondaryLocations": [], "jobUrl": "https://j/d"}]}
    net(lambda u, p, b: Resp(data))
    assert [j["id"] for j in ats_ashby.list_ashby("sat", "S")] == ["a", "d"]
    assert [j["id"] for j in ats_ashby.fetch_ashby("sat", "S")] == ["a"]
    net(lambda u, p, b: Resp({"x": []}))
    with pytest.raises(RuntimeError):
        ats_ashby.fetch_ashby("sat", "S")


def test_workable_pagination_and_country(net):
    def handler(u, p, body):
        if body.get("token") == "T2":
            return Resp({"results": [{"shortcode": "BBB", "title": "Intern Compliance", "location": {"city": "Neudorf", "country": "Luxembourg", "countryCode": "LU"}}]})
        return Resp({"results": [{"shortcode": "AAA", "title": "Intern Athens", "location": {"city": "Athens", "country": "Greece", "countryCode": "GR"}}],
                     "nextPage": "T2"})
    calls = net(handler)
    out = ats_workable.fetch_workable("eurobank", "Eurobank")
    assert [j["id"] for j in out] == ["BBB"] and out[0]["url"] == "https://apply.workable.com/eurobank/j/BBB/" and len(calls) == 2
    net(lambda u, p, b: Resp({"nope": 1}))
    with pytest.raises(RuntimeError):
        ats_workable.fetch_workable("eurobank", "E")


def test_smartrecruiters_fragment_and_empty_and_broken():
    jobs = ats_smartrecruiters.parse_smartrecruiters(fixture("ats_sr_lu.html.txt"), "Wavestone1", "Wavestone Luxembourg")
    assert len(jobs) == 3 and all("Luxembourg" in j["location"] for j in jobs)
    assert jobs[0]["id"] == "744000166418215" and jobs[0]["title"].startswith("Cybersecurity and AI junior Consultant")
    assert [j["id"] for j in ats_util.stages(jobs)] == ["744000166418879", "744000166416170"]
    assert ats_smartrecruiters.parse_smartrecruiters("<p>No jobs found matching your search criteria</p>", "W", "W") == []
    with pytest.raises(RuntimeError):
        ats_smartrecruiters.parse_smartrecruiters("<html>autre page</html>", "W", "W")


def test_smartrecruiters_ignores_foreign_groups():
    foreign = fixture("ats_sr_lu.html.txt").replace("Leideleng, Luxembourg", "Casablanca, Morocco").replace("Leudelange, Luxembourg", "Paris, France")
    locs = {j["location"] for j in ats_smartrecruiters.parse_smartrecruiters(foreign, "W", "W")}
    assert locs == {"Paris, France"}  # Maroc écarté ; la France reste (scope.in_scope tranche ensuite)


def test_jobvite_luxembourg_only_and_structure():
    jobs = ats_jobvite.parse_jobvite(fixture("ats_jobvite_lu.html.txt"), "maplesgroup", "Maples")
    assert len(jobs) == 4 and jobs[0]["url"].startswith("https://jobs.jobvite.com/maplesgroup/job/") and jobs[0]["location"] == "Luxembourg, Luxembourg"
    assert ats_jobvite.parse_jobvite(fixture("ats_jobvite_other.html.txt"), "maplesgroup", "Maples") == []  # lieu inconnu : tout affiché, rien de LU
    with pytest.raises(RuntimeError):
        ats_jobvite.parse_jobvite("<html>cassé</html>", "maplesgroup", "Maples")


def test_talentbrew_two_pages(net):
    pages = {"1": fixture("ats_talentbrew_p1.html.txt"), "2": fixture("ats_talentbrew_p2.html.txt")}
    calls = net(lambda u, p, b: Resp(pages[str(p["p"])]))
    jobs = ats_talentbrew.list_talentbrew("https://careers.aoshearman.com", "/en/search-jobs", "A&O")
    assert len(jobs) == 19 and len(calls) == 2 and all(c[0] == "https://careers.aoshearman.com/en/search-jobs" for c in calls)
    multi = [j for j in jobs if j["id"] == "47426717312"][0]
    assert multi["location"].startswith("Luxembourg") and multi["url"].startswith("https://careers.aoshearman.com/en/job/luxembourg/")
    assert len(ats_talentbrew.fetch_talentbrew("https://careers.aoshearman.com", "/en/search-jobs", "A&O")) == 13
    net(lambda u, p, b: Resp(pages["1"] if p["p"] == 1 else pages["1"].replace('data-current-page="1"', 'data-current-page="2"').replace("data-results-count", "data-x")))
    with pytest.raises(RuntimeError):  # page 2 identique à la 1 : ids en doublon, compte différent du total annoncé
        ats_talentbrew.list_talentbrew("https://careers.aoshearman.com", "/en/search-jobs", "A&O")
    with pytest.raises(RuntimeError):
        ats_talentbrew.parse_talentbrew("<html></html>", "https://x", "A&O")


def wd_page(postings, total=None):
    return {"total": len(postings) if total is None else total, "jobPostings": postings}


def test_workday_multi_locations_and_stage_filter(net):
    postings = [
        {"title": "Summer Intern", "externalPath": "/job/Lux-City/Summer-Intern_JR-1", "locationsText": "Luxembourg", "bulletFields": ["JR-1"]},
        {"title": "Funds Lawyer", "externalPath": "/job/Manchester/Funds-Lawyer_JR-2-1", "locationsText": "2 Locations", "bulletFields": ["JR-2"]},
        {"title": "Intern Operations Luxembourg", "externalPath": "/job/Lux/Intern-Operations-Luxembourg_JR-3", "locationsText": "2 Locations", "bulletFields": ["JR-3"]},
        {"title": "Internship London", "externalPath": "/job/London/Internship_JR-4", "locationsText": "London", "bulletFields": ["JR-4"]}]
    calls = net(lambda u, p, b: Resp(wd_page(postings)))
    jobs = ats_workday.list_workday("h.wd3.myworkdayjobs.com", "t", ["Site"], "Ent")
    assert [j["id"] for j in jobs] == ["JR-1", "JR-3"] and jobs[1]["location"].endswith("Luxembourg")
    assert jobs[0]["url"] == "https://h.wd3.myworkdayjobs.com/Site/job/Lux-City/Summer-Intern_JR-1"
    assert calls[0][2]["searchText"] == "Luxembourg"
    assert [j["id"] for j in ats_workday.fetch_workday("h.wd3.myworkdayjobs.com", "t", ["Site"], "Ent")] == ["JR-1", "JR-3"]
    net(lambda u, p, b: Resp(wd_page(postings, total=9)) if b["offset"] == 0 else Resp(wd_page([], total=9)))
    with pytest.raises(RuntimeError):  # 4 offres lues sur 9 annoncées
        ats_workday.list_workday("h.wd3.myworkdayjobs.com", "t", ["Site"], "Ent")
    net(lambda u, p, b: Resp({"unexpected": 1}))
    with pytest.raises(RuntimeError):
        ats_workday.list_workday("h.wd3.myworkdayjobs.com", "t", ["Site"], "Ent")


def test_oracle_lu_filter_and_empty_catalogue(net):
    def handler(u, p, b):
        kw = "keyword=" in p["finder"]
        rows = [{"Id": 170164, "Title": "2027 | Luxembourg | Off Cycle Internship", "PrimaryLocation": "Luxembourg", "PrimaryLocationCountry": "LU"},
                {"Id": 5, "Title": "Intern Bengaluru", "PrimaryLocation": "Bengaluru", "PrimaryLocationCountry": "IN"}] if kw else []
        return Resp({"items": [{"SiteNumber": "LateralHiring", "TotalJobsCount": 907 if not kw else 2, "requisitionList": rows}]})
    net(handler)
    out = ats_oracle.fetch_goldmansachs()
    assert [j["id"] for j in out] == ["170164"] and out[0]["url"] == "https://higher.gs.com/roles/170164" and out[0]["country"] == "LU"
    net(lambda u, p, b: Resp({"items": [{"SiteNumber": "LateralHiring", "TotalJobsCount": 0, "requisitionList": []}]}))
    with pytest.raises(RuntimeError):
        ats_oracle.fetch_goldmansachs()
    net(lambda u, p, b: Resp({"items": []}))
    with pytest.raises(RuntimeError):
        ats_oracle.fetch_goldmansachs()


def test_successfactors_rows_empty_and_broken():
    jobs, total, n = ats_successfactors.parse_successfactors(fixture("ats_sf_nomura.html.txt"), "careers.nomura.com", "Nomura")
    assert (total, n, len(jobs)) == (1, 1, 1) and jobs[0]["id"] == "1374876200"
    assert jobs[0]["url"] == "https://careers.nomura.com/Nomura/job/Luxembourg-Global-RFPDDQ-Writer-AnalystAssociate-L-1840/1374876200/"
    assert ats_successfactors.parse_successfactors("<p>Your search returned no results.</p>", "h", "N")[0] == []
    with pytest.raises(RuntimeError):
        ats_successfactors.parse_successfactors("<html>autre</html>", "h", "N")


def test_successfactors_pagination(net):
    row = ('<tr class="data-row"><a href="/job/Lux-Intern-{i}/{i}/" class="jobTitle-link">Intern {i}</a>'
           '<span class="jobLocation">Luxembourg, LU</span></tr>')
    pages = {0: "".join(row.format(i=i) for i in range(1, 26)) + "Results <b>1 - 25</b> of <b>27</b>",
             25: "".join(row.format(i=i) for i in range(26, 28)) + "Results <b>26 - 27</b> of <b>27</b>"}
    net(lambda u, p, b: Resp(pages[p["startrow"]]))
    assert len(ats_successfactors.list_successfactors("jobs.x.com", "", "X")) == 27


def test_registry_entries_and_workday_routing():
    names = ["Goldman Sachs Luxembourg", "A&O Shearman Luxembourg", "Wavestone Luxembourg", "Mirabaud Luxembourg", "Maples Group Luxembourg",
             "Permira", "EQT", "Eurobank Private Bank Luxembourg", "Satispay Europe", "Barclays Luxembourg", "Bank of America Luxembourg",
             "Nomura Luxembourg", "Swiss Re Luxembourg", "SIX Luxembourg"]
    for n in names:
        assert callable(bank_sources.SOURCES[n]), n
    wd = {n for n in names if http_util.source_uses_workday(bank_sources.SOURCES[n])}
    assert wd == {"Barclays Luxembourg", "Bank of America Luxembourg"}


def test_recruitee_lu_fr_stage_filter_and_schema(net):
    from sources import ats_recruitee
    offers = {"offers": [
        {"id": 1, "title": "Finance Intern", "careers_url": "https://x/o/1", "location": "Leudelange, Luxembourg, Luxembourg", "country_code": "LU", "status": "published"},
        {"id": 2, "title": "QA Engineer", "careers_url": "https://x/o/2", "location": "Leudelange, Luxembourg", "country_code": "LU", "status": "published"},
        {"id": 3, "title": "Off-Cycle Intern", "careers_url": "https://x/o/3", "location": "Amsterdam, Netherlands", "country_code": "NL", "status": "published"},
        {"id": 4, "title": "Stagiaire Risques", "careers_url": "https://x/o/4", "location": "Paris", "country_code": "FR", "status": "draft"}]}
    calls = net(lambda u, p, b: Resp(offers))
    assert [j["id"] for j in ats_recruitee.list_recruitee("apply.x.com", "E")] == ["1", "2"]  # NL écarté, brouillon écarté
    out = ats_recruitee.fetch_recruitee("apply.x.com", "Finologee")
    assert [j["id"] for j in out] == ["1"] and out[0]["entity"] == "Finologee" and out[0]["url"] == "https://x/o/1"
    assert calls[0][0] == "https://apply.x.com/api/offers/"
    net(lambda u, p, b: Resp({"offers": []}))
    assert ats_recruitee.fetch_recruitee("apply.x.com", "E") == []  # tableau vide = 0 offre réelle
    net(lambda u, p, b: Resp({"oops": 1}))
    with pytest.raises(RuntimeError, match="schéma"):
        ats_recruitee.fetch_recruitee("apply.x.com", "E")
    net(lambda u, p, b: Resp({"offers": [{"id": 9}]}))
    with pytest.raises(RuntimeError, match="sans id"):
        ats_recruitee.list_recruitee("apply.x.com", "E")
