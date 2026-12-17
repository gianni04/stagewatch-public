"""Lot 4 : AED, Raiffeisen, TMF, UBS (sans reseau : requetes HTTP simulees, reponses minimales en ligne).

Pour chaque source : (a) un stage LU retenu, (b) structure cassee -> leve, (c) cas bruyant des logs corrige."""
import logging
import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
from sources import aed, raiffeisen, tmf, ubs  # noqa: E402


class Resp:
    def __init__(self, text="", status=200, data=None):
        self.text, self.status_code, self._data = text, status, data
        self.content = text.encode("utf-8")
        self.headers = {}

    def json(self):
        if self._data is None:
            raise ValueError("pas du JSON")
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


# ---------------------------------------------------------------- AED

def _aed_card(i, title="Stage en droit fiscal", admin="Administration de l'enregistrement, des domaines et de la TVA"):
    return (f'<article class="search-result--job"><h2 class="article-title"><a href="{aed.LIST_PATH_PREFIX}x-{i}.html">'
            f'{title}</a></h2><ul class="article-custom"><li><span>Administration</span><b>{admin}</b></li>'
            f'<li><span>Lieu</span><b>Luxembourg</b></li><li><span>Durée du stage</span><b>3 mois</b></li></ul></article>')


def _aed_page(cards, facet_duree=None, facet_niveau=None):
    n = len(cards)
    fd = n if facet_duree is None else facet_duree
    fn = n if facet_niveau is None else facet_niveau
    return ("<html><body>"
            f'<details class="filter"><summary>Niveau d\'études</summary><a class="filter-value">Bac+3 ({fn})</a></details>'
            f'<details class="filter"><summary>Durée du stage</summary><a class="filter-value">3 mois ({fd})</a></details>'
            + "".join(cards) + "</body></html>")


def test_aed_keeps_lu_stage(monkeypatch):
    monkeypatch.setattr(aed, "_get_listing_html", lambda: _aed_page([_aed_card(1)]))
    assert aed.fetch_aed() == [{"id": "govjobs-1", "title": "Stage en droit fiscal", "location": "Luxembourg",
                                "url": "https://govjobs.public.lu" + aed.LIST_PATH_PREFIX + "x-1.html",
                                "entity": "Administration de l'enregistrement, des domaines et de la TVA"}]


def test_aed_broken_structure_raises(monkeypatch):
    monkeypatch.setattr(aed, "_get_listing_html", lambda: "<html><body><p>rien</p></body></html>")
    with pytest.raises(aed.AEDFetchError, match="structure HTML changee"):
        aed.fetch_aed()
    # liste non vide mais plus de champ « administration » : structure changee, pas un vrai 0
    page = _aed_page([_aed_card(1)]).replace("<span>Administration</span>", "<span>Autre</span>")
    monkeypatch.setattr(aed, "_get_listing_html", lambda: page)
    with pytest.raises(aed.AEDFetchError, match="administration"):
        aed.fetch_aed()


def test_aed_facet_counter_off_by_one_is_not_an_error(monkeypatch):
    """Logs : « facette 'duree du stage' = 5 mais 4 annonces lues » x119. Les facettes GovJobs sont incoherentes
    avec la liste (5 vs 4) : seul un resultat nettement tronque (< moitie) doit lever."""
    cards = [_aed_card(i) for i in range(1, 5)]
    monkeypatch.setattr(aed, "_get_listing_html", lambda: _aed_page(cards, facet_duree=5, facet_niveau=4))
    assert len(aed.fetch_aed()) == 4
    monkeypatch.setattr(aed, "_get_listing_html", lambda: _aed_page(cards, facet_duree=20))
    with pytest.raises(aed.AEDFetchError, match="non fiable"):
        aed.fetch_aed()


# ---------------------------------------------------------------- Raiffeisen

def _raif_job(nid, title, alias, worktime):
    return {"drupal_internal__nid": nid, "title": title, "path": {"alias": "/" + alias},
            "field_list_worktime_name": worktime}


RAIF_OK = {"data": [_raif_job(1306, "Stage IT (M/F/X)", "stage-it-mfx", "Stage"),
                    _raif_job(1304, "Conseiller Entreprises (M/F/X)", "conseiller-entreprises-mfx", "Temps plein")],
           "meta": {"count": 2}}


def _raif_fetch(monkeypatch, resp):
    monkeypatch.setattr(raiffeisen, "_robots_rules", lambda session: [])
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **kw: resp)
    return raiffeisen.fetch_raiffeisen()


def test_raiffeisen_keeps_stage_only(monkeypatch):
    assert _raif_fetch(monkeypatch, Resp(data=RAIF_OK)) == [
        {"id": "1306", "title": "Stage IT (M/F/X)", "location": "Luxembourg", "legacy_ids": ["stage-it-mfx"],
         "url": "https://allaboutyourcareer.raiffeisen.lu/fr/stage-it-mfx"}]


def test_raiffeisen_api_structure_changed_raises(monkeypatch):
    for bad in ({"data": [], "meta": {"count": 0}}, {"foo": 1}, {"data": RAIF_OK["data"], "meta": {"count": 5}}):
        with pytest.raises(raiffeisen.StructureChanged):
            _raif_fetch(monkeypatch, Resp(data=bad))
    renamed = {"data": [_raif_job(1306, "Stage IT", "stage-it-mfx", "Zzz")], "meta": {"count": 1}}
    with pytest.raises(raiffeisen.StructureChanged, match="type de contrat"):  # libelles de contrat changes
        _raif_fetch(monkeypatch, Resp(data=renamed))


def test_raiffeisen_transient_pages_are_network_class_not_structure(monkeypatch):
    """Page d'erreur / 404 / reponse non JSON = transitoire (nouvel essai), jamais [] ni changement de structure."""
    import banks_scanner as bs
    for resp in (Resp("<html>erreur</html>"), Resp("<html>erreur</html>", status=404)):
        with pytest.raises(raiffeisen.PageTransitoire, match="transitoire") as ei:
            _raif_fetch(monkeypatch, resp)
        assert not isinstance(ei.value, raiffeisen.StructureChanged)
        assert bs.is_network_error(ei.value)  # => fetch_with_retry fait 1 nouvel essai espace
    pages = [Resp("<html>erreur</html>"), Resp(data=RAIF_OK)]  # via fetch_with_retry : 1er rendu degrade, 2e bon
    monkeypatch.setattr(bs.time, "sleep", lambda s: None)
    monkeypatch.setattr(raiffeisen, "_robots_rules", lambda session: [])
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **kw: pages.pop(0))
    assert [o["id"] for o in bs.fetch_with_retry("Raiffeisen", raiffeisen.fetch_raiffeisen)] == ["1306"]


# ---------------------------------------------------------------- TMF

def _tmf_list(jobs):
    n = len(jobs)
    head = f'<span aria-label="{n} results"></span>' if n else ""
    return head + "".join(
        f'<a href="https://tmf.avature.net/careersmarketplace/JobDetail/s-{i}/{i}" class="x">{t}</a>' for i, t in jobs)


def _tmf_detail(loc):
    return ('<div class="article__content__view__field__label">Location</div>'
            f'<div class="article__content__view__field__value">{loc}</div>')


class TmfSite:
    """requests.get simule : liste par mot-cle, fiches par id ; une valeur Exception est levee puis consommee."""

    def __init__(self, monkeypatch, lists, details):
        self.lists, self.details, self.calls = lists, details, []
        monkeypatch.setattr(tmf.requests, "get", self.get)
        monkeypatch.setattr(tmf.time, "sleep", lambda s: None)
        monkeypatch.setattr(tmf, "detail_cache", lambda source, keys: {})
        monkeypatch.setattr(tmf, "save_detail_cache", lambda source, cache: None)

    def get(self, url, headers=None, timeout=None, params=None):
        self.calls.append((url, (params or {}).get("search")))
        if params is not None:
            out = self.lists.get(params["search"], _tmf_list([]))
        else:
            out = self.details[url.rsplit("/", 1)[-1]]
        if isinstance(out, list):  # file de reponses successives
            out = out.pop(0)
        if isinstance(out, Exception):
            raise out
        return Resp(out)


def test_tmf_keeps_lu_intern_and_queries_more_keywords(monkeypatch):
    site = TmfSite(monkeypatch, {"internship": _tmf_list([(1, "Accounting Internship")])},
                   {"1": _tmf_detail("Luxembourg")})
    got = tmf.fetch_tmf()
    assert got == [{"id": "1", "title": "Accounting Internship", "location": "Luxembourg",
                    "url": "https://tmf.avature.net/careersmarketplace/JobDetail/s-1/1"}]
    assert {kw for _, kw in site.calls if kw} == set(tmf.KEYWORDS) >= {"internship", "stage", "trainee"}


def test_tmf_no_offer_anywhere_raises(monkeypatch):
    TmfSite(monkeypatch, {}, {})
    with pytest.raises(RuntimeError, match="aucune offre"):
        tmf.fetch_tmf()


def test_tmf_read_timeout_retried_once_then_raises(monkeypatch):
    """Logs : 57 ReadTimeout sur tmf.avature.net : 1 nouvel essai espace sur la requete fautive."""
    boom = requests.ReadTimeout("Read timed out")
    site = TmfSite(monkeypatch, {"intern": [boom, _tmf_list([(2, "Audit Intern")])]}, {"2": _tmf_detail("Luxembourg")})
    assert [o["id"] for o in tmf.fetch_tmf()] == ["2"]
    assert site.calls[:2] == [(tmf.SEARCH, "intern")] * 2  # 2 appels pour le meme mot-cle
    TmfSite(monkeypatch, {"intern": [boom, boom, boom]}, {})
    with pytest.raises(requests.ReadTimeout):  # persistant : leve (fetch_with_retry decide ensuite)
        tmf.fetch_tmf()


def test_tmf_failed_detail_is_logged_not_silent(monkeypatch, caplog):
    TmfSite(monkeypatch, {"intern": _tmf_list([(3, "Tax Intern"), (4, "Legal Intern")])},
            {"3": _tmf_detail("Luxembourg"), "4": requests.ReadTimeout("lent")})
    with caplog.at_level(logging.WARNING, logger=tmf.log.name):
        got = tmf.fetch_tmf()
    assert [o["id"] for o in got] == ["3"]
    assert any("fiche" in r.getMessage() and "/4" in r.getMessage() for r in caplog.records)


# ---------------------------------------------------------------- UBS

def _ubs_job(rid, title="Summer Intern", loc="Luxembourg"):
    return {"Questions": [{"QuestionName": "reqid", "Value": rid}, {"QuestionName": "jobtitle", "Value": title},
                          {"QuestionName": "formtext23", "Value": loc}]}


def _ubs_page(jobs, total):
    return {"JobsCount": total, "Jobs": {"Job": jobs}}


class UbsSite:
    """Session simulee : landing avec jeton CSRF, puis les reponses JSON de pages dans l'ordre des POST."""

    def __init__(self, monkeypatch, pages):
        self.pages, self.posts = list(pages), []
        monkeypatch.setattr(ubs, "check_robots", lambda: None)
        monkeypatch.setattr(ubs.time, "sleep", lambda s: None)
        monkeypatch.setattr(ubs, "PAGE_SIZE", 2)
        site = self

        class Session:
            headers = {}

            def get(self, url, **kw):
                return Resp('<input name="__RequestVerificationToken" type="hidden" value="tok123">')

            def post(self, url, data=None, headers=None, timeout=None):
                site.posts.append(data)
                return Resp(data=site.pages.pop(0))
        monkeypatch.setattr(ubs.requests, "Session", Session)


def test_ubs_keeps_lu_intern_only(monkeypatch):
    UbsSite(monkeypatch, [_ubs_page([_ubs_job("1"), _ubs_job("2", "Senior Banker"), ], 3),
                          _ubs_page([_ubs_job("3", "Intern Zurich", "Zurich")], 3)])
    assert ubs.fetch_ubs() == [{"id": "1", "title": "Summer Intern", "location": "Luxembourg",
                                "url": ubs.JOB_URL.format(id="1")}]


def test_ubs_broken_structure_raises(monkeypatch):
    UbsSite(monkeypatch, [{"autre": 1}])
    with pytest.raises(RuntimeError, match="JobsCount absent"):
        ubs.fetch_ubs()
    UbsSite(monkeypatch, [_ubs_page([], 5)])
    with pytest.raises(RuntimeError, match="page 1 vide"):
        ubs.fetch_ubs()


def test_ubs_shifted_pagination_is_completed_by_second_pass(monkeypatch):
    """Logs : « 86 offres lues, 87 annoncees » x25. Tri LastUpdated : l'offre C est mise a jour entre les POST,
    passe en tete ; page 2 repete B (doublon) et C n'est jamais vue. La 2e passe recupere C."""
    site = UbsSite(monkeypatch, [
        _ubs_page([_ubs_job("A"), _ubs_job("B")], 4), _ubs_page([_ubs_job("B"), _ubs_job("D")], 4),
        _ubs_page([], 4),  # fin de la passe 1 : 3 uniques sur 4, C manquante
        _ubs_page([_ubs_job("C"), _ubs_job("A")], 4)])  # passe 2, page 1 suffit (4 uniques)
    assert sorted(j["id"] for j in ubs.fetch_ubs()) == ["A", "B", "C", "D"]
    assert len(site.posts) == 4


def test_ubs_persistent_gap_still_raises(monkeypatch):
    drift = [_ubs_page([_ubs_job("A"), _ubs_job("B")], 5), _ubs_page([_ubs_job("B")], 5)]
    site = UbsSite(monkeypatch, drift * 3)
    with pytest.raises(RuntimeError, match="pagination tronquee"):
        ubs.fetch_ubs()


def test_caceis_verifies_tls_with_system_store(monkeypatch):
    """2026-12-07 : jobs.caceis.com n'envoie pas son intermediaire ; la verification reste active mais via le magasin systeme."""
    from sources import caceis
    seen = {}
    monkeypatch.setattr(caceis, "_robots_allows", lambda session, url: seen.setdefault("adapter", session.get_adapter("https://x")) and False)
    with pytest.raises(PermissionError):
        caceis.fetch_caceis()
    assert isinstance(seen["adapter"], caceis._SystemCAAdapter)
