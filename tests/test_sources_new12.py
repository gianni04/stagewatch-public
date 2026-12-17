"""Tests hors reseau des sources Ocorian, Sia Partners, Elvinger Hoss, JTC :
stage LU retenu, non-stage / hors LU ecartes, structure cassee -> leve."""
import pytest

from sources import elvingerhoss, jtc, ocorian, siapartners


class R:
    def __init__(self, text="", status=200):
        self.text, self.status_code, self.encoding = text, status, None

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)


def _get(monkeypatch, mod, *resps):
    it = iter(resps)
    monkeypatch.setattr(mod.requests.Session, "get", lambda self, *a, **k: next(it))


BROKEN = R("<html><body><div>rien</div></body></html>")


# ---------------------------------------------------------------- Ocorian

def _ocard(title, slug, loc):
    return (f'<article class="c-role-card js-hover c-job-card"><h4><a href="/job/{slug}" rel="bookmark"><span>{title}</span></a></h4>'
            f'<div><span class="u-chip">Finance</span><span class="u-chip">{loc}</span><span class="u-chip">Full-time</span></div></article>')


def test_ocorian_internship_kept_others_dropped(monkeypatch):
    html = (_ocard("Fund Accounting Intern", "fund-accounting-intern", "Luxembourg")
            + _ocard("Associate Director - Accounting", "associate-director-accounting", "Luxembourg")
            + _ocard("Summer Internship", "summer-internship-jersey", "Jersey"))
    _get(monkeypatch, ocorian, R(html))
    out = ocorian.fetch_ocorian()
    assert out == [{"id": "fund-accounting-intern", "title": "Fund Accounting Intern", "location": "Luxembourg",
                    "url": "https://www.ocorian.com/job/fund-accounting-intern"}]


def test_ocorian_follows_next_page(monkeypatch):
    p1 = _ocard("Associate", "associate", "Luxembourg") + '<a rel="next" href="/careers/search?page=1">Next</a>'
    p2 = _ocard("Internship Compliance", "internship-compliance", "Luxembourg")
    _get(monkeypatch, ocorian, R(p1), R(p2))
    assert [j["id"] for j in ocorian.fetch_ocorian()] == ["internship-compliance"]


def test_ocorian_broken_raises(monkeypatch):
    _get(monkeypatch, ocorian, BROKEN)
    with pytest.raises(RuntimeError, match="c-job-card"):
        ocorian.fetch_ocorian()


# ---------------------------------------------------------------- Sia Partners

def _sli(title, slug, adr):
    return (f'<li class="item_result"><div class="bloc_result"><div class="result_img"><a href="https://www.sia-partners.com/en/career/{slug}"></a></div>'
            f'<div class="result_career"><p class="title_result bloc_title-small">{title}</p>'
            f'<div class="result_bot"><p class="adress">{adr}</p></div></div></div></li>')


def test_sia_internship_kept_others_dropped(monkeypatch):
    html = ("<ul>" + _sli("Consulting Intern - Strategy", "consulting-intern-1", "Luxembourg, Luxembourg")
            + _sli("Senior Data Engineer Consultant", "senior-de-3", "Luxembourg, Luxembourg")
            + _sli("Internship Analyst", "intern-paris", "Paris, France") + "</ul>")
    _get(monkeypatch, siapartners, R(html))
    out = siapartners.fetch_siapartners()
    assert [j["id"] for j in out] == ["consulting-intern-1"]
    assert out[0]["url"] == "https://www.sia-partners.com/en/career/consulting-intern-1"


def test_sia_follows_next_page(monkeypatch):
    p1 = "<ul>" + _sli("Consultant", "c-1", "Luxembourg, Luxembourg") + '</ul><a href="/en/opportunities?country=lu&page=1">Next page</a>'
    p2 = "<ul>" + _sli("Stagiaire Consulting", "stagiaire-2", "Luxembourg, Luxembourg") + "</ul>"
    _get(monkeypatch, siapartners, R(p1), R(p2))
    assert [j["id"] for j in siapartners.fetch_siapartners()] == ["stagiaire-2"]


def test_sia_broken_raises(monkeypatch):
    _get(monkeypatch, siapartners, BROKEN)
    with pytest.raises(RuntimeError, match="item_result"):
        siapartners.fetch_siapartners()


# ---------------------------------------------------------------- Elvinger Hoss

def _eli(title, slug, office):
    chips = f"<li>Professional support staff</li><li>{office}</li>" if office else ""
    return f'<li><a href="/join-us/opportunities/{slug}"><h3>{title}</h3><ul>{chips}</ul></a></li>'


def test_elvinger_internship_kept_others_dropped(monkeypatch):
    html = ("<ul>" + _eli("Legal Intern", "legal-intern", "for our Luxembourg office")
            + _eli("Junior Associate", "junior-associate", "for our Luxembourg office")
            + _eli("Legal Internship", "legal-internship-hk", "for our Hong Kong office")
            + _eli("Stagiaire juriste", "stagiaire-juriste", "") + "</ul>")
    _get(monkeypatch, elvingerhoss, R(html))
    out = elvingerhoss.fetch_elvingerhoss()
    assert [j["id"] for j in out] == ["legal-intern", "stagiaire-juriste"]
    assert out[0]["url"] == "https://www.elvingerhoss.lu/join-us/opportunities/legal-intern"


def test_elvinger_broken_raises(monkeypatch):
    _get(monkeypatch, elvingerhoss, BROKEN)
    with pytest.raises(RuntimeError, match="opportunities"):
        elvingerhoss.fetch_elvingerhoss()


# ---------------------------------------------------------------- JTC

def _jcard(title, jid, loc):
    return (f"<a href='https://www.jtcgroup.com/jobs/{title.lower().replace(' ', '-')}-{jid}/' class=\"card card--job\">"
            f'<p class="card__title">{title}</p><div class="card__job-info"><b>{loc}</b><span>Fund Services</span></div></a>')


def _jpage(cards, pages="1"):
    return (f'<div id="posts-wrapper">{cards}</div><div class="js-pagination" data-total-pages="{pages}" data-current-page="1"></div>')


def test_jtc_internship_kept_others_dropped(monkeypatch):
    html = _jpage(_jcard("Fund Services Intern", "3100", "Luxembourg - Bijou")
                  + _jcard("Assistant Manager", "3074", "Luxembourg - Bijou")
                  + _jcard("Summer Internship", "3200", "Jersey - St Helier"))
    _get(monkeypatch, jtc, R(html))
    out = jtc.fetch_jtc()
    assert out == [{"id": "3100", "title": "Fund Services Intern", "location": "Luxembourg - Bijou",
                    "url": "https://www.jtcgroup.com/jobs/fund-services-intern-3100/"}]


def test_jtc_empty_list_is_ok(monkeypatch):
    _get(monkeypatch, jtc, R(_jpage("")))
    assert jtc.fetch_jtc() == []


def test_jtc_broken_or_paginated_raises(monkeypatch):
    _get(monkeypatch, jtc, BROKEN)
    with pytest.raises(RuntimeError, match="posts-wrapper"):
        jtc.fetch_jtc()
    _get(monkeypatch, jtc, R(_jpage(_jcard("Intern", "1", "Luxembourg - Bijou"), pages="3")))
    with pytest.raises(RuntimeError, match="plus d'une page"):
        jtc.fetch_jtc()
