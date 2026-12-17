"""Sources Candriam et SES : hors reseau (reponses minimales en ligne)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
from sources import candriam, ses  # noqa: E402


class Resp:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


def _item(n, title, contract, country):
    return (f'<li class="ts-offer-list-item"><h3><a class="ts-offer-list-item__title-link " href="/job/job-x_{n}.aspx" '
            f'title="t">{title}</a></h3><ul class="ts-offer-list-item__description ">'
            f'<li>{contract}</li><li>Fam</li><li class="noBorder">{country}</li></ul></li>')


def _cand(monkeypatch, body, total):
    page = f"<title>CANDRIAM - Search results({total} vacancies/1)-Display all</title>" + body
    monkeypatch.setattr(candriam.requests, "get", lambda *a, **k: Resp(page))


def test_candriam_keeps_lu_internship(monkeypatch):
    _cand(monkeypatch, _item(1, "Fund Analyst Intern F/M", "Internship", "Luxembourg"), 1)
    assert candriam.fetch_candriam() == [{"id": "1", "title": "Fund Analyst Intern F/M", "location": "Luxembourg",
                                          "url": "https://jobs.candriam.com/job/job-x_1.aspx"}]


def test_candriam_broken_structure_raises(monkeypatch):
    monkeypatch.setattr(candriam.requests, "get", lambda *a, **k: Resp("<html>nouvelle page</html>"))
    with pytest.raises(RuntimeError):
        candriam.fetch_candriam()
    _cand(monkeypatch, "<p>rien</p>", 3)
    with pytest.raises(RuntimeError):
        candriam.fetch_candriam()


def test_candriam_drops_non_lu_and_non_internship(monkeypatch):
    body = (_item(1, "Analyst Intern F/M", "Internship", "Sweden") + _item(2, "Fund Manager F/M", "Permanent", "Luxembourg"))
    _cand(monkeypatch, body, 2)
    assert candriam.fetch_candriam() == []


def test_candriam_keeps_france_internship(monkeypatch):
    _cand(monkeypatch, _item(1, "Fund Analyst Intern F/M", "Internship", "France"), 1)
    assert [j["id"] for j in candriam.fetch_candriam()] == ["1"]


def _sitemap(*slugs):
    return "<urlset>" + "".join(f"<url><loc>https://careers.ses.com/job/{s}/</loc></url>" for s in slugs) + "</urlset>"


def test_ses_keeps_betzdorf_internship(monkeypatch):
    xml = _sitemap("Betzdorf-Finance-Intern,-Controlling/123", "Betzdorf-Senior-Engineer,-Payload/124")
    monkeypatch.setattr(ses.requests, "get", lambda *a, **k: Resp(xml))
    out = ses.fetch_ses()
    assert [j["id"] for j in out] == ["123"] and out[0]["location"] == "Betzdorf"
    assert out[0]["url"].endswith("/job/Betzdorf-Finance-Intern,-Controlling/123/")


def test_ses_broken_structure_raises(monkeypatch):
    monkeypatch.setattr(ses.requests, "get", lambda *a, **k: Resp("<html>x</html>"))
    with pytest.raises(RuntimeError):
        ses.fetch_ses()
    monkeypatch.setattr(ses.requests, "get", lambda *a, **k: Resp(_sitemap("McLean-Intern/9")))
    with pytest.raises(RuntimeError):
        ses.fetch_ses()


def test_ses_drops_non_lu_and_non_internship(monkeypatch):
    xml = _sitemap("McLean-Summer-Intern/1", "Betzdorf-Engineer,-Payload/2")
    monkeypatch.setattr(ses.requests, "get", lambda *a, **k: Resp(xml))
    assert ses.fetch_ses() == []
