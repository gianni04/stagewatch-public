"""Vague 5 CSSF fonds : lecteur générique BambooHR, enregistrement des 2 sources et catalogue docs/catalogue_cssf_fonds.csv ; fixtures locales, aucun réseau."""
import ast
import csv
import json
import os

import pytest

import ats_util
import bank_sources
from sources import ats_bamboohr, cssf_fonds_sources

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV = os.path.join(ROOT, "docs", "catalogue_cssf_fonds.csv")
COLS = ["entite", "liste_cssf", "url_carrieres", "ats", "identifiant_ats", "statut", "raison", "offres_lu", "stages_lu", "date_verif"]
W5 = ["Harrison Street Luxembourg", "BlueOrchard Luxembourg"]


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self.encoding, self.text = status, "utf-8", body

    def json(self):
        return json.loads(self.text)


def job(i, title, city, state="", country=None):
    return {"id": str(i), "jobOpeningName": title, "location": {"city": city, "state": state}, "atsLocation": {"country": country}}


def test_bamboohr_keeps_lu_offers_and_internship_titles(monkeypatch):
    body = json.dumps({"meta": {"totalCount": 4}, "result": [job(1, "Intern – Private Equity", "Luxembourg"), job(2, "Senior Investment Officer", "Luxembourg", "Luxembourg"),
                                                                job(3, "Intern – Credit", "Singapore", "Singapore"), job(4, "Stagiaire Finance", "", "", "LU")]})
    calls = []
    monkeypatch.setattr(ats_util.requests, "get", lambda url, params=None, headers=None, timeout=None: calls.append(url) or Resp(body))
    assert [j["id"] for j in ats_bamboohr.list_bamboohr("acme", "Acme")] == ["1", "2", "4"]
    assert [j["id"] for j in ats_bamboohr.fetch_bamboohr("acme", "Acme")] == ["1", "4"]
    assert calls[0] == "https://acme.bamboohr.com/careers/list"
    assert ats_bamboohr.list_bamboohr("acme", "Acme")[0]["url"] == "https://acme.bamboohr.com/careers/1"


def test_bamboohr_real_payload_shape_and_truncated_list(monkeypatch):
    """Forme réelle de waystone.bamboohr.com/careers/list (17/12/2026) : ville Senningerberg + état « Luxembourg », atsLocation vide."""
    real = {"meta": {"totalCount": 3}, "result": [
        {"id": "1470", "jobOpeningName": "Senior Associate - Corporate Secretarial Services (COE)", "departmentId": "1", "departmentLabel": "Corporate",
         "employmentStatusLabel": "Full-Time", "location": {"city": "Senningerberg", "state": "Luxembourg"}, "atsLocation": {"country": None, "state": None, "province": None, "city": None}},
        {"id": "1471", "jobOpeningName": "Associate - Corporate Secretarial Services", "location": {"city": "Cashel", "state": "Tipperary"}, "atsLocation": {"country": None}},
        {"id": "1472", "jobOpeningName": "Intern", "location": {"city": "Dublin", "state": "Dublin"}, "atsLocation": {"country": None}}]}
    monkeypatch.setattr(ats_util.requests, "get", lambda *a, **k: Resp(json.dumps(real)))
    assert [j["id"] for j in ats_bamboohr.list_bamboohr("waystone", "Waystone")] == ["1470"]
    real["meta"]["totalCount"] = 69
    with pytest.raises(RuntimeError, match="sur 69"):
        ats_bamboohr.list_bamboohr("waystone", "Waystone")


@pytest.mark.parametrize("body", ['{"a": 1}', "[]", '{"result": [{"id": "1"}]}'])
def test_bamboohr_bad_schema_raises(monkeypatch, body):
    monkeypatch.setattr(ats_util.requests, "get", lambda *a, **k: Resp(body))
    with pytest.raises(RuntimeError):
        ats_bamboohr.list_bamboohr("acme", "Acme")


def test_bamboohr_http_error_raises(monkeypatch):
    monkeypatch.setattr(ats_util.requests, "get", lambda *a, **k: Resp("", 404))
    with pytest.raises(RuntimeError, match="HTTP 404"):
        ats_bamboohr.fetch_bamboohr("acme", "Acme")


def test_wrappers_call_generic_readers(monkeypatch):
    seen = []
    monkeypatch.setattr(cssf_fonds_sources, "fetch_lever", lambda h, c, e: seen.append(("lv", h, c, e)) or [])
    monkeypatch.setattr(cssf_fonds_sources, "fetch_bamboohr", lambda a, e: seen.append(("bb", a, e)) or [])
    cssf_fonds_sources.fetch_harrison_street()
    cssf_fonds_sources.fetch_blueorchard()
    assert seen == [("lv", "api.lever.co", "harrisonst", "Harrison Street Luxembourg"), ("bb", "blueorchard", "BlueOrchard Luxembourg")]


def test_registered_once_and_callable():
    for name in W5:
        assert name in bank_sources.SOURCES and callable(bank_sources.SOURCES[name])
    assert len({bank_sources.SOURCES[n] for n in W5}) == len(W5)
    src = open(os.path.join(ROOT, "scripts", "bank_sources.py"), encoding="utf-8").read()
    keys = [k.value for n in ast.parse(src).body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "SOURCES" for k in n.value.keys]
    assert len(keys) == len(set(keys))


def _rows():
    with open(CSV, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def test_catalogue_schema_and_statuses():
    with open(CSV, encoding="utf-8", newline="") as f:
        assert next(csv.reader(f, delimiter=";")) == COLS
    rows = _rows()
    assert len(rows) > 1000
    assert {r["statut"] for r in rows} <= {"ajoutee", "deja_couverte", "abandonnee"}  # aucune ligne a_revoir
    assert all(r["raison"].strip() and r["liste_cssf"].strip() and r["date_verif"] == "2026-12-17" for r in rows)
    names = [r["entite"] for r in rows]
    assert len(names) == len(set(names))


def test_catalogue_ajoutee_and_deja_couverte_point_to_registry():
    rows = _rows()
    for r in rows:
        if r["statut"] == "ajoutee":
            key = r["raison"].split("«")[1].split("»")[0].strip()
            assert key in W5 and key in bank_sources.SOURCES and r["offres_lu"].isdigit() and r["stages_lu"].isdigit()
        elif r["statut"] == "deja_couverte":
            if r["raison"].startswith("source existante du registre : "):
                key = r["raison"].split(" : ", 1)[1].split(" ; ")[0]
                assert key in bank_sources.SOURCES, r["raison"]
            elif r["raison"].startswith("scanner dédié hors registre"):
                assert os.path.exists(os.path.join(ROOT, "scripts", "schroders_internships_scanner.py"))
            else:
                assert r["raison"].startswith("renvoi catalogue_"), r["raison"]
    assert sorted(r["entite"] for r in rows if r["statut"] == "ajoutee") == sorted(["HARRISON STREET SERVICES S.À R.L.", "BLUEORCHARD ASSET MANAGEMENT (LUXEMBOURG) S.A."])


def test_excluded_groups_are_not_probed():
    for r in _rows():
        if any(t in r["entite"].upper() for t in ("BNP PARIBAS", "PICTET", "FUNDPARTNER SOLUTIONS")):
            assert r["statut"] == "abandonnee" and r["raison"].startswith("exclu par consigne") and not r["url_carrieres"]
