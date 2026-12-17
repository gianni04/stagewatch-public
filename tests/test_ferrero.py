"""Ferrero : liste LU sans filtre de contrat, pagination jusqu'à la page vide. Aucun réseau (fixtures HTML en .txt)."""
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures"


def _fx(name):
    return (FIX / f"ferrero_{name}.html.txt").read_text(encoding="utf8")


def _patch(monkeypatch, pages):
    from sources import ferrero as fe
    seen = []

    def get(url, params=None):
        seen.append(dict(params))
        return pages(params["page"])

    monkeypatch.setattr(fe, "_get", get)
    monkeypatch.setattr(fe.time, "sleep", lambda s: None)
    return fe, seen


def test_legit_empty_list_returns_empty(monkeypatch):
    fe, _ = _patch(monkeypatch, lambda p: _fx("empty"))
    assert fe.fetch_ferrero() == []


def test_broken_page_raises(monkeypatch):
    fe, _ = _patch(monkeypatch, lambda p: _fx("broken"))
    with pytest.raises(RuntimeError, match="structure"):
        fe.fetch_ferrero()


def test_paginates_to_empty_page_and_keeps_non_internship_contract(monkeypatch):
    fe, seen = _patch(monkeypatch, lambda p: {0: _fx("page0"), 1: _fx("page1")}.get(p, _fx("end")))
    got = {o["id"] for o in fe.fetch_ferrero()}
    # 2 = « Intern » au contrat Fixed Term : gardé ; 5 = Intern au contrat Temporary : gardé ; 3 Permanent : écarté ; 4 = « INTERSHIP Reward Europe » (faute du site) au contrat Internship : gardé
    assert got == {"1", "2", "4", "5"}
    assert [p["page"] for p in seen] == [0, 1, 2]
    assert all(p == {"country": "Luxembourg", "page": p["page"]} for p in seen)  # aucun filtre de contrat côté serveur


def test_cap_reached_without_end_raises(monkeypatch):
    fe, _ = _patch(monkeypatch, lambda p: _fx("page0").replace('field--name-field-id">', f'field--name-field-id">p{p}-'))
    with pytest.raises(RuntimeError, match="MAX_PAGES"):
        fe.fetch_ferrero()


def test_empty_page_midway_without_marker_raises(monkeypatch):
    fe, _ = _patch(monkeypatch, lambda p: _fx("page0") if p == 0 else _fx("broken"))
    with pytest.raises(RuntimeError, match="structure"):
        fe.fetch_ferrero()
