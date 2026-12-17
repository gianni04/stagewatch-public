"""Tests hors reseau des sources LIST, Luxinnovation, LALUX, Baker Tilly :
stage LU retenu, CDI / hors LU ecartes, structure cassee -> leve."""
import json

import pytest

from sources import bakertilly, lalux, listlu, luxinnovation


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


def _get(monkeypatch, mod, resp):
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: resp)


# ---------------------------------------------------------------- LIST

def _lcard(title, loc, oid):
    return (f'<div class="lt-job-card"><div class="lt-job-card__location"><p>{loc}</p></div>'
            f'<p class="weight--600">{title}</p>'
            f'<a href="https://app.skeeled.com/offer/c/{oid}?lang=en&show_description=true">Read more</a></div>')


def test_listlu_internship_kept_others_dropped(monkeypatch):
    html = (_lcard("INT-27024 INTERNSHIP - AGENTIC PIPELINES", "Esch-Sur-Alzette", "6acf6ceada96fb3dfa18e18f")
            + _lcard("INT-27025 AI-ENABLED DIGITAL TWINS", "Belvaux", "6ace59045416b647bba6cd94")
            + _lcard("FA-26033 HEAD OF IT OPERATIONS", "Esch-Sur-Alzette", "6abf96cd9b7feb42d509d5eb")
            + _lcard("SD-26115- PHD IN SAFE DESIGN", "Esch-Sur-Alzette", "6a4de8e772d31f6cc466e78b")
            + _lcard("C-27001 HEAD OF INTERNAL AUDIT", "Esch-Sur-Alzette", "6aa92f406680c99bb3336634")
            + _lcard("INT-1111 INTERNSHIP IN PARIS", "Paris, France", "6a000000000000000000aaaa"))
    _get(monkeypatch, listlu, R(html))
    out = listlu.fetch_listlu()
    assert [j["id"] for j in out] == ["6acf6ceada96fb3dfa18e18f", "6ace59045416b647bba6cd94"]
    assert out[0]["url"] == "https://app.skeeled.com/offer/c/6acf6ceada96fb3dfa18e18f?lang=en"


def test_listlu_broken_raises(monkeypatch):
    _get(monkeypatch, listlu, R("<html><div class='x'>rien</div></html>"))
    with pytest.raises(RuntimeError, match="lt-job-card"):
        listlu.fetch_listlu()


# ---------------------------------------------------------------- Luxinnovation

def _nuxt(offers):
    """Payload __NUXT_DATA__ aplati comme Nuxt : chaque valeur composite est un index dans la liste."""
    d = []

    def add(v):
        i = len(d)
        d.append(None)
        if isinstance(v, dict):
            d[i] = {k: add(x) for k, x in v.items()}
        elif isinstance(v, list):
            d[i] = [add(x) for x in v]
        else:
            d[i] = v
        return i

    add({"pinia": {"board": {"offers": offers}}})
    # le noeud pinia ({"board": idx}) est reconnu par sa cle unique "board"
    return f'<html><script id="__NUXT_DATA__" type="application/json">{json.dumps(d)}</script></html>'


def _offer(oid, title, country="LU", city="Esch-sur-Alzette", types=("full_time",)):
    return {"_id": oid, "information": {"title": {"en": title}, "address": {"country": country, "city": city},
                                        "contract": {"employmentTypes": list(types)}},
            "url": {"canonical": f"https://app.skeeled.com/offer/c/{oid}"}}


def test_luxinnovation_lu_internship_kept_others_dropped(monkeypatch):
    html = _nuxt([_offer("a1", "Internship - Innovation Support"),
                  _offer("a2", "Executive Assistant - CDI", types=("full_time",)),
                  _offer("a3", "Internship Brussels", country="BE", city="Brussels"),
                  _offer("a4", "Stagiaire Data", types=("internship",)),
                  _offer("a5", "Business Advisor")])
    _get(monkeypatch, luxinnovation, R(html))
    out = luxinnovation.fetch_luxinnovation()
    assert [j["id"] for j in out] == ["a1", "a4"]


def test_luxinnovation_broken_raises(monkeypatch):
    _get(monkeypatch, luxinnovation, R("<html>pas de payload</html>"))
    with pytest.raises(RuntimeError, match="NUXT_DATA"):
        luxinnovation.fetch_luxinnovation()


def test_luxinnovation_empty_offers_raises(monkeypatch):
    _get(monkeypatch, luxinnovation, R(_nuxt([])))
    with pytest.raises(RuntimeError, match="vide"):
        luxinnovation.fetch_luxinnovation()


# ---------------------------------------------------------------- LALUX

def _lxcard(slug, title, badge):
    return (f'<article class="lax-newsCard"><div class="lax-newsCard__badges"><span class="badge">{badge}</span></div>'
            f'<a href="https://www.lalux.lu/fr/jobs/detail/{slug}"><h3>{title}</h3></a></article>')


def test_lalux_internship_kept_others_dropped(monkeypatch):
    listing = (_lxcard("stagiaires-2027", "Stagiaires 2027", "Stage")
               + _lxcard("gestionnaire", "Gestionnaire de sinistres", "CDI")
               + _lxcard("stage-cdi", "Stage puis CDI", "CDI"))
    calls = []

    def fake_get(self, url, **k):
        calls.append(url)
        return R(listing if url.endswith("/fr/jobs") else '<html><main data-uid="2525"></main></html>')

    monkeypatch.setattr(lalux.requests.Session, "get", fake_get)
    out = lalux.fetch_lalux()
    assert out == [{"id": "2525", "title": "Stagiaires 2027", "location": "Leudelange, Luxembourg",
                    "url": "https://www.lalux.lu/fr/jobs/detail/stagiaires-2027"}]
    assert len(calls) == 2


def test_lalux_slug_fallback_without_uid(monkeypatch):
    listing = _lxcard("stagiaires-2027", "Stagiaires 2027", "Stage")
    monkeypatch.setattr(lalux.requests.Session, "get",
                        lambda self, url, **k: R(listing if url.endswith("/fr/jobs") else "<html><main></main></html>"))
    assert lalux.fetch_lalux()[0]["id"] == "stagiaires-2027"


def test_lalux_broken_raises(monkeypatch):
    monkeypatch.setattr(lalux.requests.Session, "get", lambda self, url, **k: R("<html><div>rien</div></html>"))
    with pytest.raises(RuntimeError, match="lax-newsCard"):
        lalux.fetch_lalux()


# ---------------------------------------------------------------- Baker Tilly

def _bt(slug, title):
    return f'<a href="https://www.bakertilly.lu/en/vacancies/{slug}"><div><h2>{title}</h2></div></a>'


def test_bakertilly_trainee_kept_others_dropped(monkeypatch):
    html = ("<main>" + _bt("trainee", "Trainee") + _bt("junior-accountant", "Junior Accountant")
            + _bt("manager-cdi", "Manager Personal Tax CDI")
            + _bt("stage-cdi", "Stage CDI") + "</main>")
    _get(monkeypatch, bakertilly, R(html))
    out = bakertilly.fetch_bakertilly()
    assert [(j["id"], j["location"]) for j in out] == [("trainee", "Luxembourg")]
    assert out[0]["url"] == "https://www.bakertilly.lu/en/vacancies/trainee"


def test_bakertilly_broken_raises(monkeypatch):
    _get(monkeypatch, bakertilly, R("<html><div>rien</div></html>"))
    with pytest.raises(RuntimeError, match="vacancies"):
        bakertilly.fetch_bakertilly()


def test_bakertilly_stable_id_and_legacy():
    assert bakertilly.stable_id("trainee") == "trainee"
    assert bakertilly.stable_id("Trainee-2") == "trainee-2"  # nouvelle entree Craft : jamais fusionnee
    assert bakertilly.stable_id("stagiaire-%C3%A9t%C3%A9") == "stagiaire-ete"


def test_bakertilly_variant_slug_keeps_id_and_legacy(monkeypatch):
    _get(monkeypatch, bakertilly, R("<main>" + _bt("Stagiaire-%C3%89t%C3%A9", "Stagiaire") + "</main>"))
    (job,) = bakertilly.fetch_bakertilly()
    assert job["id"] == "stagiaire-ete" and job["legacy_ids"] == ["Stagiaire-Été"]
    _get(monkeypatch, bakertilly, R("<main>" + _bt("trainee", "Trainee") + "</main>"))
    assert bakertilly.fetch_bakertilly()[0]["legacy_ids"] == []  # id inchange : pas de migration inutile


def test_bakertilly_trainee_2_is_distinct_and_alerted(monkeypatch):
    import banks_scanner as bs
    sent = []
    monkeypatch.setattr(bs, "send_telegram_message", lambda t, **k: sent.append(t) or True)
    monkeypatch.setattr(bs, "_watch", lambda *a: None)
    monkeypatch.setattr(bs, "save_known", lambda k: None)
    _get(monkeypatch, bakertilly, R("<main>" + _bt("trainee", "Trainee") + _bt("trainee-2", "Trainee") + "</main>"))
    known = {"Baker Tilly Luxembourg": ["trainee"]}
    assert bs.process_bank(known, "Baker Tilly Luxembourg", bakertilly.fetch_bakertilly) == 1
    assert known["Baker Tilly Luxembourg"] == ["trainee", "trainee-2"] and len(sent) == 1
