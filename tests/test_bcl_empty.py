"""BCL : liste PERSIS vide légitime (message explicite) -> [] ; 0 carte sans ce message -> erreur (markup changé)."""
import os
import sys

import pytest
from bs4 import BeautifulSoup

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
from sources import bcl  # noqa: E402

EMPTY = ('<form><div class="alert"><span><lang persis-key="XSL.BmAusschreibungsuebersicht.NoResult">Leider konnten keine '
         'Ergebnisse ermittelt werden.</lang></span></div><h2 class="search-result-count">Keine Eintr&auml;ge gefunden</h2></form>'
         '<form><input name="anzDatensaetze" type="hidden" value="0"><input name="page_size" type="hidden" value="25"></form>')


def _patch(monkeypatch, html):
    soup = BeautifulSoup(html, "html.parser")
    monkeypatch.setattr(bcl, "_get", lambda url: soup)


def test_bcl_empty_listing_returns_empty(monkeypatch):
    _patch(monkeypatch, EMPTY)
    assert bcl.fetch_bcl() == [] and bcl._collect() == (0, [])


def test_bcl_zero_cards_without_message_still_raises(monkeypatch):
    for html in ("<html><body><p>autre</p></body></html>", EMPTY.replace("NoResult", "Autre"), EMPTY.replace('value="0"', 'value="7"')):
        _patch(monkeypatch, html)
        with pytest.raises(RuntimeError, match="aucun poste"):
            bcl.fetch_bcl()
