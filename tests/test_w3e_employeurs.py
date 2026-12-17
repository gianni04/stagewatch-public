"""Vague 3 employeurs : lecteur Skeeled (charge utile Nuxt « devalue ») et enregistrement des sources ; fixtures locales, aucun réseau."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ats_util  # noqa: E402
import bank_sources  # noqa: E402
from sources import ats_skeeled, w3e_sources, w3e_workday  # noqa: E402


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self.encoding, self.text = status, "utf-8", body


def devalue(obj):
    """Aplatit un objet Python au format « devalue » de Nuxt (valeurs = indices dans un tableau plat)."""
    flat = []

    def add(v):
        flat.append(None)
        i = len(flat) - 1
        if isinstance(v, dict):
            flat[i] = {k: add(x) for k, x in v.items()}
        elif isinstance(v, list):
            flat[i] = [add(x) for x in v]
        else:
            flat[i] = v
        return i

    add(["ShallowReactive", None])
    flat[0][1] = add({"page": {"resource": {"_id": "b1"}, "offers": obj}})
    return flat


def page(offers):
    return '<html><script type="application/json" data-nuxt-data="nuxt-app" id="__NUXT_DATA__">' + json.dumps(devalue(offers)) + "</script></html>"


def offer(i, title, city="Luxembourg", country="LU", ctype="permanent_contract"):
    return {"_id": f"id{i}", "url": {"canonical": f"https://app.skeeled.com/offer/c/id{i}"},
            "information": {"title": {"fr": title}, "address": {"country": country, "city": city}, "contract": {"type": ctype}}}


@pytest.fixture
def net(monkeypatch):
    calls = []

    def install(body, status=200):
        def fake_get(url, params=None, headers=None, timeout=None):
            calls.append(url)
            return Resp(body, status)
        monkeypatch.setattr(ats_util.requests, "get", fake_get)
        return calls
    return install


OFFERS = [offer(1, "Stage - Contrôle de gestion (H/F)"), offer(2, "Comptable (H/F)"), offer(3, "Etudiant caisse H/F", ctype="student_contract"),
          offer(4, "Stagiaire logistique", city="Bruxelles", country="BE"), offer(5, "Assistant projet", ctype="internship"),
          offer(6, "Etudiant alternance CDI", ctype="student_contract"), offer(7, "Trainee Paris", city="Paris", country="FR")]


def test_parse_board_filters_perimeter_and_reads_fields():
    jobs = ats_skeeled.parse_board(page(OFFERS), "X")
    assert {j["id"] for j in jobs} == {"id1", "id2", "id3", "id5", "id6", "id7"}  # Bruxelles écarté, LU et FR gardés
    j = next(j for j in jobs if j["id"] == "id1")
    assert j["title"] == "Stage - Contrôle de gestion (H/F)" and j["url"].endswith("/offer/c/id1") and j["location"] == "Luxembourg, LU"


def test_fetch_keeps_stages_internship_contract_and_student_jobs_marked(net):
    calls = net(page(OFFERS))
    out = {j["id"]: j for j in ats_skeeled.fetch_skeeled("b1", "X")}
    assert calls == ["https://app.skeeled.com/board/b1"]
    assert set(out) == {"id1", "id3", "id5", "id7"}  # Comptable (CDI) et « CDI » étudiant exclus
    assert "kind" not in out["id1"] and "kind" not in out["id5"]
    assert out["id3"]["kind"] == "job_etudiant" and out["id7"].get("kind") is None  # « Trainee » reste un stage


def test_empty_board_is_a_real_empty_list(net):
    net(page([]))
    assert ats_skeeled.fetch_skeeled("b1", "X") == []


@pytest.mark.parametrize("body,msg", [("<html>rien</html>", "absente"), ('<script id="__NUXT_DATA__">{oops</script>', "illisible"),
                                      ('<script id="__NUXT_DATA__">[["ShallowReactive",1],{"a":2},3]</script>', "offres absente")])
def test_unrecognised_page_raises(net, body, msg):
    net(body)
    with pytest.raises(RuntimeError, match=msg):
        ats_skeeled.fetch_skeeled("b1", "X")


def test_offer_without_title_raises(net):
    net(page([{**offer(1, "x"), "information": {"title": {}, "address": {}}}]))
    with pytest.raises(RuntimeError, match="sans titre"):
        ats_skeeled.fetch_skeeled("b1", "X")


def test_http_error_raises_not_empty(net):
    net("", status=500)
    with pytest.raises(RuntimeError, match="HTTP 500"):
        ats_skeeled.fetch_skeeled("b1", "X")


def test_wrappers_call_generic_readers(monkeypatch):
    seen = []
    monkeypatch.setattr(w3e_sources, "fetch_smartrecruiters", lambda c, e: seen.append(("sr", c, e)) or [])
    monkeypatch.setattr(w3e_sources, "fetch_workable", lambda c, e: seen.append(("wk", c, e)) or [])
    monkeypatch.setattr(w3e_sources, "fetch_successfactors", lambda h, b, e: seen.append(("sf", h, b, e)) or [])
    monkeypatch.setattr(w3e_workday, "fetch_workday", lambda h, t, s, e: seen.append(("wd", h, t, s, e)) or [])
    for f in (w3e_sources.fetch_averydennison, w3e_sources.fetch_arhs, w3e_sources.fetch_sword, w3e_sources.fetch_iss, w3e_workday.fetch_dennemeyer):
        assert f() == []
    assert seen == [("sr", "AveryDennison", "Avery Dennison Luxembourg"), ("sr", "ARHS", "ARHS Luxembourg"),
                    ("wk", "sword-group", "Sword Technologies Luxembourg"), ("sf", "jobs.issworld.com", "", "ISS Luxembourg"),
                    ("wd", "dennemeyer.wd3.myworkdayjobs.com", "dennemeyer", ["dennemeyer_careers"], "Dennemeyer Luxembourg")]


def test_registry_has_wave3_sources_once():
    keys = ["Auchan Luxembourg", "Luxlait", "Delhaize Luxembourg", "Arcus (Kanner Jugend a Famill)", "Autopolis", "Socom", "CJF", "Rotarex",
            "ONET Luxembourg", "Centre Hospitalier du Nord", "Fondation Kräizbierg", "Fondation Lëtzebuerger Kannerduerf", "Fonds du Logement",
            "Avery Dennison Luxembourg", "ARHS Luxembourg", "Sword Technologies Luxembourg", "Dennemeyer Luxembourg", "ISS Luxembourg"]
    assert all(callable(bank_sources.SOURCES[k]) for k in keys)
    assert len({bank_sources.SOURCES[k] for k in keys[:13]}) == 13  # une fonction par employeur Skeeled
