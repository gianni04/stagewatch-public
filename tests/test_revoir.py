"""Revue des lignes a_revoir (2026-12) : Talentsoft générique, SuccessFactors allemand/tuiles, IEE, registre. Aucun réseau."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ats_util  # noqa: E402
import bank_sources  # noqa: E402
from sources import ats_successfactors, ats_talentsoft, revoir_sites  # noqa: E402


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


def facet(kind, i, name, n=1):
    return f'<a class="x" href="/offre-de-emploi/liste-offres.aspx?changefacet=1&facet_{kind}={i}" title="Affiner ma recherche sur le critère : {name} ({n})">{name} ({n})</a>'


def card(i, title, contract, country, city):
    return (f'<div class="ts-offer-card Layer" onclick="x"><h3><a class="ts-offer-card__title-link " href="/offre-de-emploi/emploi-x_{i}.aspx" title="r">'
            f' {title} </a></h3><ul class="ts-offer-card-content__list "><li>{contract}</li><li>{country}</li><li class="noBorder">{city}</li></ul></div>')


def page(total, cards="", facets=""):
    return (f'<div class="ts-ol-container">{facets}<span id="c_Pagination_TotalOffers" class="gras">{total} offre(s)</span>'
            f'<div id="main">{cards}</div><div id="ctl00_resultatBottom"></div></div>')


HOME_FR = page(233, facets=facet("JobCountry", 79, "France", 105) + facet("JobCountry", 162, "Royaume-Uni") + facet("Contract", 579, "Stage", 64) + facet("Contract", 577, "CDI"))
HOME_NO_LU_FR = page(10, facets=facet("JobCountry", 162, "Royaume-Uni") + facet("Contract", 579, "Stage"))


def test_talentsoft_reads_lu_fr_stage_facets_and_keeps_contract_stage(net):
    cards = card(1, "Analyste Data H/F", "Stage", "France", "Montrouge") + card(2, "Analyste CDD", "CDD", "France", "Paris") + card(3, "Intern", "Stage", "Luxembourg", "Luxembourg")

    def handler(u, p):
        return Resp(page(3, cards) if p else HOME_FR)
    calls = net(handler)
    jobs = ats_talentsoft.fetch_talentsoft("jobs.example.com", "X")
    assert [j["id"] for j in jobs] == ["1", "3"]  # le CDD est écarté malgré la facette ; titre sans mot « stage » conservé
    assert jobs[0]["url"] == "https://jobs.example.com/offre-de-emploi/emploi-x_1.aspx" and jobs[0]["location"] == "France, Montrouge"
    assert calls[1][1] == {"changefacet": "1", "facet_Contract": "579", "facet_JobCountry": "79"}


def test_talentsoft_no_lu_fr_country_is_a_real_empty_list(net):
    calls = net(lambda u, p: Resp(HOME_NO_LU_FR))
    assert ats_talentsoft.fetch_talentsoft("h", "X") == []
    assert len(calls) == 1  # pas de seconde requête


def test_talentsoft_errors(net):
    net(lambda u, p: Resp("<html>autre</html>"))
    with pytest.raises(RuntimeError, match="non reconnue"):
        ats_talentsoft.list_talentsoft("h", "X")
    net(lambda u, p: Resp(page(5)))  # liste reconnue mais aucune facette pays
    with pytest.raises(RuntimeError, match="facette pays"):
        ats_talentsoft.list_talentsoft("h", "X")
    net(lambda u, p: Resp(page(5, card(1, "A", "Stage", "France", "Paris")) if p else HOME_FR))  # compteur 5, 1 carte
    with pytest.raises(RuntimeError, match="annoncées"):
        ats_talentsoft.list_talentsoft("h", "X")
    nxt = page(1, card(1, "A", "Stage", "France", "Paris")) + '<li class="ts-ol-pagination-list-item--next"></li>'
    net(lambda u, p: Resp(nxt if p else HOME_FR))
    with pytest.raises(RuntimeError, match="pagination"):
        ats_talentsoft.list_talentsoft("h", "X")
    net(lambda u, p: Resp("", 500))
    with pytest.raises(RuntimeError):
        ats_talentsoft.list_talentsoft("h", "X")


def test_successfactors_german_empty_and_total():
    de_empty = 'Suchergebnisse für "Luxembourg". Es sind momentan keine passenden Stellen offen für " Luxembourg ".'
    assert ats_successfactors.parse_successfactors(de_empty, "h", "N") == ([], None, 0)
    row = ('<tr class="data-row"><td><span class="jobTitle hidden-phone"><a href="/job/Lux-Praktikum/123/" class="jobTitle-link">Praktikum</a></span>'
           '<span class="jobLocation">\n Luxembourg, LU, 1855</span></td></tr>')
    jobs, total, n = ats_successfactors.parse_successfactors('Ergebnisse <b>1 – 1</b> von <b>1</b>' + row, "karriere.x.de", "L")
    assert (len(jobs), total, n) == (1, 1, 1) and jobs[0]["url"] == "https://karriere.x.de/job/Lux-Praktikum/123/"


def tile(i, title, loc):
    return (f'<div class="row job job-row"><a class="jobTitle-link fontcolor" data-x="1" href="/BLSK/job/x-{i}/{i}/">{title}</a>'
            f'<div id="job-{i}-desktop-section-location-value">{loc} </div><div id="job-{i}-mobile-section-location-value">{loc} </div></div>')


def test_successfactors_tile_template_nordlb():
    html = tile(11, "Praktikant", "Luxembourg, LU, 1855") + tile(11, "Praktikant", "Luxembourg, LU, 1855") + tile(12, "Azubi", "Hannover, NI, DE, 30159") + "Es werden 1 bis 2 von 2 Stellen angezeigt"
    jobs, total, n = ats_successfactors.parse_successfactors(html, "karriere.nordlb.de", "N")
    assert [j["id"] for j in jobs] == ["11"] and (total, n) == (2, 2)
    assert jobs[0]["url"] == "https://karriere.nordlb.de/BLSK/job/x-11/11/"
    with pytest.raises(RuntimeError, match="tuile"):
        ats_successfactors.parse_successfactors(tile(13, "X", "Luxembourg").replace("job-13-desktop", "job-99-desktop"), "h", "N")


def test_successfactors_pagination_uses_rows_read_as_offset(net):
    def row(i):
        return (f'<tr class="data-row"><a href="/job/L/{i}/" class="jobTitle-link">T{i}</a><span class="jobLocation">Luxembourg, LU</span></tr>')

    def handler(u, p):
        start = p["startrow"]
        return Resp(f"Ergebnisse <b>x</b> von <b>3</b>" + "".join(row(i) for i in range(start + 1, min(start + 2, 3) + 1)))  # pages de 2 lignes
    calls = net(handler)
    jobs = ats_successfactors.list_successfactors("h", "", "N")
    assert len(jobs) == 3 and [c[1]["startrow"] for c in calls] == [0, 2]


IEE_HTML = ('<ol class="jobs__listing"><li class="jobs__item"> <a href="https://iee-sensing.com/job/intern-qa/" class="jobs_item__link"><div class="jobs__item--left">'
            '<h1 class="jobs_item__title"> Quality Intern</h1><p class="jobs_item__location"> Bissen (Luxembourg)</p></div></a></li>'
            '<li class="jobs__item"> <a href="https://iee-sensing.com/job/plant-manager/" class="jobs_item__link"><div class="jobs__item--left">'
            '<h1 class="jobs_item__title"> Plant Manager</h1><p class="jobs_item__location"> Kosice (Slovakia)</p></div></a></li></ol>')


def test_iee_parse_and_stage_filter(net):
    net(lambda u, p: Resp(IEE_HTML))
    assert [j["id"] for j in revoir_sites.list_iee()] == ["intern-qa"]
    assert [j["title"] for j in revoir_sites.fetch_iee()] == ["Quality Intern"]
    with pytest.raises(RuntimeError, match="absente"):
        revoir_sites.parse_iee("<html></html>")
    with pytest.raises(RuntimeError, match="lignes"):
        revoir_sites.parse_iee('<ol class="jobs__listing"><li class="jobs__item"><p>x</p></li></ol>')


def test_registry_has_revoir_block_without_duplicates():
    keys = ["Credit Agricole CIB Luxembourg", "LBBW Luxembourg", "NORD/LB Luxembourg", "John Deere Luxembourg", "Bank of China Luxembourg",
            "CIBC Capital Markets Luxembourg", "Robeco Luxembourg", "IEE Luxembourg"]
    for k in keys:
        assert callable(bank_sources.SOURCES[k])
    src = open(os.path.join(os.path.dirname(bank_sources.__file__), "bank_sources.py"), encoding="utf-8").read()
    names = re.findall(r'^\s*"([^"]+)":', src, re.M)  # clés littérales du dictionnaire
    assert len(names) == len(set(names))
