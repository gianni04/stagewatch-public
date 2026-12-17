"""Société Générale : tenant Oracle CX_1 (liste publique + sondage). Fixture JSON, aucun réseau."""
import json
import os

import pytest

import banks_scanner
import oracle_probe as op
from sources import sg_oracle

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "sg_oracle_list.json")
BANK = "Société Générale Luxembourg"
HOST = "fa-erng-saasfaprod1.fa.ocs.oraclecloud.com"


class Resp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code, self._payload, self.text = status, payload, text

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class Sess:
    def __init__(self, payload, robots=404, robots_text=""):
        self.headers, self.payload, self.robots, self.robots_text, self.calls = {}, payload, robots, robots_text, []

    def get(self, url, **k):
        self.calls.append((url, k.get("params")))
        if url.endswith("robots.txt"):
            return Resp(self.robots, text=self.robots_text)
        return Resp(200, self.payload)


def _payload():
    with open(FIX, encoding="utf-8") as f:
        return json.load(f)


def _patch(monkeypatch, payload=None, **kw):
    s = Sess(payload if payload is not None else _payload(), **kw)
    monkeypatch.setattr(sg_oracle.requests, "Session", lambda: s)
    monkeypatch.setattr(sg_oracle.time, "sleep", lambda *_: None)
    return s


def test_list_keeps_fr_internships_only(monkeypatch):
    _patch(monkeypatch)
    jobs = sg_oracle.fetch_sg_oracle()
    ids = [j["id"] for j in jobs]
    assert "1375" in ids and "1281" in ids and "12" in ids
    assert "1095" not in ids  # CDD
    assert "324" not in ids and "391" not in ids  # titre sans mot de stage : vient de sg.py
    assert all(j["country"] == "FR" for j in jobs)  # IN / RO écartés
    j = next(x for x in jobs if x["id"] == "1375")
    assert j["title"] == "Stage - Conseil Marche des Particuliers"
    assert j["location"] == "Rouen, Normandie, France"
    assert j["url"] == f"https://{HOST}/hcmUI/CandidateExperience/fr/sites/CX_1/job/1375"


def test_robots_disallow_stops(monkeypatch):
    _patch(monkeypatch, robots=200, robots_text="User-agent: *\nDisallow: /\n")
    with pytest.raises(RuntimeError, match="robots"):
        sg_oracle.fetch_sg_oracle()


def test_wrong_site_or_schema_raises(monkeypatch):
    p = _payload()
    p["items"][0]["SiteNumber"] = "AUTRE"
    _patch(monkeypatch, p)
    with pytest.raises(RuntimeError, match="site inattendu"):
        sg_oracle.fetch_sg_oracle()
    _patch(monkeypatch, {"items": []})
    with pytest.raises(RuntimeError, match="schéma"):
        sg_oracle.fetch_sg_oracle()


def test_empty_page_before_total_raises(monkeypatch):
    p = _payload()
    p["items"][0]["TotalJobsCount"], p["items"][0]["requisitionList"] = 5, []
    _patch(monkeypatch, p)
    with pytest.raises(RuntimeError, match="page vide"):
        sg_oracle.fetch_sg_oracle()


def test_merge_same_id_sg_wins_and_unique_ids_dedups(monkeypatch):
    _patch(monkeypatch)
    sg_job = {"id": "1375", "title": "Stage - Conseil Marche des Particuliers", "location": "Rouen, France, Normandie",
              "url": "https://careers.societegenerale.com/offres-d-emploi/x-1375-fr"}
    disguised = {"id": "391", "title": "Stage - Chargé de Mission - Risk Market Activities", "location": "France", "url": "u391"}
    merged = banks_scanner.unique_ids(BANK, sg_oracle.fetch_sg_with_oracle(lambda: [sg_job, disguised]))
    assert [j["id"] for j in merged].count("1375") == 1
    assert next(j for j in merged if j["id"] == "1375")["url"].startswith("https://careers.societegenerale.com")
    assert "391" in [j["id"] for j in merged] and "1281" in [j["id"] for j in merged]  # 1281 : Oracle seul


def test_oracle_outage_keeps_sg_list(monkeypatch):
    def boom():
        raise RuntimeError("HTTP 500")
    monkeypatch.setattr(sg_oracle, "fetch_sg_oracle", boom)
    sg_job = {"id": "A", "title": "Stage X", "location": "France", "url": "u"}
    assert sg_oracle.fetch_sg_with_oracle(lambda: [sg_job]) == [sg_job]


def test_sg_failure_propagates():
    def boom():
        raise RuntimeError("SG KO")
    with pytest.raises(RuntimeError, match="SG KO"):
        sg_oracle.fetch_sg_with_oracle(boom)


def test_registered_in_sources_and_probe():
    assert BANK in banks_scanner.SOURCES
    assert (BANK, HOST, "CX_1") in op.HOSTS
