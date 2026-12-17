"""Vague 4 « repasse JS » associations : sources ajoutées et catalogue. Aucun réseau (fetch mockés)."""
import csv
import os

import bank_sources
from sources import w4j_sources

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAMES = ["Embankment Luxembourg", "Legalfly Luxembourg", "PAI Partners Luxembourg"]


def test_w4j_registered_once():
    for n in NAMES:
        assert callable(bank_sources.SOURCES[n])
    assert len({bank_sources.SOURCES[n] for n in NAMES}) == len(NAMES)


def test_w4j_delegate_to_generic_readers(monkeypatch):
    calls = []
    monkeypatch.setattr(w4j_sources, "fetch_personio", lambda a, e: calls.append(("personio", a, e)) or [])
    monkeypatch.setattr(w4j_sources, "fetch_recruitee", lambda h, e: calls.append(("recruitee", h, e)) or [])
    for n in NAMES:
        assert bank_sources.SOURCES[n]() == []
    assert calls == [("personio", "embankment", NAMES[0]), ("recruitee", "legalfly.recruitee.com", NAMES[1]),
                     ("recruitee", "careers.paipartners.com", NAMES[2])]


def test_w4j_catalogue_rows():
    with open(os.path.join(ROOT, "docs", "catalogue_associations.csv"), encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    assert not [r for r in rows if r["statut"] == "a_revoir"]
    repasse = [r for r in rows if r["date_verif"] == "2026-12-16" and (r["raison"].startswith("repasse 2026-12-16") or "repasse JS" in r["raison"] or "repasse du 2026-12-16" in r["raison"] or "recherche web 2026-12-16" in r["raison"])]
    assert len(repasse) >= 140
    assert not [r for r in rows if r["raison"].startswith("aucun lien carrières ni emploi") or "illisible le 2026-12-16" in r["raison"]]
