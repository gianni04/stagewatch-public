"""Tests hors réseau : agrégateurs student.lu et eFinancialCareers (fixtures dans tests/fixtures), anti-doublons dedup.py."""
import os

import pytest

import banks_scanner as bs
import dedup
from sources import efinancialcareers as efc
from sources import studentlu

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def _read(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as f:
        return f.read()


class R:
    def __init__(self, text="", status=200):
        self.text, self.status_code, self.encoding = text, status, None

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


@pytest.fixture
def sleeps(monkeypatch):
    calls = []
    for mod in (studentlu, efc):
        monkeypatch.setattr(mod.time, "sleep", lambda s: calls.append(s))
    return calls


# ------------------------------------------------------------- student.lu

def test_studentlu_parse_cards():
    jobs, n, pages = studentlu.parse_page(_read("studentlu_page1.html.txt"))
    assert (n, pages) == (5, 7) and [j["id"] for j in jobs] == ["171", "497", "492", "7", "51"]
    bil = next(j for j in jobs if j["id"] == "492")
    assert bil["title"] == "Internship-Payment Investigations Officer (M/F)" and bil["entity"] == "Banque International à Luxembourg"
    assert bil["location"] == "Luxembourg" and bil["url"].startswith("https://student.lu/fr/emploi/")


def test_studentlu_drops_student_job_only():
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(_read("studentlu_page1.html.txt"), "html.parser")
    card = next(c for c in soup.select("div.layout_logo.offer") if c.select_one("[data-jobid]")["data-jobid"] == "171")
    for t in card.select(".meta .type"):  # la carte 171 devient « Job étudiant » seulement (type 11)
        t["class"] = ["type", "type-id-11"]
    jobs, n, _ = studentlu.parse_page(str(soup))
    assert n == 5 and "171" not in [j["id"] for j in jobs] and len(jobs) == 4


def test_studentlu_structure_changed_raises(monkeypatch):
    monkeypatch.setattr(studentlu.requests, "get", lambda *a, **k: R("<html><body><p>Maintenance</p></body></html>"))
    with pytest.raises(RuntimeError, match="aucune carte"):
        studentlu.fetch_studentlu()
    with pytest.raises(RuntimeError, match="data-jobid"):
        studentlu.parse_page('<div class="layout_logo offer"><div class="headline"><a href="/x">T</a></div></div>')


def test_studentlu_pages_polite_and_deduped(monkeypatch, sleeps):
    seen = []
    page = _read("studentlu_page1.html.txt").replace("Page 1 de 7", "Page 1 de 2")

    def get(url, params=None, **k):
        seen.append(params["page"])
        return R(page)
    monkeypatch.setattr(studentlu.requests, "get", get)
    jobs = studentlu.fetch_studentlu()
    assert seen == [1, 2] and sleeps == [studentlu.PAUSE] and len(jobs) == 5  # mêmes ids sur 2 pages : dédoublonnés


def test_studentlu_page_cap(monkeypatch, sleeps):
    monkeypatch.setattr(studentlu.requests, "get", lambda *a, **k: R(_read("studentlu_page1.html.txt")))  # « de 7 »
    monkeypatch.setattr(studentlu, "MAX_PAGES", 3)
    studentlu.fetch_studentlu()
    assert len(sleeps) == 2


# ------------------------------------------------------------- eFinancialCareers

def test_efc_parse_filters_and_dedups():
    raw, pages = efc.parse_page(_read("efc_page1.html.txt"))
    assert pages == 2 and len(raw) == 9
    jobs = efc.to_jobs(raw)
    ids = [j["id"] for j in jobs]
    assert "1" not in ids and "2" not in ids  # Trier (Allemagne) ; Duales Studium (pas un stage)
    assert "25057312" not in ids and "25057454" in ids  # même offre sous 2 jobId : une seule
    first = jobs[0]
    assert first["entity"] == "Accenture" and first["url"] == (
        "https://www.efinancialcareers.fr/emploi-Luxembourg-Luxembourg-Internship_-_Enterprise_Arch_-_Technology_Strategy__Transformation_Luxembourg.id25063343")
    assert "25059732" in ids  # « Praktikant » reconnu


def test_efc_structure_changed_raises(monkeypatch):
    with pytest.raises(RuntimeError, match="ng-state"):
        efc.parse_page("<html></html>")
    with pytest.raises(RuntimeError, match="recherche absente"):
        efc.parse_page('<script id="ng-state" type="application/json">{"svg-icon": []}</script>')
    with pytest.raises(RuntimeError, match="sans jobId"):
        efc.to_jobs([{"title": "Intern", "jobLocation": {"country": "Luxembourg"}}])


def test_efc_crawl_delay_between_pages(monkeypatch, sleeps):
    seen = []

    def get(url, params=None, **k):
        seen.append(params.get("page", 1))
        return R(_read("efc_page1.html.txt"))
    monkeypatch.setattr(efc.requests, "get", get)
    jobs = efc.fetch_efinancialcareers()
    assert seen == [1, 2] and sleeps == [10] and len(jobs) == 6


def test_efc_warns_when_pages_truncated(monkeypatch, sleeps, caplog):
    monkeypatch.setattr(efc.requests, "get", lambda url, params=None, **k: R(_read("efc_page1.html.txt")))
    monkeypatch.setattr(efc, "MAX_PAGES", 1)
    with caplog.at_level("WARNING", logger="efinancialcareers"):
        efc.fetch_efinancialcareers()
    assert any("seules les 1 premières" in r.message for r in caplog.records)


# ------------------------------------------------------------- dedup

@pytest.mark.parametrize("a,b", [("Banque International à Luxembourg", "BIL"), ("DZ PRIVATBANK", "DZ Privatbank Luxembourg"),
                                 ("Deutsche Börse", "Deutsche Börse / Clearstream"), ("Linklaters LLP", "Linklaters Luxembourg"),
                                 ("LALUX Assurances", "Lalux Assurances"), ("UBS", "UBS Luxembourg")])
def test_norm_company_same(a, b):
    assert dedup.norm_company(a) == dedup.norm_company(b)


def test_norm_company_different_and_titles():
    assert dedup.norm_company("Banque de Luxembourg") != dedup.norm_company("BIL")
    assert dedup.norm_title("Praktikant Onboarding/Projekte (m/w/d)") == dedup.norm_title("praktikant onboarding projekte")
    assert dedup.norm_title("Stagiaire – Risk (H/F)") == "stagiaire risk"
    assert dedup.key("UBS", "Intern Risk") != dedup.key("UBS", "Intern Risk Management")  # titre : égalité exacte


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(bs, "send_telegram_message", lambda text, **k: out.append(text) or True)
    monkeypatch.setattr(bs, "record_health", lambda *a, **k: None)
    monkeypatch.setattr(bs, "record_raw_count", lambda *a, **k: None)
    monkeypatch.setattr(bs, "_watch", lambda *a: None)
    monkeypatch.setattr(bs.time, "sleep", lambda s: None)
    return out


def _job(i, title, ent=None):
    j = {"id": i, "title": title, "location": "Luxembourg", "url": f"https://x.example/{i}"}
    return dict(j, entity=ent) if ent else j


def _run(monkeypatch, sources, known):
    monkeypatch.setattr(bs, "SOURCES", sources)
    monkeypatch.setattr(bs, "WORKERS", 1)
    monkeypatch.setattr(bs, "load_known", lambda: known)
    monkeypatch.setattr(bs, "save_known", lambda k: None)
    bs.main()


def test_main_aggregator_duplicate_memorized_without_alert(sent, monkeypatch):
    known = {"UBS Luxembourg": ["u0"], "student.lu": ["old"], "eFinancialCareers": ["old"]}
    # les agrégateurs sont déclarés AVANT la source d'entreprise : ils doivent quand même passer après
    src = {"student.lu": lambda: [_job("s1", "Intern Risk (m/f/d)", "UBS"), _job("s2", "Intern Quant", "Acme SA")],
           "eFinancialCareers": lambda: [_job("e1", "Intern Quant", "Acme"), _job("e2", "Intern Audit", "Acme")],
           "UBS Luxembourg": lambda: [_job("u0", "Intern Risk"), _job("u1", "Intern Risk")]}
    _run(monkeypatch, src, known)
    texts = " ".join(sent)
    assert "u1" in texts and "s2" in texts and "e2" in texts  # offres nouvelles alertées
    assert "/s1" not in texts and "/e1" not in texts  # s1 = doublon UBS ; e1 = doublon de student.lu (s2)
    assert "s1" in known["student.lu"] and "e1" in known["eFinancialCareers"]  # mémorisés : pas d'alerte plus tard
    assert len(sent) == 3


def test_main_aggregator_first_run_and_failed_company_source(sent, monkeypatch):
    def ko():
        raise RuntimeError("cassée")
    known = {"UBS Luxembourg": []}
    _run(monkeypatch, {"UBS Luxembourg": ko, "student.lu": lambda: [_job("s1", "Intern Risk", "UBS")]}, known)
    assert sent == [] and known["student.lu"] == ["s1"]  # 1er passage : base initialisée sans alerte
    _run(monkeypatch, {"UBS Luxembourg": ko, "student.lu": lambda: [_job("s1", "Intern Risk", "UBS"), _job("s3", "Intern Risk", "UBS")]}, known)
    assert len(sent) == 1  # limite connue : source d'entreprise en erreur -> pas de clés -> pas de suppression


def test_registry_has_aggregators_last_known_names():
    assert {"student.lu", "eFinancialCareers"} <= set(bs.SOURCES) and dedup.AGGREGATORS <= set(bs.SOURCES)


# ------------------------------------------------ anti-doublons persistant (config/alerted_keys.json)

def _alerted():
    import json
    with open(dedup.ALERTED_FILE, encoding="utf-8") as f:
        return json.load(f)


def _agg_run(monkeypatch, ubs):
    known = {"UBS Luxembourg": ["u0"], "student.lu": ["old"]}
    _run(monkeypatch, {"student.lu": lambda: [_job("s1", "Intern Risk", "UBS")], "UBS Luxembourg": ubs}, known)
    return known


def test_persist_first_run_creates_file_without_alert_change(sent, monkeypatch):
    assert not os.path.exists(dedup.ALERTED_FILE)
    known = _agg_run(monkeypatch, lambda: [_job("u0", "Intern Risk")])
    assert list(_alerted()) == ["ubs\tintern risk"] and "s1" in known["student.lu"] and sent == []


def test_persist_company_source_down_next_pass_no_realert(sent, monkeypatch):
    _agg_run(monkeypatch, lambda: [_job("u0", "Intern Risk")])  # passage 1 : cle persistee
    def ko():
        raise RuntimeError("cassee")
    known = _agg_run(monkeypatch, ko)  # passage 2 : source d'entreprise en erreur
    assert "s1" in known["student.lu"] and sent == []
    assert "ubs\tintern risk" in _alerted()  # cle conservee malgre l'erreur


def test_persist_alerted_other_day_suppresses_and_unknown_still_alerts(sent, monkeypatch):
    import json
    with open(dedup.ALERTED_FILE, "w", encoding="utf-8") as f:
        json.dump({"ubs\tintern risk": dedup.date.today().isoformat()}, f)
    src = {"student.lu": lambda: [_job("s1", "Intern Risk", "UBS"), _job("s2", "Intern Quant", "UBS")]}
    _run(monkeypatch, src, {"student.lu": ["old"]})
    texts = " ".join(sent)
    assert "s2" in texts and "/s1" not in texts


def test_persist_purge_and_bound(monkeypatch):
    import json
    from datetime import date, timedelta
    t = date(2026, 12, 9)
    old, fresh = (t - timedelta(days=121)).isoformat(), (t - timedelta(days=119)).isoformat()
    with open(dedup.ALERTED_FILE, "w", encoding="utf-8") as f:
        json.dump({"a\told": old, "b\tfresh": fresh}, f)
    assert dedup.load_alerted(t) == {"b\tfresh": fresh}
    monkeypatch.setattr(dedup, "MAX_KEYS", 2)
    s = dedup.Seen(lambda b, j: "Co", persist=True, today=t)
    s.add("UBS", [_job(i, f"Intern {i}") for i in "xyz"])
    assert s.save() and len(_alerted()) == 2 and "b\tfresh" not in _alerted()  # plus ancienne evincee


def test_persist_corrupt_restored_from_bak_and_no_bak(monkeypatch):
    s = dedup.Seen(lambda b, j: "UBS", persist=True)
    s.add("UBS", [_job(1, "Intern Risk")])
    assert s.save()
    sent = []
    monkeypatch.setattr(dedup, "send_telegram_message", lambda t, **k: sent.append(t) or True)
    with open(dedup.ALERTED_FILE, "w", encoding="utf-8") as f:
        f.write("{pas du json")
    assert "ubs\tintern risk" in dedup.load_alerted() and len(sent) == 1
    assert "ubs\tintern risk" in _alerted()  # principal reecrit
    os.remove(dedup.ALERTED_FILE + ".bak")
    with open(dedup.ALERTED_FILE, "w", encoding="utf-8") as f:
        f.write("[1]")  # JSON valide mais invalide pour nous
    assert dedup.load_alerted() == {}


def test_persist_aggregator_keys_not_persisted_and_unchanged_not_rewritten(monkeypatch):
    s = dedup.Seen(lambda b, j: "Co", persist=True)
    s.add("student.lu", [_job(1, "Intern A")])
    assert not s.save() and not os.path.exists(dedup.ALERTED_FILE)  # rien d'entreprise : pas de fichier
    s.add("UBS", [_job(2, "Intern B")])
    assert s.save()
    assert not dedup.Seen(lambda b, j: "Co", persist=True).save()  # sans nouveaute : aucune reecriture


# ------------------------------------------------------------- student.lu : jobs étudiants (type 11)

def _html_with_types(types_by_id):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(_read("studentlu_page1.html.txt"), "html.parser")
    for c in soup.select("div.layout_logo.offer"):
        jid = c.select_one("[data-jobid]")["data-jobid"]
        if jid in types_by_id:
            for t in c.select(".meta .type"):
                t["class"] = ["type", f"type-id-{types_by_id[jid]}"]
    return str(soup)


def test_studentlu_jobs_only_pure_type_11_marked():
    html = _html_with_types({"171": "11", "497": "11"})
    jobs, n, _ = studentlu.parse_page(html, student_jobs=True)
    assert n == 5 and [j["id"] for j in jobs] == ["171", "497"] and all(j["kind"] == "job_etudiant" for j in jobs)
    stages, _, _ = studentlu.parse_page(html)  # côté stages : les types 11 purs sont toujours exclus, sans marqueur
    assert "171" not in [j["id"] for j in stages] and all("kind" not in j for j in stages)
    assert studentlu.parse_page(_read("studentlu_page1.html.txt"), student_jobs=True)[0] == []  # stages seuls : aucun job étudiant


def test_student_job_passes_filter_scope_and_card():
    import banks_scanner as bs
    from internship_filter import job_excluded
    job = {"id": "9", "title": "Job étudiant - Assistant administratif (H/F)", "location": "Luxembourg", "url": "https://student.lu/x",
           "entity": "Acme", "kind": "job_etudiant"}
    assert job_excluded({**job, "kind": None}) and not job_excluded(job)  # sans marqueur : écarté comme avant
    assert bs.scoped([job], "student.lu (jobs étudiants)") == [job]
    assert job_excluded({**job, "title": "Assistant CDI Luxembourg"}) and job_excluded({**job, "title": "Alternance comptable"})
    card = bs.format_card("student.lu (jobs étudiants)", job)
    assert "NOUVEAU JOB ÉTUDIANT" in card and "NOUVELLE OFFRE DE STAGE" not in card
    assert "NOUVELLE OFFRE DE STAGE" in bs.format_card("X", {k: v for k, v in job.items() if k != "kind"} | {"title": "Stage RH"})


def test_student_jobs_first_pass_silent_then_alert(monkeypatch):
    import banks_scanner as bs
    sent = []
    monkeypatch.setattr(bs, "send_telegram_message", lambda *a, **k: sent.append(a[0]) or True)
    monkeypatch.setattr(bs, "_persist", lambda known: True)
    j = lambda i: {"id": i, "title": f"Job étudiant {i}", "location": "Luxembourg", "url": "https://student.lu/" + i,
                   "entity": "Acme", "kind": "job_etudiant"}
    known = {"student.lu": ["1"]}
    bank = "student.lu (jobs étudiants)"
    assert bs.process_bank(known, bank, lambda: [j("1"), j("2")]) == 0 and sent == [] and sorted(known[bank]) == ["1", "2"]
    assert bs.process_bank(known, bank, lambda: [j("1"), j("2"), j("3")]) == 1 and "JOB ÉTUDIANT" in sent[0]
    assert dedup_key_registered()


def dedup_key_registered():
    import dedup
    from bank_sources import SOURCES
    return "student.lu (jobs étudiants)" in dedup.AGGREGATORS and "student.lu (jobs étudiants)" in SOURCES


# ------------------------------------------------------------- ABBL (sitemap + fiches rendues serveur)

def test_abbl_parse_sitemap_recent_first():
    from sources import abbl
    urls = abbl.parse_sitemap(_read("abbl_sitemap.xml.txt"))
    assert len(urls) == 7 and urls[0][0].endswith("/job-offers/an-assistant-m-f/") and urls[0][1] > urls[-1][1]


def test_abbl_parse_offer_location_entity_and_double_escape():
    from sources import abbl
    j = abbl.parse_offer(_read("abbl_offer_location.html.txt"), "https://www.abbl.lu/job-offers/audit-manager/")
    assert j == {"id": "audit-manager", "title": "Audit Manager", "location": "Luxembourg Ville", "url": "https://www.abbl.lu/job-offers/audit-manager/",
                 "entity": "Baker Tilly Audit & Assurance s.à.r.l."}
    n = abbl.parse_offer(_read("abbl_offer_nolocation.html.txt"), "https://www.abbl.lu/job-offers/accountant/")
    assert n["location"] == "Luxembourg" and n["entity"] == "Baker Tilly Luxembourg"  # lieu absent -> Luxembourg, employeur gardé


def test_abbl_fetch_keeps_only_lu_internships(monkeypatch):
    from sources import abbl
    pages = {"https://www.abbl.lu/job-offers/accountant/": "abbl_offer_nolocation.html.txt",
             "https://www.abbl.lu/job-offers/audit-manager/": "abbl_offer_location.html.txt",
             "https://www.abbl.lu/job-offers/junior-accountant/": "abbl_offer_internship.html.txt"}
    sm = "".join(f"<url><loc>{u}</loc><lastmod>2026-12-0{i}T10:00:00+00:00</lastmod></url>" for i, u in enumerate(pages, 1))
    sm = f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{sm}</urlset>'
    got, sleeps = [], []

    def get(url, **k):
        got.append(url)
        return R(sm if url == abbl.SITEMAP else _read(pages[url]))
    monkeypatch.setattr(abbl.requests, "get", get)
    monkeypatch.setattr(abbl.time, "sleep", lambda s: sleeps.append(s))
    jobs = abbl.fetch_abbl()
    assert [j["id"] for j in jobs] == ["junior-accountant"] and jobs[0]["entity"] == "Baker Tilly Luxembourg"
    assert len(got) == 4 and sleeps == [abbl.PAUSE] * 2  # sitemap + 3 fiches, pause entre fiches seulement
    monkeypatch.setattr(abbl, "MAX_PAGES", 1)  # sitemap volumineux : seule la fiche la plus récente est lue
    n = len(got)
    assert [j["id"] for j in abbl.fetch_abbl()] == ["junior-accountant"] and len(got) == n + 2


def test_abbl_foreign_location_dropped_and_structure_change_raises():
    from sources import abbl
    assert not abbl.keep({"title": "Internship Tax", "location": "Paris"})
    assert abbl.keep({"title": "Internship Tax", "location": "Luxembourg Ville"})
    with pytest.raises(RuntimeError, match="h1"):
        abbl.parse_offer("<html><body><p>x</p></body></html>", "https://www.abbl.lu/job-offers/x/")
    with pytest.raises(RuntimeError, match="sitemap"):
        abbl.parse_sitemap("<html")


def test_abbl_registered_aggregator_first_run_silent_then_dedup(sent, monkeypatch):
    name = "ABBL (offres des banques membres)"
    assert name in bs.SOURCES and name in dedup.AGGREGATORS
    known = {}
    _run(monkeypatch, {name: lambda: [_job("a1", "Internship Tax", "Baker Tilly Luxembourg")]}, known)
    assert sent == [] and known[name] == ["a1"]  # 1re clé : base silencieuse
    known = {"Baker Tilly Luxembourg": ["b0"], name: ["a1"]}
    _run(monkeypatch, {"Baker Tilly Luxembourg": lambda: [_job("b0", "Internship Tax", "Baker Tilly Luxembourg")],
                       name: lambda: [_job("a1", "Internship Tax", "Baker Tilly Luxembourg"),
                                      _job("a2", "Internship Tax", "Baker Tilly Luxembourg")]}, known)
    assert sent == [] and "a2" in known[name]  # même (entité, titre) déjà vu sur le site de l'entreprise : mémorisé sans alerte


# ------------------------------------------------------------- LPEA (sitemap careers + fiches rendues serveur)

def test_lpea_parse_sitemap_excludes_index_and_recent_first():
    from sources import lpea
    urls = lpea.parse_sitemap(_read("lpea_sitemap.xml.txt"))
    assert len(urls) == 3 and urls[0][0].endswith("/careers/arcmont-expenses-payable-intern/") and urls[0][1] > urls[-1][1]


def test_lpea_parse_offer_entity_and_location():
    from sources import lpea
    k = lpea.parse_offer(_read("lpea_offer_kpmg.html.txt"), "https://lpea.lu/careers/senior-fund-administrator-m-f-d/")
    assert k["entity"] == "KPMG Luxembourg" and k["location"] == "Luxembourg" and k["title"] == "Senior Fund Administrator (m/f/d)"
    i = lpea.parse_offer(_read("lpea_offer_intern.html.txt"), "https://lpea.lu/careers/arcmont-expenses-payable-intern/")
    assert i["entity"] == "Spuerkeess" and i["id"] == "arcmont-expenses-payable-intern" and i["title"] == "Arcmont – Expenses Payable Intern"


def test_lpea_fetch_unions_stale_sitemap_with_listing(monkeypatch):
    from sources import lpea
    pages = {"https://lpea.lu/careers/arcmont-expenses-payable-intern/": "lpea_offer_intern.html.txt",
             "https://lpea.lu/careers/senior-fund-administrator-m-f-d/": "lpea_offer_kpmg.html.txt",
             "https://lpea.lu/careers/internship-tax-paris/": "lpea_offer_paris.html.txt",
             "https://lpea.lu/careers/new-internship-tax-lux/": "lpea_offer_newintern.html.txt"}
    got, sleeps = [], []

    def get(url, **k):
        got.append(url)
        if url == lpea.SITEMAP:
            return R(_read("lpea_sitemap.xml.txt"))
        return R(_read("lpea_listing.html.txt") if url == lpea.LISTING else _read(pages[url]))
    monkeypatch.setattr(lpea.requests, "get", get)
    monkeypatch.setattr(lpea.time, "sleep", lambda s: sleeps.append(s))
    jobs = lpea.fetch_lpea()
    # new-internship-tax-lux est absente du sitemap en cache : lue grâce à la page liste ; stage Paris et poste non-stage écartés
    assert sorted(j["id"] for j in jobs) == ["arcmont-expenses-payable-intern", "new-internship-tax-lux"]
    assert len(got) == 6 and len(sleeps) == 4  # sitemap + liste + 4 fiches, pause avant la liste et entre fiches


def test_lpea_parse_listing():
    from sources import lpea
    assert lpea.parse_listing(_read("lpea_listing.html.txt")) == ["https://lpea.lu/careers/arcmont-expenses-payable-intern/",
                                                                  "https://lpea.lu/careers/new-internship-tax-lux/"]
    with pytest.raises(RuntimeError, match="liste"):
        lpea.parse_listing("<html><body></body></html>")


def test_lpea_structure_change_raises():
    from sources import lpea
    with pytest.raises(RuntimeError, match="h1"):
        lpea.parse_offer("<html><body><p>x</p></body></html>", "https://lpea.lu/careers/x/")
    with pytest.raises(RuntimeError, match="sitemap"):
        lpea.parse_sitemap("<html")


def test_lpea_registered_aggregator():
    name = "LPEA (offres des membres)"
    assert name in bs.SOURCES and name in dedup.AGGREGATORS
