"""Tests hors reseau des sources Baloise, UniCredit, Paul Wurth, LuxTrust :
stage LU retenu, CDI / hors LU ecartes, structure cassee -> leve."""
import json

import pytest

from sources import baloise, luxtrust, paulwurth, unicredit


class R:
    def __init__(self, text="", status=200):
        self.text, self.status_code = text, status


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)


# ---------------------------------------------------------------- Baloise

def _bal_list(total, *jobs):
    cards = "".join(
        f'<article class="article article--result"><h3><a href="https://careers.baloise.com/en_US/careers/'
        f'JobDetail?jobId={jid}&entityId=1">\n {title} \n</a></h3></article>' for jid, title in jobs)
    return f'<div class="list-controls__text__legend" aria-label="{total} results">1-6</div>{cards}'


def _bal_detail(loc):
    return ('<div class="article__content__view__field__label"> Location </div>'
            f'<div class="article__content__view__field__value"> {loc} </div>')


def _bal_get(pages, details):
    def get(url, params=None, **kw):
        if url.endswith("/SearchJobs/Luxembourg"):
            return pages[(params or {}).get("jobOffset", 0)]
        return details[params["jobId"]]
    return get


def test_baloise_lu_stage_kept_others_dropped(monkeypatch):
    pages = {0: R(_bal_list(4, ("1", "Stage &#8211; Audit interne"), ("2", "Stage Brussels"),
                            ("3", "Souscripteur Junior"), ("4", "Alternance Marketing")))}
    details = {"1": R(_bal_detail("Leudelange")), "2": R(_bal_detail("Brussels"))}
    monkeypatch.setattr(baloise.requests, "get", _bal_get(pages, details))
    out = baloise.fetch_baloise()
    assert [j["id"] for j in out] == ["1"]
    assert out[0]["title"] == "Stage – Audit interne"
    assert out[0]["url"].endswith("JobDetail?jobId=1")


def test_baloise_pagination(monkeypatch):
    pages = {0: R(_bal_list(2, ("1", "Stage A"))), 1: R(_bal_list(2, ("2", "Stage B")))}
    details = {"1": R(_bal_detail("Leudelange")), "2": R(_bal_detail("Luxembourg"))}
    monkeypatch.setattr(baloise.requests, "get", _bal_get(pages, details))
    assert [j["id"] for j in baloise.fetch_baloise()] == ["1", "2"]


def test_baloise_broken_raises(monkeypatch):
    monkeypatch.setattr(baloise.requests, "get", lambda *a, **k: R("<html>rien</html>"))
    with pytest.raises(RuntimeError, match="compteur"):
        baloise.fetch_baloise()


def test_baloise_broken_detail_raises(monkeypatch):
    pages = {0: R(_bal_list(1, ("1", "Stage A")))}
    monkeypatch.setattr(baloise.requests, "get", _bal_get(pages, {"1": R("<html>x</html>")}))
    with pytest.raises(RuntimeError, match="fiches"):
        baloise.fetch_baloise()


# ---------------------------------------------------------------- UniCredit

def _uni_card(jid, title, loc):
    return ('<article class="article article--result"><h3><a href="https://careers.unicredit.eu/en_GB/jobsuche/'
            f'JobDetail/Slug-{jid}/{jid}">\n {title} \n</a></h3>'
            f'<span class="job-info-icon job-info-icon_world"> {loc} </span></article>')


def _uni_page(total, *cards):
    return (f'<div class="list-controls__text__legend" tabindex="0">\n  {total}\n\n   results\n</div>'
            + "".join(cards))


def test_unicredit_lu_stage_kept_others_dropped(monkeypatch):
    html = _uni_page(4, _uni_card(1, "Internship Risk", "Luxembourg"),
                     _uni_card(2, "Compliance Officer", "Luxembourg"),
                     _uni_card(3, "Praktikum Controlling", "Germany ,   Multiple Locations"),
                     _uni_card(4, "Alternance Finance", "Luxembourg"))
    monkeypatch.setattr(unicredit.requests, "get", lambda *a, **k: R(html))
    out = unicredit.fetch_unicredit()
    assert [j["id"] for j in out] == ["1"]
    assert out[0]["location"] == "Luxembourg"


def test_unicredit_broken_raises(monkeypatch):
    monkeypatch.setattr(unicredit.requests, "get", lambda *a, **k: R("<html>rien</html>"))
    with pytest.raises(RuntimeError, match="compteur"):
        unicredit.fetch_unicredit()
    monkeypatch.setattr(unicredit.requests, "get",
                        lambda *a, **k: R(_uni_page(2, '<article class="article article--result"><p>x</p></article>')))
    with pytest.raises(RuntimeError, match="illisible"):
        unicredit.fetch_unicredit()


# ---------------------------------------------------------------- Skeeled (Paul Wurth, LuxTrust)

def _nuxt(offers):
    """Payload Nuxt/devalue : chaque valeur est un index dans le tableau plat ; pinia = dict a cle unique 'board'."""
    d = []

    def add(v):
        d.append(None)
        i = len(d) - 1
        if isinstance(v, dict):
            d[i] = {k: add(x) for k, x in v.items()}
        elif isinstance(v, list):
            d[i] = [add(x) for x in v]
        else:
            d[i] = v
        return i

    add({"board": {"offers": offers}})
    return '<script type="application/json" id="__NUXT_DATA__">' + json.dumps(d) + "</script>"


def _offer(oid, title, country="LU", city="Luxembourg", types=("full_time",)):
    return {"_id": oid, "information": {"title": {"en": title}, "address": {"country": country, "city": city},
                                         "contract": {"employmentTypes": list(types)}},
            "url": {"canonical": f"https://app.skeeled.com/offer/c/{oid}"}}


@pytest.mark.parametrize("mod,fn", [(paulwurth, "fetch_paulwurth"), (luxtrust, "fetch_luxtrust")])
def test_skeeled_lu_stage_kept_others_dropped(monkeypatch, mod, fn):
    offers = [_offer("a", "Internship Human Resources (m/f/d)", types=("internship",)),
              _offer("b", "Praktikant Project Management", types=("internship",)),
              _offer("c", "Project Manager"),
              _offer("d", "Internship Sales", country="DE", city="Berlin", types=("internship",)),
              _offer("e", "Spontaneous application"),
              _offer("f", "Alternance Finance", types=("internship",))]
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: R(_nuxt(offers)))
    out = getattr(mod, fn)()
    assert [j["id"] for j in out] == ["a", "b"]
    assert out[0]["url"] == "https://app.skeeled.com/offer/c/a"


@pytest.mark.parametrize("mod,fn", [(paulwurth, "fetch_paulwurth"), (luxtrust, "fetch_luxtrust")])
def test_skeeled_broken_raises(monkeypatch, mod, fn):
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: R("<html>rien</html>"))
    with pytest.raises(RuntimeError, match="NUXT"):
        getattr(mod, fn)()
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: R(_nuxt([])))
    with pytest.raises(RuntimeError):
        getattr(mod, fn)()


@pytest.mark.parametrize("mod,fn", [(paulwurth, "fetch_paulwurth"), (luxtrust, "fetch_luxtrust")])
def test_skeeled_http_error_raises(monkeypatch, mod, fn):
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: R("", status=503))
    with pytest.raises(RuntimeError, match="503"):
        getattr(mod, fn)()
