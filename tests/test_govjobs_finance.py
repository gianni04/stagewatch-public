"""GovJobs : stages finance / economie de l'Etat (ministeres, pas seulement l'AED). Sans reseau (fixture = page reelle 2026-12-15)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from sources import aed  # noqa: E402
from scope import in_scope  # noqa: E402
from internship_filter import keep_internship  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "govjobs_stages.html.txt")


def _card(i, title, ministere, admin="Département ministériel"):
    return (f'<article class="search-result--job"><h2 class="article-title"><a href="{aed.LIST_PATH_PREFIX}x-{i}.html">{title}</a></h2>'
            f'<ul class="article-custom"><li><span>Ministère</span><b>{ministere}</b></li>'
            f'<li><span>Administration</span><b>{admin}</b></li><li><span>Lieu</span><b>Luxembourg</b></li>'
            f'<li><span>Durée du stage</span><b>3 mois</b></li></ul></article>')


def _page(cards):
    n = len(cards)
    return ("<html><body>"
            f'<details class="filter"><summary>Niveau d\'études</summary><a class="filter-value">Bac+3 ({n})</a></details>'
            f'<details class="filter"><summary>Durée du stage</summary><a class="filter-value">3 mois ({n})</a></details>'
            + "".join(cards) + "</body></html>")


def test_real_page_keeps_finance_and_economy_ministries():
    html = open(FIX, encoding="utf-8", errors="replace").read()
    jobs, total = aed._parse_listing(html)
    assert total == len(jobs) == 2
    assert {j["entity"] for j in jobs} == {"Ministère des Finances", "Ministère de l'Économie"}
    for j in jobs:
        assert in_scope(j["location"], j["title"]) and keep_internship(j["title"])


def test_other_ministry_dropped_unless_finance_title():
    cards = [_card(1, "Stage - Gestionnaire de dossiers (m/f)", "Ministère de la Culture"),
             _card(2, "Stage en analyse financière", "Ministère de la Justice"),
             _card(3, "Stage de communication", "Ministère des Finances", "Trésorerie de l'État"),
             _card(4, "Stage", "Ministère de l'Éducation nationale")]
    ids = [j["id"] for j in aed._parse_listing(_page(cards))[0]]
    assert ids == ["govjobs-2", "govjobs-3"]
