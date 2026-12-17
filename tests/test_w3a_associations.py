"""Vague 3 associations (ACA, LPEA) : registre sans doublon et catalogue docs/catalogue_associations.csv cohérent avec le registre. Aucun réseau."""
import ast
import csv
import os
import re

import bank_sources

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV = os.path.join(ROOT, "docs", "catalogue_associations.csv")
COLS = ["entite", "association", "url_carrieres", "ats", "identifiant_ats", "statut", "raison", "offres_lu", "stages_lu", "date_verif"]
W3A = ["LPEA (offres des membres)", "EisnerAmper Luxembourg", "AIG Europe Luxembourg", "SI Insurance (Europe) / Sompo", "Lloyd's Insurance Company (Lloyd's Europe)",
       "Acolin Luxembourg (Broadridge)", "ICG Luxembourg", "Hogan Lovells Luxembourg", "Mourant Luxembourg", "Norton Rose Fulbright Luxembourg",
       "SEI Investments Luxembourg", "Triton Luxembourg", "Goodwin Procter Luxembourg", "Corpay Luxembourg", "FE fundinfo Luxembourg", "Avega Luxembourg",
       "Prime AIFM Luxembourg", "DM Financial Luxembourg", "Norvestor Luxembourg", "Pemberton Luxembourg", "RFA Luxembourg", "TPG Luxembourg", "Convex Europe",
       "Finologee", "IK Partners Luxembourg", "Simpson Thacher Luxembourg", "Carta Luxembourg"]
W3A += ["Embankment Luxembourg", "Legalfly Luxembourg", "PAI Partners Luxembourg"]  # vague 4 repasse JS (tests/test_w4j_sources.py)


def _rows():
    with open(CSV, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def test_w3a_registered_once_and_callable():
    for name in W3A:
        assert name in bank_sources.SOURCES and callable(bank_sources.SOURCES[name])
    assert len({bank_sources.SOURCES[n] for n in W3A}) == len(W3A)
    src = open(os.path.join(ROOT, "scripts", "bank_sources.py"), encoding="utf-8").read()
    keys = [k.value for n in ast.parse(src).body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "SOURCES" for k in n.value.keys]
    assert len(keys) == len(set(keys))  # aucune clé en double dans le littéral


def test_catalogue_associations_schema_and_statuses():
    with open(CSV, encoding="utf-8", newline="") as f:
        assert next(csv.reader(f, delimiter=";")) == COLS
    rows = _rows()
    assert len(rows) > 300
    assert {r["statut"] for r in rows} <= {"ajoutee", "deja_couverte", "abandonnee"}  # aucune ligne a_revoir
    assert all(r["raison"].strip() and r["date_verif"] in ("2026-12-15", "2026-12-16") and r["association"] in ("ACA", "LPEA", "ACA+LPEA") for r in rows)
    names = [r["entite"] for r in rows]
    assert len(names) == len(set(names))


def test_catalogue_associations_ajoutee_and_deja_couverte_point_to_registry():
    rows = _rows()
    for r in rows:
        if r["statut"] == "ajoutee":
            key = re.match(r"Source « (.+?) » ajoutée", r["raison"]).group(1)
            assert key in bank_sources.SOURCES and key in W3A and r["offres_lu"].isdigit() and r["stages_lu"].isdigit()
        elif r["statut"] == "deja_couverte":
            if r["raison"].startswith("scanner dédié hors registre"):  # seule exception : Schroders (scanner dédié)
                assert os.path.exists(os.path.join(ROOT, "scripts", "schroders_internships_scanner.py"))
            else:
                assert r["raison"].startswith("source existante du registre : ") and r["raison"].split(" : ", 1)[1] in bank_sources.SOURCES
    assert sum(r["statut"] == "ajoutee" for r in rows) == len(W3A) - 1  # LPEA = agrégateur, pas un membre
