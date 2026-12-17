"""Lecteurs vague 2 « autres » (Phenom, Personio, BSP, OneLife) et enregistrement des sources : fixtures locales, aucun réseau."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ats_util  # noqa: E402
import bank_sources  # noqa: E402
from sources import ats_personio, ats_phenom, w2a_sites  # noqa: E402


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self.encoding, self.text = status, "utf-8", body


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


def phenom_page(jobs, total=None):
    blob = {"status": 200, "hits": len(jobs), "totalHits": len(jobs) if total is None else total, "data": {"jobs": jobs}}
    return "<html><script>phApp.ddo = {" + '"eagerLoadRefineSearch":' + json.dumps(blob) + ',"x":1};</script></html>'


def pj(i, title, loc, country):
    return {"jobId": str(i), "title": title, "location": loc, "country": country}


def test_phenom_keeps_luxembourg_only_and_internships(net):
    jobs = [pj(1, "Finance Intern", "Capellen, Luxembourg", "Luxembourg"), pj(2, "Analyst", "Contern, Luxembourg", "Luxembourg"),
            pj(3, "Intern", "Rotterdam, Netherlands", "Netherlands")]
    calls = net(lambda u, p: Resp(phenom_page(jobs)))
    assert [j["id"] for j in ats_phenom.list_phenom("https://h.example", "/global/en", "E")] == ["1", "2"]
    out = ats_phenom.fetch_phenom("https://h.example", "/global/en", "E")
    assert [j["id"] for j in out] == ["1"] and out[0]["url"] == "https://h.example/global/en/job/1"
    assert calls[0][1]["keywords"] == "Luxembourg" and "s" not in calls[0][1]


def test_phenom_paginates_and_checks_total(net):
    pages = {0: [pj(i, "Intern", "Luxembourg", "Luxembourg") for i in range(10)], 10: [pj(i, "Intern", "Luxembourg", "Luxembourg") for i in range(10, 13)]}
    net(lambda u, p: Resp(phenom_page(pages[p["from"]], total=13)))
    assert len(ats_phenom.list_phenom("https://h.example", "/g/en", "E")) == 13
    net(lambda u, p: Resp(phenom_page(pages[0], total=13) if p["from"] == 0 else phenom_page([], total=13)))
    with pytest.raises(RuntimeError, match="10 offres lues sur 13"):
        ats_phenom.list_phenom("https://h.example", "/g/en", "E")


def test_phenom_raises_on_structure_change_but_not_on_zero_hits(net):
    net(lambda u, p: Resp("<html>changed</html>"))
    with pytest.raises(RuntimeError, match="absent"):
        ats_phenom.list_phenom("https://h.example", "/g/en", "E")
    net(lambda u, p: Resp(phenom_page([])))
    assert ats_phenom.list_phenom("https://h.example", "/g/en", "E") == []
    net(lambda u, p: Resp("x", status=503))
    with pytest.raises(RuntimeError, match="HTTP 503"):
        ats_phenom.list_phenom("https://h.example", "/g/en", "E")


PERSONIO = """<?xml version="1.0" encoding="UTF-8"?>
<workzag-jobs>
<position><id>1</id><office>Merzig</office><additionalOffices><office>Luxemburg</office></additionalOffices><name>Praktikum Audit (m/w/d)</name></position>
<position><id>2</id><office>Berlin</office><name>Praktikum Steuern</name></position>
<position><id>3</id><office>Luxembourg</office><name>Senior Manager</name></position>
</workzag-jobs>"""


def test_personio_office_and_additional_offices(net):
    net(lambda u, p: Resp(PERSONIO))
    assert [j["id"] for j in ats_personio.list_personio("acme", "A")] == ["1", "3"]
    out = ats_personio.fetch_personio("acme", "A")
    assert [j["id"] for j in out] == ["1"] and out[0]["url"] == "https://acme.jobs.personio.com/job/1" and out[0]["location"] == "Luxemburg"


def test_personio_rejects_foreign_xml(net):
    net(lambda u, p: Resp("<html></html>"))
    with pytest.raises(RuntimeError, match="racine inattendue"):
        ats_personio.list_personio("acme", "A")
    net(lambda u, p: Resp("not xml"))
    with pytest.raises(RuntimeError, match="XML invalide"):
        ats_personio.list_personio("acme", "A")


BSP = ('<ul><li><article><a href="/lu/careers/our-vacant-positions/intern-1"> <h3 class="h5 big"> Intern </h3><div>Ref.</div></a></article></li>'
       '<li><article><a href="/lu/careers/our-vacant-positions/litigation-lawyer"><h3 class="h5"> Litigation Lawyer </h3></a></article></li></ul>')


def test_bsp_parse_and_internship_filter(net):
    net(lambda u, p: Resp(BSP))
    assert [j["title"] for j in w2a_sites.list_bsp()] == ["Intern", "Litigation Lawyer"]
    out = w2a_sites.fetch_bsp()
    assert [j["id"] for j in out] == ["intern-1"] and out[0]["url"].endswith("/lu/careers/our-vacant-positions/intern-1")
    net(lambda u, p: Resp("<html>autre site</html>"))
    with pytest.raises(RuntimeError, match="structure changée"):
        w2a_sites.list_bsp()
    net(lambda u, p: Resp('<section class="our-vacant-positions">aucune</section>'))
    assert w2a_sites.list_bsp() == []


def test_onelife_list_then_detail_title(net):
    listing = ('<h2>Current career opportunities with OneLife</h2><script type="application/ld+json">{"itemListElement": [{"@type": "ListItem", "position": 1, '
               '"url": "https://www.onelife.com/en/join-us/intern-actuarial"}]}</script>')
    net(lambda u, p: Resp(listing if u.endswith("/join-us") else "<html><h1> Actuarial Intern </h1></html>"))
    out = w2a_sites.fetch_onelife()
    assert [(j["id"], j["title"]) for j in out] == [("intern-actuarial", "Actuarial Intern")]
    net(lambda u, p: Resp("<html>vide</html>"))
    with pytest.raises(RuntimeError, match="structure changée"):
        w2a_sites.list_onelife()


W2A = ["Ares Luxembourg", "T. Rowe Price Luxembourg", "AllianceBernstein Luxembourg", "Nuveen Luxembourg", "Goodyear Luxembourg", "Dentons Luxembourg",
       "Cinven", "SCOR Luxembourg", "Fanuc Europe (Luxembourg)", "Kuehne+Nagel Luxembourg", "NTT DATA Luxembourg", "DuPont Luxembourg",
       "Moore TK Luxembourg", "Partners Group Luxembourg", "Avaloq Luxembourg", "Bonn Steichen & Partners Luxembourg", "OneLife"]


def test_w2a_registered_once_and_callable():
    for name in W2A:
        assert name in bank_sources.SOURCES and callable(bank_sources.SOURCES[name])
    assert len({bank_sources.SOURCES[n] for n in W2A}) == len(W2A)
