"""Vague 4 STATEC : lecteur Breezy, site Philharmonie, garde Skeeled « board 404 », enregistrement des sources ; fixtures locales, aucun réseau."""
import ast
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import ats_util  # noqa: E402
import bank_sources  # noqa: E402
from sources import ats_breezy, ats_skeeled, w4s_sites, w4s_sources  # noqa: E402


class Resp:
    def __init__(self, body, status=200):
        self.status_code, self.encoding, self.text = status, "utf-8", body

    def json(self):
        return json.loads(self.text)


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


def posting(i, name, places):
    return {"id": f"j{i}", "name": name, "url": f"https://acme.breezy.hr/p/j{i}",
            "locations": [{"name": f"{c}, {k}", "city": c, "country": {"id": k}} for c, k in places]}


BREEZY = [posting(1, "Stage Data", [("Luxembourg", "LU"), ("Brussels", "BE")]), posting(2, "Engineer", [("Luxembourg", "LU")]),
          posting(3, "Intern Lisbon", [("Lisbon", "PT")]), posting(4, "Trainee Paris", [("Paris", "FR")])]


def test_breezy_lists_lu_fr_offers_over_all_locations(net):
    calls = net(json.dumps(BREEZY))
    jobs = ats_breezy.list_breezy("acme", "X")
    assert calls == ["https://acme.breezy.hr/json"]
    assert [j["id"] for j in jobs] == ["j1", "j2", "j4"]
    assert jobs[0]["location"] == "Luxembourg, LU" and jobs[0]["url"].endswith("/p/j1")


def test_breezy_fetch_keeps_only_internship_titles(net):
    net(json.dumps(BREEZY))
    assert [j["id"] for j in ats_breezy.fetch_breezy("acme", "X")] == ["j1", "j4"]


def test_breezy_empty_list_is_real_empty(net):
    net("[]")
    assert ats_breezy.fetch_breezy("acme", "X") == []


@pytest.mark.parametrize("body", ['{"a": 1}', '[{"id": "x"}]'])
def test_breezy_bad_schema_raises(net, body):
    net(body)
    with pytest.raises(RuntimeError):
        ats_breezy.fetch_breezy("acme", "X")


def test_breezy_http_error_raises(net):
    net("", status=404)
    with pytest.raises(RuntimeError, match="HTTP 404"):
        ats_breezy.fetch_breezy("acme", "X")


PHIL = ('<section><ul class="c-career-list"><li class="career-list__item"><a href="/en/careers/trainee-stage-technician-mfx-00102" '
        'class="career-list__link">\n  Trainee - Stage technician (m/f/x)\n </a></li><li><a href="/en/careers/sales-customer-care-manager-00129">'
        'Sales &amp; Customer Care Manager</a></li></ul><a href="/en/careers/team">Team</a></section>')


def test_philharmonie_parses_list_and_keeps_stage(net):
    jobs = w4s_sites.parse_philharmonie(PHIL, "P")
    assert [(j["id"], j["title"]) for j in jobs] == [("00102", "Trainee - Stage technician (m/f/x)"), ("00129", "Sales & Customer Care Manager")]
    assert jobs[0]["url"] == "https://philharmonie.lu/en/careers/trainee-stage-technician-mfx-00102"
    calls = net(PHIL)
    assert [j["id"] for j in w4s_sites.fetch_philharmonie()] == ["00102"]
    assert calls == ["https://philharmonie.lu/en/careers"]


@pytest.mark.parametrize("body", ["<html>rien</html>", '<ul class="c-career-list"></ul>'])
def test_philharmonie_unrecognised_page_raises(body):
    with pytest.raises(RuntimeError):
        w4s_sites.parse_philharmonie(body, "P")


def test_skeeled_unknown_board_raises_instead_of_empty(net):
    flat = [["ShallowReactive", 1], {"page": 2}, {"resource": 3, "offers": 4}, None, [],
            '[GET] "http://vulcan-api/v2/boards/zz": 404 Not Found']
    flat[2] = {"resource": 3, "offers": 4}
    body = '<script id="__NUXT_DATA__">' + json.dumps(flat) + "</script>"
    net(body)
    with pytest.raises(RuntimeError, match="board introuvable"):
        ats_skeeled.fetch_skeeled("zz", "X")


def test_wrappers_call_generic_readers(monkeypatch):
    seen = []
    monkeypatch.setattr(w4s_sources, "fetch_skeeled", lambda b, e: seen.append(("sk", b, e)) or [])
    monkeypatch.setattr(w4s_sources, "fetch_lever", lambda h, c, e: seen.append(("lv", h, c, e)) or [])
    monkeypatch.setattr(w4s_sources, "fetch_successfactors", lambda h, b, e: seen.append(("sf", h, b, e)) or [])
    monkeypatch.setattr(w4s_sources, "fetch_phenom", lambda b, p, e: seen.append(("ph", b, p, e)) or [])
    monkeypatch.setattr(w4s_sources, "fetch_breezy", lambda a, e: seen.append(("bz", a, e)) or [])
    for f in (w4s_sources.fetch_snhbm, w4s_sources.fetch_inca, w4s_sources.fetch_sfeir, w4s_sources.fetch_pminternational, w4s_sources.fetch_liser,
              w4s_sources.fetch_melia, w4s_sources.fetch_thales, w4s_sources.fetch_dhl, w4s_sources.fetch_cronos):
        assert f() == []
    assert seen == [("sk", "668d0b9e19cc935285905586", "SNHBM"), ("sk", "69d765fa351a7b5f3d3558be", "INCA Ingénieurs Conseils Associés"),
                    ("lv", "api.lever.co", "sfeir", "Sfeir Benelux"), ("lv", "api.eu.lever.co", "pm-international", "PM-International"),
                    ("sf", "jobs.liser.lu", "", "LISER"), ("sf", "careers.melia.com", "", "Meliá Luxembourg"),
                    ("ph", "https://careers.thalesgroup.com", "/global/en", "Thales Luxembourg"),
                    ("ph", "https://careers.dhl.com", "/global/en", "DHL Express Luxembourg"), ("bz", "cronoseuropa", "Cronos Europa Luxembourg")]


NEW_KEYS = ["SNHBM", "INCA Ingénieurs Conseils Associés", "Sfeir Benelux", "PM-International", "LISER", "Meliá Luxembourg",
            "Thales Luxembourg", "DHL Express Luxembourg", "Cronos Europa Luxembourg", "Philharmonie Luxembourg", "Losch Luxembourg", "Päiperléck"]


def test_registry_has_wave4_sources_once_without_duplicate_keys():
    tree = ast.parse((Path(__file__).parent.parent / "scripts" / "bank_sources.py").read_text(encoding="utf-8"))
    keys = [k.value for n in ast.walk(tree) if isinstance(n, ast.Dict) for k in n.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
    assert len(keys) == len(set(keys))
    assert all(keys.count(k) == 1 and callable(bank_sources.SOURCES[k]) for k in NEW_KEYS)
    assert len({bank_sources.SOURCES[k] for k in NEW_KEYS}) == len(NEW_KEYS)


def losch_card(i, title, loc="Kockelscheuer", firm="Losch Services S.à r.l."):
    return (f'<div class="job-item " data-location="{loc}"><div class="job-details"><div class="job-location">{loc}</div>'
            f'<h3 class="job-title">{title}</h3><div class="job-garage">{firm}</div></div>'
            f'<a href="/en/open-vacancies/detail/x-{i}/vn{i}" class="btn black">Read more</a></div>')


LOSCH = "<section>" + "".join([losch_card(1, "Accountant [m/f/d]"), losch_card(2, "Internship in administration and sales"),
                               losch_card(3, "Marketing Student Employee [m/f/d]"), losch_card(4, "Student Employee - Sales"),
                               losch_card(5, "Apprentice Driving Instructor [m/f/d]")]) + "</section>"


def test_losch_parse_and_fetch_keep_stage_and_student_jobs(net):
    jobs = w4s_sites.parse_losch(LOSCH, "L")
    assert [j["id"] for j in jobs] == ["vn1", "vn2", "vn3", "vn4", "vn5"] and jobs[0]["location"] == "Kockelscheuer, Luxembourg"
    assert jobs[0]["url"] == "https://career.losch-group.lu/en/open-vacancies/detail/x-1/vn1" and jobs[0]["company"] == "Losch Services S.à r.l."
    calls = net(LOSCH)
    out = {j["id"]: j for j in w4s_sites.fetch_losch()}
    assert calls == ["https://career.losch-group.lu/en/open-vacancies"]
    assert set(out) == {"vn2", "vn3", "vn4"} and out["vn3"]["kind"] == "job_etudiant" and "kind" not in out["vn2"]


@pytest.mark.parametrize("body", ["<html>rien</html>", '<div class="job-item "><div class="job-location">x</div></div>'])
def test_losch_unrecognised_page_raises(body):
    with pytest.raises(RuntimeError):
        w4s_sites.parse_losch(body, "L")


def pl_card(ref, title, ctype, place="Wormeldange-Haut"):
    return (f'<a\n href="https://www.paiperleck.lu/job/{ref.lower()}/" data-job-card data-job-type-slugs="{ctype}" data-job-reference="{ref}" class="c">'
            f'<h3 title="{title}">\n {title}\n </h3><p><span>Lieu :</span> {place}</p></a>')


PL = "".join([pl_card("REF-1", "Marketing &amp; Sponsoring (M/F)", "stage-alternant-12-mois"), pl_card("REF-2", "Aide-Soignant(e) en stage d’adaptation (M/F)", "cdi"),
              pl_card("REF-3", "Agent polyvalent (M/F)", "cdi", "Beaufort, Bissen")])


def test_paiperleck_keeps_only_explicit_stage_contracts(net):
    jobs = w4s_sites.parse_paiperleck(PL, "P")
    assert [j["id"] for j in jobs] == ["REF-1", "REF-2", "REF-3"] and jobs[0]["title"] == "Marketing & Sponsoring (M/F)"
    assert jobs[2]["location"] == "Beaufort, Bissen, Luxembourg"
    net(PL)
    assert [j["id"] for j in w4s_sites.fetch_paiperleck()] == ["REF-1"]  # « stage d'adaptation » (CDI de soignant) exclu


def test_paiperleck_unrecognised_page_raises():
    with pytest.raises(RuntimeError):
        w4s_sites.parse_paiperleck("<html>rien</html>", "P")


def test_employers_catalogue_is_complete_and_consistent():
    import csv
    import re
    rows = list(csv.reader((Path(__file__).parent.parent / "docs" / "catalogue_employeurs.csv").open(encoding="utf-8", newline=""), delimiter=";"))[1:]
    assert [int(r[2]) for r in rows] == list(range(1, 388))
    assert {r[6] for r in rows} <= {"ajoutee", "deja_couverte", "abandonnee"}  # aucune ligne a_revoir
    assert all(len(r) == 11 and r[7].strip() and r[0] == r[0].strip() for r in rows)
    for r in rows:
        for key in re.findall(r"clé du registre SOURCES : '([^']+)'", r[7]):
            assert key in bank_sources.SOURCES, (r[0], key)
        if r[6] == "ajoutee":
            assert r[8].isdigit() and r[9].isdigit(), r[0]
