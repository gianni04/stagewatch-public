"""Règle unique « ce titre est-il un stage ? » (scripts/internship_filter.keep_internship) + garde-fou anti-copies locales."""
import ast
import glob
import os
import re

import pytest

from internship_filter import is_internship, keep_internship, not_internship

KEPT = [
    "Stage - Risk Management", "Stagiaire Comptabilité", "Stagiaire (H/F)", "Stages Risk", "Stage de fin d'études M2",
    "Intern Finance", "Internship Audit", "Interns", "Fixed-Term Intern", "Trainee Auditor", "Traineeship Treasury",
    "Summer Analyst 2027", "Summer-Analyst", "Summer Associate", "Off-Cycle Analyst", "Off Cycle Intern",
    "Praktikum Treasury", "Praktikant (m/w/d)", "Praktikantin Compliance", "Pflichtpraktikum Controlling",
    "Sommerpraktikum Risk", "Praktika Controlling", "Placement Year Finance", "Graduate Programme Intern",
    "Stagiaire alternant", "Late-Stage Fund Intern", "Stages finance", "Trainees programme", "Stages d'ete", "Off-Cycle Intern",
]
DROPPED = [
    "Internal Auditor", "International Tax Manager", "Internal Control Analyst", "Private Placement Manager",
    "Early Stage Investment Analyst", "Senior Manager", "Data Analyst",
    "Alternance Finance", "Internship or Apprenticeship in Accounting", "Stage ou alternance", "Alternant Contrôle de gestion", "Apprentice Banker", "Apprenti Finance",
    "Werkstudent Controlling", "Working Student Finance", "Ausbildung Bankkaufmann", "Duales Studium Praktikum",
    "Graduate Programme Finance", "Intern (CDD)", "Stagiaire CDI", "VIE Finance Luxembourg",
]


@pytest.mark.parametrize("title", KEPT)
def test_keep_internship_kept(title):
    assert keep_internship(title)


@pytest.mark.parametrize("title", DROPPED)
def test_keep_internship_dropped(title):
    assert not keep_internship(title)


def test_empty_title():
    assert not is_internship("") and not is_internship(None) and not keep_internship("")
    assert not not_internship("")


def test_no_local_stage_regex_in_sources():
    """Les sources n'ont plus de regex de titre « stage » : seul keep_internship décide (signaux propres au site exclus)."""
    allowed = {"CONTRACT_RE", "STAGE_TYPE_RX", "KNOWN_TYPE_RX", "INTERN_FACET_RE", "EXCLUDE_RE", "EXCLUDE_RX",
               "POSTDOC_RE", "SPONTANEE_RE", "STAGE_CODE_RE", "TRAINEE_RE"}
    kw = re.compile(r"stag|intern|trainee|praktik|alternan|apprenti|summer|cdi", re.I)
    root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "sources")
    bad = []
    for f in sorted(glob.glob(os.path.join(root, "*.py"))):
        for n in ast.parse(open(f, encoding="utf-8").read()).body:
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and getattr(n.value.func, "attr", "") == "compile" \
                    and n.value.args and isinstance(n.targets[0], ast.Name) and n.targets[0].id not in allowed:
                try:
                    pat = ast.unparse(n.value.args[0])
                except Exception:
                    continue
                if kw.search(pat):
                    bad.append(f"{os.path.basename(f)}:{n.targets[0].id}")
    assert not bad, bad


def test_oracle_scan_filter_uses_central_rule():
    """scan_filters.is_internship = règle centrale ; « trainee »/« placement » seuls exigent le 2e signal Oracle (propre au site)."""
    from scan_filters import is_internship as oracle
    assert oracle("Summer Analyst 2027") and oracle("Praktikum Treasury") and oracle("Stagiaire (H/F)")
    assert oracle("Stage Permanent Risk") and oracle("Graduate Programme Intern")
    assert not oracle("Internal Auditor") and not oracle("Early Stage Analyst") and not oracle("Stagiaire CDI")
    assert not oracle("Trainee Auditor") and not oracle("Placement Student")
    assert oracle("Trainee Auditor", "Early Careers") and oracle("Placement Student", "Intern")
    assert not oracle("Private Placement Manager", "Early Careers") and not oracle("Graduate Trainee Programme", "Early Careers")


def test_bakertilly_title_rule_is_central(monkeypatch):
    import sources.bakertilly as bt

    class R:
        encoding = None
        text = ('<a href="/en/vacancies/trainee"><h2>Trainee</h2></a><a href="/en/vacancies/sa"><h2>Summer Analyst</h2></a>'
                '<a href="/en/vacancies/gp"><h2>Graduate Programme Finance</h2></a><a href="/en/vacancies/m"><h2>Senior Manager</h2></a>')
        def raise_for_status(self): pass

    monkeypatch.setattr(bt.requests, "get", lambda *a, **k: R())
    assert [j["title"] for j in bt.fetch_bakertilly()] == ["Trainee", "Summer Analyst"]


def test_intership_typo_accepted_and_lookalikes_rejected():
    from internship_filter import keep_internship
    assert keep_internship("INTERSHIP Reward Europe")
    assert keep_internship("Interships 2027 - Finance")
    assert not keep_internship("Internal Auditor")
    assert not keep_internship("International Sales Manager")
