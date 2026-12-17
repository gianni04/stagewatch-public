"""EFG (tenant Oracle eqai), sondage par numéro, et lieu absent des offres Workday (Accenture). Aucun réseau."""
import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import bank_sources  # noqa: E402
import http_util  # noqa: E402
import oracle_probe  # noqa: E402
from sources import ats_oracle, ats_workday  # noqa: E402
from test_ats_sources import Resp, net, wd_page  # noqa: E402,F401  (fixture net)

HOST = "fa-eqai-saasfaprod1.fa.ocs.oraclecloud.com"


def test_efg_registered_and_probe_key():
    assert bank_sources.SOURCES["EFG Bank Luxembourg"] is ats_oracle.fetch_efg
    assert ("EFG Bank Luxembourg", HOST, "CX_1001") in oracle_probe.HOSTS  # même clé que la liste : anti-doublon prepub / banks_known
    assert not http_util.source_uses_workday(ats_oracle.fetch_efg)


def test_efg_fetch_filters_lu_internships(net):
    rows = [{"Id": 6638, "Title": "Internship - Global Fund Services - Fund Administration", "PrimaryLocation": "Luxembourg", "PrimaryLocationCountry": "LU"},
            {"Id": 6382, "Title": "Business Risk Manager - ICS", "PrimaryLocation": "Luxembourg", "PrimaryLocationCountry": "LU"},
            {"Id": 6624, "Title": "Global Markets Summer Intern (Singapore)", "PrimaryLocation": "Singapore", "PrimaryLocationCountry": "SG"}]
    net(lambda u, p, b: Resp({"items": [{"SiteNumber": "CX_1001", "TotalJobsCount": 39 if "keyword=" not in p["finder"] else 3,
                                         "requisitionList": rows if "keyword=" in p["finder"] else []}]}))
    out = ats_oracle.fetch_efg()
    assert [j["id"] for j in out] == ["6638"] and out[0]["entity"] == "EFG Bank Luxembourg"
    assert out[0]["url"] == f"https://{HOST}/hcmUI/CandidateExperience/en/sites/CX_1001/job/6638"


def _acc(n, title, city="Luxembourg", bullets=None, **extra):
    return {"title": title, "externalPath": f"/job/{city}/{title.replace(' ', '-')}_R0000{n}", "postedOn": "Posted 4 Days Ago",
            "bulletFields": bullets if bullets is not None else [f"R0000{n}", city], **extra}


def test_workday_without_locationstext_deduces_location(net):
    postings = [_acc(1, "Internship Risk"), _acc(2, "Internship Brussels", "Brussels"),
                _acc(3, "Intern Negotiable", "Luxembourg", ["R00003", "Location Negotiable"]),
                _acc(4, "Internship London", "London", ["R00004"])]
    net(lambda u, p, b: Resp(wd_page(postings)))
    out = ats_workday.list_workday("accenture.wd103.myworkdayjobs.com", "accenture", ["AccentureCareers"], "Accenture Luxembourg")
    assert [j["id"] for j in out] == ["R00001", "R00003"] and out[0]["location"] == "Luxembourg"
    assert [j["id"] for j in ats_workday.fetch_accenture()] == ["R00001", "R00003"]


def test_workday_unlocatable_offers_ignored_with_warning_unless_majority(net, caplog):
    bad = {"title": "Internship X", "externalPath": "/R1", "bulletFields": ["R1"]}  # ni lieu, ni puce, ni segment de ville
    good = [_acc(i, f"Internship {i}") for i in (1, 2)]
    net(lambda u, p, b: Resp(wd_page(good + [bad])))
    with caplog.at_level(logging.WARNING, logger="ats_workday"):
        out = ats_workday.list_workday("h.wd3.myworkdayjobs.com", "t", ["S"], "Ent")
    assert len(out) == 2 and "sans lieu" in caplog.text
    net(lambda u, p, b: Resp(wd_page(good[:1] + [bad, dict(bad, externalPath="/R2")])))
    with pytest.raises(RuntimeError, match="sans lieu"):
        ats_workday.list_workday("h.wd3.myworkdayjobs.com", "t", ["S"], "Ent")
    net(lambda u, p, b: Resp(wd_page([{"title": "", "externalPath": "/job/L/x_R1"}])))
    with pytest.raises(RuntimeError, match="incomplète"):  # titre ou chemin absent : toujours une erreur
        ats_workday.list_workday("h.wd3.myworkdayjobs.com", "t", ["S"], "Ent")


def test_accenture_registered_and_workday_limiter():
    assert bank_sources.SOURCES["Accenture Luxembourg"] is ats_workday.fetch_accenture
    assert http_util.source_uses_workday(ats_workday.fetch_accenture)
