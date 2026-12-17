"""Vague Prestige : lecteurs tal.net et Teamtailor, sites Euronext/Comgest, lieu « Paris » des lecteurs génériques, enregistrement ; fixtures locales, aucun réseau."""
import ast
import json
import os
import sys
from collections import Counter

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ats_util  # noqa: E402
import bank_sources  # noqa: E402
import http_util  # noqa: E402
from sources import (ats_phenom, ats_smartrecruiters, ats_successfactors, ats_talentbrew, ats_talnet, ats_teamtailor,  # noqa: E402
                     ats_workday, prestige_sites, prestige_sources)


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self.encoding, self.text = status, "utf-8", body

    def json(self):
        return json.loads(self.text)


@pytest.fixture
def net(monkeypatch):
    calls = []

    def install(handler):
        def fake_get(url, params=None, headers=None, timeout=None):
            calls.append((url, params))
            return handler(url, params, None)

        def fake_post(url, json=None, headers=None, timeout=None):
            calls.append((url, json))
            return handler(url, json, json)
        monkeypatch.setattr(ats_util.requests, "get", fake_get)
        monkeypatch.setattr(ats_util.requests, "post", fake_post)
        monkeypatch.setattr(ats_util, "PAUSE", 0)
        monkeypatch.setattr(ats_talnet, "CRAWL_DELAY", 0)
        return calls
    return install


def tile(i, title, location=None):
    loc = f'<div class="candidate-opp-field-3"><span class="candidate-opp-field-label">Location:</span> {location}</div>' if location else ""
    return (f'<li class="col-md-6 opp-container" id="oppid-{i}" data-oppid="{i}"><div class="opp_{i} search_res details_row candidate-opp-tile" '
            f'data-oppid="{i}" data-title="{title}"><h3><a class="subject" href="https://x.tal.net/vx/opp/{i}-slug/en-GB"> {title} </a></h3>{loc}</div></li>')


def talnet_page(tiles, count=None):
    return f'<h2 role="alert">{len(tiles) if count is None else count} results match!</h2><ul id="tile-results-list">{"".join(tiles)}</ul>'


def test_talnet_title_and_location_field_and_internship_filter(net):
    page = talnet_page([tile(1, "2027 IB Off-Cycle Internship Programme Paris - Generalist &amp; Team"), tile(2, "2027 Summer Analyst - New York"),
                        tile(3, "Associate Consultant", "London, Paris"), tile(4, "Associate Intern", "Munich")])
    calls = net(lambda u, p, b: Resp(page))
    jobs = ats_talnet.list_talnet(["https://x.tal.net/b/2", "https://x.tal.net/b/3"], "X Paris")
    assert [j["id"] for j in jobs] == ["1", "3"] and jobs[0]["title"] == "2027 IB Off-Cycle Internship Programme Paris - Generalist & Team"
    assert jobs[1]["location"] == "London, Paris" and jobs[0]["url"] == "https://x.tal.net/vx/opp/1-slug/en-GB" and len(calls) == 2
    assert [j["id"] for j in ats_talnet.fetch_talnet(["https://x.tal.net/b/2"], "X")] == ["1"]


def test_talnet_count_mismatch_empty_board_and_structure_change(net):
    with pytest.raises(RuntimeError, match="1 tuiles lues sur 41"):
        ats_talnet.parse_talnet(talnet_page([tile(1, "Paris Intern")], count=41), "X")
    assert ats_talnet.parse_talnet('<p id="no_results_message">Sorry, we currently have no active events.</p>', "X") == []
    assert ats_talnet.parse_talnet(talnet_page([tile(1, "Paris Intern")]).replace("results match!", "result(s) match."), "X")[0]["id"] == "1"
    with pytest.raises(RuntimeError, match="absent"):
        ats_talnet.parse_talnet("<html>autre</html>", "X")


def tt_row(i, title, loc):
    return (f'<li class="w-full"><div><a class="x" data-turbo="false" href="https://k.teamtailor.com/jobs/{i}-slug"><span class="abs"></span>{title}\n</a>'
            f'<div><span>Dept</span><span class="mx-[2px]">&middot;</span><span>{loc}</span></div></div></li>')


def test_teamtailor_rows_counter_and_empty():
    page = '<h2>3 jobs</h2><ul id="jobs_list_container" class="company-links">' + tt_row(1, "STAGE M&amp;A - PARIS", "France - Paris") + tt_row(2, "Analyst", "Spain - Madrid") \
        + tt_row(3, "Legal", "France - Paris, Switzerland - Nyon") + "</ul>"
    jobs = ats_teamtailor.parse_teamtailor(page, "K")
    assert [j["id"] for j in jobs] == ["1", "3"] and jobs[0]["title"] == "STAGE M&A - PARIS" and jobs[0]["location"] == "France - Paris"
    assert [j["id"] for j in ats_teamtailor.stages(jobs)] == ["1"]
    with pytest.raises(RuntimeError, match="2 lignes lues sur 5"):
        ats_teamtailor.parse_teamtailor(page.replace("3 jobs", "5 jobs").replace(tt_row(3, "Legal", "France - Paris, Switzerland - Nyon"), ""), "K")
    assert ats_teamtailor.parse_teamtailor("<h2>0 jobs</h2>", "K") == []
    with pytest.raises(RuntimeError, match="absente"):
        ats_teamtailor.parse_teamtailor("<html>autre</html>", "K")


def eur_row(country, title, kind, city, slug):
    return (f'<tr><td headers="a" class="views-field views-field-field-country">{country}  </td><td headers="b" class="views-field views-field-field-job-title">'
            f'<a href="https://www.euronext.com/en/about/careers/job-offers/{slug}">{title}</a>  </td><td headers="c" class="views-field views-field-field-job-sub-type">{kind}  </td>'
            f'<td headers="view-name-table-column" class="views-field views-field-name">{city}  </td><td headers="d">Family</td></tr>')


def test_euronext_parse_pagination_and_integrity(net):
    head = '<th class="views-field views-field-field-job-title">Title</th>'
    p0 = head + eur_row("France", "Quant Intern", "Intern (Fixed Term) (Trainee)", "Paris", "r1-france-quant-intern") + eur_row("France", "Engineer", "Permanent", "Paris", "r2-france-engineer") \
        + eur_row("Italy", "Intern", "Intern (Fixed Term) (Trainee)", "Milan", "r3-italy-intern") + eur_row("France", "Stage RH", "Fixed Term (Fixed Term)", "Paris", "france-stage-rh")
    pages = {"0": p0, "1": head}
    net(lambda u, p, b: Resp(pages["1" if p and p.get("page") == 1 else "0"]))
    jobs = prestige_sites.fetch_euronext()
    assert [j["id"] for j in jobs] == ["r1-france-quant-intern", "france-stage-rh"] and jobs[0]["location"] == "Paris, France"
    with pytest.raises(RuntimeError, match="lignes d'offres mais"):
        prestige_sites.parse_euronext(p0.replace('field-job-title"><a ', 'field-job-title"><b ', 1).replace("</a>", "</b>", 1) + '<td class="views-field views-field-field-job-title"><a href="x">y</a>')
    net(lambda u, p, b: Resp(head))
    with pytest.raises(RuntimeError, match="première page"):
        prestige_sites.fetch_euronext()


def test_comgest_accordion():
    item = ('<dl id="JobListings"><dt><span class="accordion__header__button__text"> STAGIAIRE CONFORMITE (Paris) </span></dt><dd><a href="https://www.comgest.com/-/media/files/'
            'jobs-and-internships/internships/stagiaire-conf.pdf" class="document-link">PDF</a></dd></dl>')
    jobs = prestige_sites.parse_comgest(item)
    assert jobs == [{"id": "stagiaire-conf", "title": "STAGIAIRE CONFORMITE", "location": "Paris", "entity": "Comgest",
                     "url": "https://www.comgest.com/-/media/files/jobs-and-internships/internships/stagiaire-conf.pdf"}]
    assert prestige_sites.parse_comgest(item.replace("(Paris)", "(Dublin)")) == []
    with pytest.raises(RuntimeError, match="absent"):
        prestige_sites.parse_comgest("<html></html>")
    with pytest.raises(RuntimeError, match="1 offres mais 0 PDF"):
        prestige_sites.parse_comgest(item.replace(".pdf", ".doc"))


def phenom_page(jobs):
    blob = {"status": 200, "hits": len(jobs), "totalHits": len(jobs), "data": {"jobs": jobs}}
    return "<html><script>phApp.ddo = {" + '"eagerLoadRefineSearch":' + json.dumps(blob) + ',"x":1};</script></html>'


def test_phenom_paris_keyword_keeps_france_and_luxembourg_but_default_stays_luxembourg_only(net):
    jobs = [{"jobId": "1", "title": "Finance Intern", "location": "Paris, France", "country": "France"},
            {"jobId": "2", "title": "Intern", "location": "Luxembourg", "country": "Luxembourg"},
            {"jobId": "3", "title": "Intern", "location": "London", "country": "United Kingdom"}]
    calls = net(lambda u, p, b: Resp(phenom_page(jobs)))
    assert [j["id"] for j in ats_phenom.list_phenom("https://h", "/g/en", "E", "Paris")] == ["1", "2"] and calls[0][1]["keywords"] == "Paris"
    assert [j["id"] for j in ats_phenom.list_phenom("https://h", "/g/en", "E")] == ["2"]


def test_successfactors_paris_search_param_and_filter(net):
    row = ('<tr class="data-row"><a href="/job/{i}/{i}/" class="jobTitle-link">Intern {i}</a><span class="jobLocation">{loc}</span></tr>')
    page = row.format(i=1, loc="Paris, FR") + row.format(i=2, loc="London, GB") + "Results <b>1 - 2</b> of <b>2</b>"
    calls = net(lambda u, p, b: Resp(page))
    assert [j["id"] for j in ats_successfactors.list_successfactors("jobs.x.com", "", "X", "Paris")] == ["1"] and calls[0][1]["locationsearch"] == "Paris"
    assert ats_successfactors.list_successfactors("jobs.x.com", "", "X") == []


def talentbrew_page(loc):
    return ('<div data-total-results="1" data-total-pages="1"></div><ul id="search-results-jobs" data-results-count="1"><li><a class="search-results-list__job-link" href="/en/job/p/1" data-job-id="1">Analyst Intern</a>'
            f'<span class="search-results-list__job-info job-location">{loc}</span></li></ul><nav id="pagination-bottom">')


def test_talentbrew_geonames_and_location_prefix(net):
    calls = net(lambda u, p, b: Resp(talentbrew_page("Paris, France")))
    jobs = ats_talentbrew.list_talentbrew("https://c.x", "/en/search-jobs", "X", "2988507")
    assert jobs[0]["location"] == "Paris, France" and calls[0][1]["alrpm"] == "2988507"
    assert ats_talentbrew.list_talentbrew("https://c.x", "/en/search-jobs", "X")[0]["location"] == "Luxembourg (Paris, France)"


def test_smartrecruiters_search_param(net):
    sec = ('<section data-qty="1" class="openings-section"><h3 class="opening-title title">{loc}</h3><a href="https://jobs.smartrecruiters.com/Co/7-stage-conseil">'
           '<h4>Stage Conseil</h4></a></section>')
    calls = net(lambda u, p, b: Resp(sec.format(loc="Paris, France") + sec.format(loc="Berlin, Germany").replace("7-stage", "8-stage")))
    jobs = ats_smartrecruiters.list_smartrecruiters("Co", "Co Paris", "Paris")
    assert [j["id"] for j in jobs] == ["7"] and calls[0][1] == {"search": "Paris"}
    assert [j["id"] for j in ats_smartrecruiters.fetch_smartrecruiters("Co", "Co Paris", "Paris")] == ["7"]


def test_workday_paris_search_keeps_france(net):
    def handler(u, body, _):
        return Resp(json.dumps({"total": 3, "jobPostings": [
            {"title": "Business Analyst Intern 2027", "externalPath": "/job/Paris/Intern_R-100", "locationsText": "Paris, France"},
            {"title": "Intern London", "externalPath": "/job/London/Intern_R-101", "locationsText": "London"},
            {"title": "Stage Finance Paris", "externalPath": "/job/Paris/Stage_R-102", "locationsText": "2 Locations"}]}))
    calls = net(handler)
    out = ats_workday.list_workday("h.myworkdayjobs.com", "t", ["s"], "T Paris", "Paris")
    assert [j["id"] for j in out] == ["R-100", "R-102"] and out[0]["location"] == "Paris, France" and calls[0][1]["searchText"] == "Paris"
    assert ats_workday.list_workday("h.myworkdayjobs.com", "t", ["s"], "T") == []  # défaut : Luxembourg seul, comportement inchangé


NAMES = ["Jefferies Paris", "Moelis Paris", "Perella Weinberg Partners Paris", "L.E.K. Consulting Paris", "Kepler Cheuvreux Paris", "BCG Paris", "CFM Paris",
         "Fitch Ratings Paris", "Moody's Paris", "Point72 Paris", "Squarepoint Capital Paris", "Jump Trading Paris", "Tower Research Capital Paris",
         "Roland Berger Paris", "Sycomore AM Paris", "Kearney Paris", "Freshfields Paris", "Euronext", "Comgest"]


def test_registry_prestige_entries_unique_and_workday_routing():
    assert all(n in bank_sources.SOURCES and callable(bank_sources.SOURCES[n]) for n in NAMES)
    tree = ast.parse(open(bank_sources.__file__, encoding="utf-8").read())
    table = next(n for n in ast.walk(tree) if isinstance(n, ast.Dict) and len(n.keys) > 100)
    keys = [k.value for k in table.keys]
    assert not [k for k, c in Counter(keys).items() if c > 1] and not [f for f, c in Counter(ast.unparse(v) for v in table.values).items() if c > 1]
    assert {n for n in NAMES if http_util.source_uses_workday(bank_sources.SOURCES[n])} == {"Kearney Paris", "Freshfields Paris"}


def test_prestige_fetchers_wire_generic_readers(monkeypatch):
    seen = {}
    monkeypatch.setattr(prestige_sources, "fetch_phenom", lambda *a: seen.setdefault("bcg", a) and [])
    monkeypatch.setattr(prestige_sources, "fetch_talentbrew", lambda *a: seen.setdefault("moodys", a) and [])
    prestige_sources.fetch_bcg()
    prestige_sources.fetch_moodys()
    assert seen["bcg"][-1] == "Paris" and seen["moodys"][-1] == "2988507"
