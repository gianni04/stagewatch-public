"""Lot A « ne jamais perdre une offre sans alerte » : tests hors réseau."""
import json
import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import notify_telegram as nt  # noqa: E402
import banks_scanner as bs  # noqa: E402


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(nt, "CONFIG_PATH", str(tmp_path / "absent.json"))
    monkeypatch.setattr(nt, "HEALTH_FILE", str(tmp_path / "source_health.json"))
    monkeypatch.setattr(nt, "DETAIL_CACHE_FILE", str(tmp_path / "detail_cache.json"))
    monkeypatch.setattr(nt, "DISABLED_FILE", str(tmp_path / "sources_disabled.json"))
    monkeypatch.setattr(bs, "KNOWN_FILE", str(tmp_path / "banks_known.json"))
    monkeypatch.setattr(bs.time, "sleep", lambda s: None)


@pytest.fixture
def sent(monkeypatch):
    msgs = []

    def fake(msg, *a, **k):
        msgs.append(msg)
        return True
    monkeypatch.setattr(bs, "send_telegram_message", fake)
    return msgs


# --- 1. récap tronqué ---

def _burst(n):
    return [{"id": f"id{i}", "title": f"Internship number {i} " + "x" * 80, "url": f"https://example.lu/jobs/{i}"}
            for i in range(n)]


def test_recap_split_and_marks_only_shown(sent, monkeypatch):
    jobs = _burst(150)
    monkeypatch.setattr(bs, "_watch", lambda *a, **k: "recap")
    known = {"B": ["old"]}
    n = bs.process_bank(known, "B", lambda: jobs)
    assert n == len(sent) and n >= 3
    assert all(len(m) <= 3800 for m in sent)
    shown = {j["id"] for j in jobs if f"/jobs/{j['id'][2:]}\"" in "".join(sent)}
    assert shown == {j["id"] for j in jobs} and set(known["B"]) == shown | {"old"}


def test_recap_send_failure_keeps_unshown_unseen(monkeypatch):
    calls = []

    def flaky(msg, *a, **k):
        calls.append(msg)
        return len(calls) == 1  # 1er message part, le 2e échoue
    monkeypatch.setattr(bs, "send_telegram_message", flaky)
    monkeypatch.setattr(bs, "_watch", lambda *a, **k: "recap")
    jobs = _burst(150)
    known = {"B": []}
    assert bs.process_bank(known, "B", lambda: jobs) == 1
    first = [j["id"] for j in jobs if f"/jobs/{j['id'][2:]}\"" in calls[0]]
    assert 0 < len(first) < 150 and sorted(known["B"]) == sorted(first)


# --- 2. base supprimée / vide ---

def test_known_missing_restored_from_bak(sent):
    bs.save_known({"A": ["2", "1"]})
    os.remove(bs.KNOWN_FILE)
    assert bs.load_known() == {"A": ["1", "2"]}
    assert json.load(open(bs.KNOWN_FILE, encoding="utf-8")) == {"A": ["1", "2"]}
    assert len(sent) == 1 and "restauré" in sent[0]


def test_known_empty_dict_restored_from_bak(sent):
    bs.save_known({"A": ["1"]})
    open(bs.KNOWN_FILE, "w").write("{}")
    assert bs.load_known() == {"A": ["1"]} and len(sent) == 1


def test_known_missing_without_bak_or_empty_bak_starts_empty(sent):
    assert bs.load_known() == {} and sent == []
    open(bs.KNOWN_FILE + ".bak", "w").write("{}")
    assert bs.load_known() == {} and sent == []


# --- 3. « Stagiaire/Alternant » ---

TITLE_CA = "Stagiaire/Alternant Service Marketing & Produits parlant portugais et/ou néerlandais"


@pytest.mark.parametrize("title,rejected", [
    (TITLE_CA, False), ("Internship / Alternant Risk", False), ("Alternance Marketing", True),
    ("Alternant Finance", True), ("Stage CDI Finance", True), ("Alternance CDI stagiaire", True),
    ("Apprenti Stagiaire", True), ("Stage Risk", False),
])
def test_alternant_with_explicit_stage(title, rejected):
    assert bs.not_internship(title) is rejected


def test_creditagricole_stagiaire_alternant_kept():
    from sources import creditagricole as ca
    offer = {"title": TITLE_CA, "contract": "Stage", "location": "Luxembourg", "country": "Luxembourg", "entity": "Amundi"}
    assert ca._is_scope_stage(offer)
    assert not ca._is_scope_stage({**offer, "title": "Alternance Marketing"})
    assert not ca._is_scope_stage({**offer, "title": "Stage CDI"})
    assert bs.is_internship(TITLE_CA) and not bs.not_internship(TITLE_CA)


# --- 4. lieux non reconnus ---

import scope  # noqa: E402


@pytest.mark.parametrize("loc", [
    "LU", "lu", "Esch/Alzette", "Esch-Alzette", "Esch", "Grand Duchy of Luxembourg", "Grand Duchy", "Grand-Duché",
    "Schuttrange", "Bissen", "Roost", "Heisdorf", "Kockelscheuer", "Olm", "Berchem", "Bridel", "Syren", "Niederkorn",
    "Cents", "Weimershof", "Belair", "Eich", "Vianden", "Clervaux", "Larochette", "Troisvierges", "Hesperange",
    "Dudelange", "Differdange", "Betzdorf", "Walferdange", "Steinsel", "Paris, LU",
])
def test_scope_lu_places(loc):
    assert scope.is_luxembourg(loc) and scope.in_scope(loc, "Stage RH")


@pytest.mark.parametrize("loc", ["Lugano", "Lucerne", "Lublin", "Lund", "Luton", "Berchem, Belgium", "Eich, Germany",
                                 "2 Locations", "Multiple locations", "Paris"])
def test_scope_not_lu(loc):
    assert not scope.is_luxembourg(loc)


def test_northerntrust_multi_locations_normalized_and_in_scope():
    from sources import northerntrust as nt_src
    for raw in ("2 Locations", "5 locations", "Multiple Locations"):
        job = nt_src._normalize({"title": "Intern", "externalPath": "/job/x/Intern_R12345", "locationsText": raw})
        assert job["location"] == "Luxembourg (+ autres sites)" and bs.job_in_scope(job)
    # pas de passe-droit generique : « N Locations » brut reste hors perimetre
    assert not bs.job_in_scope({"title": "Intern", "location": "2 Locations", "url": "u", "id": "1"})


# --- 5. trace des offres écartées ---

def test_dropped_unknown_location_warned_once_per_day(caplog, monkeypatch, tmp_path):
    caplog.set_level(logging.WARNING, logger="banks_scanner")
    jobs = [{"id": "1", "title": "Intern Risk", "location": "Hosingen-Nowhere", "url": "u"},
            {"id": "2", "title": "Intern Risk", "location": "Frankfurt, Germany", "url": "u"},   # étranger connu : pas de warning
            {"id": "3", "title": "Intern Poet", "location": "Paris", "url": "u"},                 # FR non finance : pas de warning
            {"id": "4", "title": "Intern", "location": "Luxembourg", "url": "u"}]
    assert [j["id"] for j in bs.scoped(jobs, "Bank X")] == ["4"]
    msgs = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(msgs) == 1 and "Bank X" in msgs[0] and "Intern Risk" in msgs[0] and "Hosingen-Nowhere" in msgs[0]
    bs.scoped(jobs, "Bank X")  # repassage le même jour (autre processus : l'état est sur disque)
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1
    monkeypatch.setattr(bs.time, "strftime", lambda f: "2099-01-01")  # lendemain : re-signalée
    bs.scoped(jobs, "Bank X")
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 2


# --- 6. pagination coupée / plafond / zéro brut ---

import requests  # noqa: E402


class _R:
    def __init__(self, text="", data=None):
        self.text, self._data, self.status_code, self.encoding = text, data, 200, "utf-8"

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def _page_no(url):
    import re as _re
    m = _re.search(r"(?:numpage|page)=(\d+)", url)
    return int(m.group(1)) if m else 1


def test_lih_max_pages_with_next_link_raises(monkeypatch):
    from sources import lih
    monkeypatch.setattr(lih.time, "sleep", lambda s: None)

    def get(url, **k):
        n = _page_no(url)
        nxt = f'<a class="page-numbers" href="/en/jobs?numpage={n + 1}">next</a>' if n < 8 else ""
        return _R(f'<ul><li class="ia-block-jobs__list-item"><a class="ia-block-jobs__title" '
                  f'href="https://lih.lu/en/job/?value=R{n}">Intern {n}</a></li></ul>{nxt}')
    monkeypatch.setattr(lih.requests, "get", get)
    with pytest.raises(RuntimeError, match="MAX_PAGES"):
        lih.fetch_lih()
    monkeypatch.setattr(lih, "MAX_PAGES", 20)  # liste entière lue : pas d'erreur
    assert len(lih.fetch_lih()) == 8


def test_ocorian_and_sia_max_pages_with_next_link_raise(monkeypatch):
    from sources import ocorian, siapartners
    monkeypatch.setattr(ocorian.time, "sleep", lambda s: None)

    def oc_get(self, url, **k):
        n = _page_no(url)
        return _R('<article class="c-job-card"><a href="/job/intern-%d">Intern %d</a><span class="u-chip">Luxembourg</span>'
                  '</article><a rel="next" href="/careers/search?page=%d">n</a>' % (n, n, n + 1))
    monkeypatch.setattr(requests.Session, "get", oc_get)
    with pytest.raises(RuntimeError, match="MAX_PAGES"):
        ocorian.fetch_ocorian()

    def sia_get(self, url, **k):
        n = _page_no(url)
        return _R('<ul><li class="item_result"><a href="/en/career/intern-%d">x</a><p class="title_result">Intern %d</p>'
                  '<p class="adress">Luxembourg</p></li></ul><a href="/en/opportunities?page=%d">Next page</a>' % (n, n, n + 1))
    monkeypatch.setattr(requests.Session, "get", sia_get)
    with pytest.raises(RuntimeError, match="MAX_PAGES"):
        siapartners.fetch_siapartners()


def test_sg_cap_reached_raises(monkeypatch):
    from sources import sg
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **k: _R('"csrfToken":"abc"', {"token": "t"}))
    docs = [{"sourcestr4": f"J{i}", "title": "Stage Risk", "geo": "", "url1": "u"} for i in range(100)]
    monkeypatch.setattr(requests, "post", lambda *a, **k: _R(data={"Result": {"Docs": docs}, "TotalCount": 900}))
    with pytest.raises(RuntimeError, match="SG_MAX_OFFERS"):
        sg.fetch_sg()


def test_oracle_zero_raw_raises_except_cargolux(monkeypatch):
    from sources import oracle_ce
    monkeypatch.setattr(requests, "get",
                        lambda *a, **k: _R(data={"items": [{"TotalJobsCount": 0, "requisitionList": []}]}))
    with pytest.raises(RuntimeError, match="0 offre"):
        oracle_ce.fetch_oracle_ce("evht.fa.ocs.oraclecloud.eu", "CX_7001", "1")
    assert oracle_ce.fetch_oracle_ce("cargolux-iajigs.fa.ocs.oraclecloud.com", "CargoluxGroundStaff", "1") == []


# --- 7. identifiants réutilisés (LIH) ---

def test_lih_id_includes_title_and_migrates_silently(sent, monkeypatch):
    from sources import lih
    monkeypatch.setattr(lih.time, "sleep", lambda s: None)
    titles = {"t": "Research Internship in Immuno-Oncology (CT)"}

    def get(url, **k):
        return _R('<ul><li class="ia-block-jobs__list-item"><a class="ia-block-jobs__title" '
                  f'href="https://lih.lu/en/job/?value=CT">{titles["t"]}</a></li></ul>')
    monkeypatch.setattr(lih.requests, "get", get)
    job = lih.fetch_lih()[0]
    assert job["id"] == "CT|research internship in immuno-oncology (ct)" and job["legacy_ids"] == ["CT"]
    known = {"LIH": ["CT", "other"]}  # ancien format en base
    assert bs.process_bank(known, "LIH", lih.fetch_lih) == 0 and sent == []  # migration silencieuse
    assert job["id"] in known["LIH"] and "CT" not in known["LIH"]
    # le code CT est reutilise plus tard par une AUTRE offre : alerte
    titles["t"] = "Summer Internship Biostatistics (CT)"
    assert bs.process_bank(known, "LIH", lih.fetch_lih) == 1 and len(sent) == 1


# --- 7b. identifiants réutilisés : CSSF (reference|slug), Raiffeisen (id de noeud Drupal) ---

def _cssf_patch(monkeypatch, refs, tmp_path):
    from sources import cssf
    monkeypatch.setattr(nt, "DETAIL_CACHE_FILE", str(tmp_path / "detail_cache.json"))
    monkeypatch.setattr(cssf, "_robots_rules", lambda: [])
    monkeypatch.setattr(cssf.time, "sleep", lambda s: None)
    calls = []

    def fake_get(session, url):
        calls.append(url)
        if url == cssf.LIST_URL:
            cards = "".join(f'<a class="job-offer" href="/en/Offer/{slug}/"><div class="job-offer__title"><h3>Intern {slug}</h3></div>'
                            f'<div class="job-offer__contract-type">Internship</div></a>' for slug in refs)
            return f'<div class="results-count">{len(refs)} jobs</div><div class="job-offers-list">{cards}</div>'
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        return f'<ul><li><span class="label">Reference:</span> {refs[slug]}      </li></ul>'
    monkeypatch.setattr(cssf, "_get", fake_get)
    return cssf, calls


def test_cssf_id_is_reference_and_slug_with_legacy(monkeypatch, tmp_path):
    cssf, calls = _cssf_patch(monkeypatch, {"intern-m-f-in-lean-management": "LM-STAGE-07"}, tmp_path)
    out = cssf.fetch_cssf()
    assert out[0]["id"] == "LM-STAGE-07|intern-m-f-in-lean-management"
    assert out[0]["legacy_ids"] == ["intern-m-f-in-lean-management"]
    n = len(calls)
    cssf.fetch_cssf()  # 2e passage : fiche en cache (sauf l'entree tiree au hasard pour re-verification)
    assert len(calls) - n <= 2


def test_cssf_missing_reference_raises(monkeypatch, tmp_path):
    cssf, _ = _cssf_patch(monkeypatch, {"intern-x": "R1"}, tmp_path)
    orig = cssf._get
    monkeypatch.setattr(cssf, "_get", lambda s, u: orig(s, u) if u == cssf.LIST_URL else "<html>sans ref</html>")
    with pytest.raises(cssf.CssfError, match="reference introuvable"):
        cssf.fetch_cssf()


# --- 7c. legacy_ids : migration une seule fois par source (un ancien id périmé ne doit pas avaler une offre réutilisée) ---

def test_legacy_ids_honored_once_stale_old_id_does_not_swallow_reused_slug(sent):
    def job(i, legacy):
        return {"id": i, "title": "Stage IT", "location": "Luxembourg", "url": f"https://x.lu/{i}", "legacy_ids": legacy}
    # base ancien format : un slug vivant (stage-it) et un slug périmé (stage-risk, offre disparue depuis)
    known = {"R": ["stage-it", "stage-risk"]}
    assert bs.process_bank(known, "R", lambda: [job("101", ["stage-it"])]) == 0 and sent == []  # migration silencieuse
    assert "101" in known["R"] and "stage-it" not in known["R"]
    # plus tard, le slug générique périmé est réutilisé par une NOUVELLE offre (nouvel id) : doit alerter
    assert bs.process_bank(known, "R", lambda: [job("101", ["stage-it"]), job("202", ["stage-risk"])]) == 1
    assert len(sent) == 1 and "202" in known["R"]
