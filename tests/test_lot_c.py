"""Lot C : alertes exactes (bouton Postuler, publiée, doublons, rafale, nom d'entreprise, domaine). Hors réseau."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import notify_telegram as nt  # noqa: E402
import banks_scanner as bs  # noqa: E402
import schroders_internships_scanner as ss  # noqa: E402


def test_unpublished_scan_alert_has_no_apply_button(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(ss, "send_telegram_message", lambda msg, **k: calls.append((msg, k)) or True)
    monkeypatch.setattr(ss.time, "sleep", lambda s: None)
    monkeypatch.setattr(ss, "KNOWN_FILE", str(tmp_path / "k.json"))
    monkeypatch.setattr(ss, "SCAN_STATE_FILE", str(tmp_path / "s.json"))
    pub = {"Id": "7", "Title": "Finance Intern", "PrimaryLocation": "Luxembourg", "PrimaryLocationCountry": "LU",
           "ExternalPostedStartDate": "2026-11-01"}
    unpub = dict(pub, Id="8", ExternalPostedStartDate=None)
    monkeypatch.setattr(ss, "load_known", lambda t=None: set())
    monkeypatch.setattr(ss, "fetch_public_list", lambda *a, **k: ([], 0))
    monkeypatch.setattr(ss, "full_scan_due", lambda *a, **k: True)
    monkeypatch.setattr(ss, "scan_range", lambda *a, **k: [pub, unpub])
    monkeypatch.setattr(ss, "mark_full_scan", lambda *a, **k: None)
    monkeypatch.setattr(ss, "scan_watch", lambda *a, **k: None)
    monkeypatch.setattr(ss, "save_known", lambda *a, **k: None)
    monkeypatch.setattr(ss, "load_state", lambda *a, **k: {"last_full_scan": "x"})
    ss.main()
    by_id = {("#7" if "#7" in m else "#8"): k for m, k in calls}
    assert by_id["#7"]["apply_url"]
    assert by_id["#8"]["apply_url"] is None


# --- 2. « maintenant publiée » -------------------------------------------------------------------------------

import json  # noqa: E402
import oracle_probe as op  # noqa: E402
import prepub  # noqa: E402
from test_id_scan import job, serve  # noqa: E402

BANK = "Edmond de Rothschild"


@pytest.fixture
def world(tmp_path, monkeypatch):
    """EdR de test + états isolés ; `sent` = [(texte, kwargs)] de tous les envois (scan, sonde, banks_scanner)."""
    sent = []

    def fake(msg, *a, **k):
        sent.append((msg, k))
        return True
    for mod in (ss, op, bs):
        monkeypatch.setattr(mod, "send_telegram_message", fake)
    for name, fname in (("HEALTH_FILE", "source_health.json"), ("DISABLED_FILE", "d.json")):
        monkeypatch.setattr(nt, name, str(tmp_path / fname))
    monkeypatch.setattr(ss, "KNOWN_FILE", str(tmp_path / "schroders_known.json"))
    monkeypatch.setattr(ss, "SCAN_STATE_FILE", str(tmp_path / "schroders_state.json"))
    monkeypatch.setattr(op, "STATE_FILE", str(tmp_path / "op.json"))
    monkeypatch.setattr(ss.time, "sleep", lambda s: None)
    monkeypatch.setattr(bs.time, "sleep", lambda s: None)
    monkeypatch.setattr(ss, "BOUND_ALERT_RATIO", 10)
    edr = ss.Target(BANK, "EDMOND DE ROTHSCHILD", "evht.fa.ocs.oraclecloud.eu", "CX_7001", 100, 109,
                    known_file=str(tmp_path / "edr_known.json"), state_file=str(tmp_path / "edr_state.json"),
                    detail_site="CX_7001", workers=2, min_gap=0.0, slice_size=10, stop_on_block=True, banks_key=BANK)
    monkeypatch.setattr(ss, "EDR", edr)
    (tmp_path / "banks_known.json").write_text(json.dumps({BANK: ["50"]}), encoding="utf-8")
    return sent, edr, tmp_path


def _scan_day(edr, monkeypatch, jobs):
    serve(monkeypatch, jobs)
    ss.main(edr)  # init silencieuse (stock vide) puis le balayage du jour
    st = json.load(open(edr.state_file))
    st["last_full_scan"] = "2000-01-01"
    json.dump(st, open(edr.state_file, "w"))
    ss.main(edr)


def _list_job(jid, title="Stage Gestion"):
    return {"id": jid, "title": title, "location": "Luxembourg", "url": f"https://evht.fa.ocs.oraclecloud.eu/hcmUI/CandidateExperience/en/sites/CX_7001/job/{jid}"}


def test_unpublished_then_published_one_new_card_then_one_published_card(monkeypatch, world):
    sent, edr, tmp_path = world
    serve(monkeypatch, {})
    ss.main(edr)
    ss.main(edr)  # init
    _scan_day(edr, monkeypatch, {104: job("Stage Nouveau", "LU", "Luxembourg", posted=None)})
    assert len(sent) == 1 and "Pas encore publiée" in sent[0][0] and sent[0][1]["apply_url"] is None
    assert "104" not in json.load(open(bs.KNOWN_FILE))[BANK]  # pas inscrite : la liste pourra le dire
    # la sonde Oracle ne re-signale pas la même offre (le scan l'a déjà fait)
    monkeypatch.setattr(op, "public_max", lambda s, h, si: 103)
    monkeypatch.setattr(op, "detail", lambda s, h, si, jid: job("Stage Nouveau", "LU", "Luxembourg", posted=None) if jid == 104 else None)
    op.probe_host(None, {}, bs.load_known(), BANK, "evht.fa.ocs.oraclecloud.eu", "CX_7001")
    assert len(sent) == 1
    # elle arrive dans la liste publique : UNE carte « maintenant publiée » avec Postuler
    known = bs.load_known()
    assert bs.process_bank(known, BANK, lambda: [_list_job("50"), _list_job("104")]) == 1
    msg, kw = sent[-1]
    assert len(sent) == 2 and "MAINTENANT PUBLIÉE" in msg and "NOUVELLE OFFRE" not in msg and kw["apply_url"]
    # et plus rien ensuite
    assert bs.process_bank(known, BANK, lambda: [_list_job("50"), _list_job("104")]) == 0
    assert not prepub.has(BANK, "104")


def test_probe_then_list_gives_published_card_and_scan_stays_quiet(monkeypatch, world):
    sent, edr, tmp_path = world
    monkeypatch.setattr(op, "public_max", lambda s, h, si: 103)
    monkeypatch.setattr(op, "detail", lambda s, h, si, jid: job("Finance Intern", "LU", "Luxembourg", posted=None) if jid == 104 else None)
    op.probe_host(None, {}, bs.load_known(), BANK, "evht.fa.ocs.oraclecloud.eu", "CX_7001")
    assert len(sent) == 1 and "REPÉRÉ AVANT LA LISTE" in sent[0][0]
    # le scan par numéro de la même offre : déjà dans edr_known (écrit par la sonde) -> silence
    serve(monkeypatch, {104: job("Finance Intern", "LU", "Luxembourg", posted=None)})
    ss.main(edr)
    assert len(sent) == 1
    assert bs.process_bank(bs.load_known(), BANK, lambda: [_list_job("50"), _list_job("104", "Finance Intern")]) == 1
    assert "MAINTENANT PUBLIÉE" in sent[-1][0] and len(sent) == 2


def test_schroders_unpublished_then_listed_says_published(monkeypatch, world):
    sent, edr, tmp_path = world
    ss.save_known(["1"])
    ss.mark_full_scan(True)
    unpub = {"Id": "9", "Title": "Internship Fund", "PrimaryLocation": "Luxembourg",
             "PrimaryLocationCountry": "LU", "ExternalPostedStartDate": None}
    monkeypatch.setattr(ss, "full_scan_due", lambda *a, **k: True)
    monkeypatch.setattr(ss, "scan_range", lambda *a, **k: [unpub])
    monkeypatch.setattr(ss, "fetch_public_list", lambda: ([], 0))
    ss.main()
    assert len(sent) == 1 and "Pas encore publiée" in sent[0][0] and sent[0][1]["apply_url"] is None
    listed = {"Id": 9, "Title": "Internship Fund", "PrimaryLocation": "Luxembourg", "PrimaryLocationCountry": "LU"}
    monkeypatch.setattr(ss, "full_scan_due", lambda *a, **k: False)
    monkeypatch.setattr(ss, "fetch_public_list", lambda: ([listed], 1))
    ss.main()
    assert len(sent) == 2 and "MAINTENANT PUBLIÉE" in sent[1][0] and sent[1][1]["apply_url"]
    ss.main()
    assert len(sent) == 2  # une seule fois


# --- 3. Crédit Agricole : l'entité Indosuez a sa propre source ----------------------------------------------

def test_creditagricole_excludes_indosuez_and_caceis_entities(monkeypatch):
    from test_sources_b import _ca, _ca_card
    ca = _ca(monkeypatch, '<div data-param-total-offers="5"></div>'
             + _ca_card("R1", "Stagiaire Risk", entity="Amundi")
             + _ca_card("R2", "Stagiaire Wealth", entity="CA Indosuez Wealth (Europe)")
             + _ca_card("R3", "Stagiaire Custody", entity="CACEIS")
             + _ca_card("R4", "Stagiaire Wealth FR", country="France", entity="Indosuez Wealth Management")
             + _ca_card("R5", "Stagiaire Markets", country="France", entity="Crédit Agricole CIB"))  # source ats_talentsoft.fetch_cacib
    assert [o["id"] for o in ca.fetch_creditagricole()] == ["R1"]


# --- 4. même id deux fois / id vide ----------------------------------------------------------------------------

@pytest.fixture
def cards(monkeypatch, tmp_path):
    sent = []
    monkeypatch.setattr(bs, "send_telegram_message", lambda msg, **k: sent.append(msg) or True)
    monkeypatch.setattr(bs.time, "sleep", lambda s: None)
    monkeypatch.setattr(nt, "HEALTH_FILE", str(tmp_path / "source_health.json"))
    return sent


def _j(jid, title="Stage Finance", loc="Luxembourg"):
    return {"id": jid, "title": title, "location": loc, "url": f"https://x/{jid}"}


def test_same_id_twice_gives_one_card(cards):
    known = {"B": ["1"]}
    assert bs.process_bank(known, "B", lambda: [_j("1"), _j("2"), _j("2", "Stage Finance bis")]) == 1
    assert len(cards) == 1 and known["B"] == ["1", "2"]


def test_empty_or_none_id_ignored(cards):
    known = {"B": ["1"]}
    assert bs.process_bank(known, "B", lambda: [_j("1"), _j(None), _j(""), _j("  ")]) == 0
    assert cards == [] and known["B"] == ["1"]
    fresh = {}
    bs.process_bank(fresh, "C", lambda: [_j("5"), _j(None)])  # 1er passage : « None » jamais mémorisé
    assert fresh["C"] == ["5"]


# --- 5. garde anti-rafale : taille du lot en ligne, pas le stock d'ids jamais vus -----------------------------

@pytest.mark.parametrize("with_hist", [True, False])
def test_burst_on_small_list_held_despite_big_stock(cards, with_hist):
    old = [str(i) for i in range(110)]  # 110 ids en base (historique long), 8 offres en ligne
    known = {"B": old}
    if with_hist:
        nt.save_health({"_rafale": {"B": {"hist": [8, 8, 9, 8, 8]}}})
    online = [_j(f"new-{i}") for i in range(7)] + [_j("3")]  # changement de format d'id : 7 « nouvelles »
    assert bs.process_bank(known, "B", lambda: online) == 0
    assert not [m for m in cards if "NOUVELLE OFFRE" in m] and known["B"] == old  # retenue : 0 carte (1 alerte admin)
    assert nt.load_health()["_rafale"]["B"]["hold"] == 1


# --- 6. nom d'entreprise réel sur la carte -------------------------------------------------------------------

@pytest.mark.parametrize("bank,job,expected", [
    ("Natixis Luxembourg (perso)", {"location": "Luxembourg"}, "Natixis Luxembourg"),
    ("Natixis Luxembourg (perso)", {"location": "Paris"}, "Natixis"),
    ("ArcelorMittal Luxembourg (finance)", {"location": "Luxembourg"}, "ArcelorMittal Luxembourg"),
    ("Société Générale Luxembourg", {"location": "Paris, France"}, "Société Générale"),
    ("Société Générale Luxembourg", {"location": "Luxembourg"}, "Société Générale Luxembourg"),
    ("Société Générale Luxembourg", {"location": ""}, "Société Générale Luxembourg"),
    ("Banque de Luxembourg", {"location": "Paris"}, "Banque de Luxembourg"),
    ("LIH (Luxembourg Institute of Health)", {"location": "Paris"}, "LIH (Luxembourg Institute of Health)"),
    ("Crédit Agricole (Amundi)", {"location": "Paris", "entity": "LCL"}, "LCL"),
    ("Crédit Agricole (Amundi)", {"location": "Luxembourg"}, "Crédit Agricole (Amundi)"),
])
def test_display_name(bank, job, expected):
    assert bs.display_name(bank, job) == expected


def test_creditagricole_exposes_entity(monkeypatch):
    from test_sources_b import _ca, _ca_card
    ca = _ca(monkeypatch, '<div data-param-total-offers="1"></div>' + _ca_card("R1", "Stagiaire Risk", entity="Amundi Asset Management"))
    assert ca.fetch_creditagricole()[0]["entity"] == "Amundi Asset Management"


def test_card_company_line_readable_by_listener():
    from telegram_listener import parse_card
    job = {"id": "1", "title": "Stage Risk", "location": "Paris", "url": "https://x/1"}
    for bank, want in (("Société Générale Luxembourg", "Société Générale"), ("Natixis Luxembourg (perso)", "Natixis")):
        text = bs.format_card(bank, job).replace("<b>", "").replace("</b>", "")
        card = parse_card(text, [{"type": "text_link", "url": "https://x/1"}])
        assert card["company"] == want and card["title"] == "Stage Risk" and card["location"] == "Paris, France"
    assert "Société Générale" in bs.format_card("Société Générale Luxembourg", job)
    assert "LUXEMBOURG" not in bs.format_card("Société Générale Luxembourg", job)


# --- 7. étiquette de domaine -----------------------------------------------------------------------------------

@pytest.mark.parametrize("title", [
    "Fund Accounting", "Audit", "Tax", "Risk", "Compliance", "Treasury", "Private Banking", "Investment",
    "Controlling", "Transfer Agency", "Stage - Fund Accounting (H/F)", "Internship Custody", "Cash Management Intern",
    "Stagiaire Fiscalité"])
def test_domain_label_finance(title):
    from scope import domain_label
    assert domain_label(title) == "finance"


@pytest.mark.parametrize("title", ["Legal", "IT", "HR", "Marketing", "Engineering", "Stage Juridique",
                                   "Internship Software Developer", "Stage IT Service Desk"])
def test_domain_label_not_finance(title):
    from scope import domain_label
    assert domain_label(title) == "hors finance probable"


@pytest.mark.parametrize("title", ["Legal & Compliance", "Financial Engineering", "IT Risk", "Stage", "Data Analyst Intern"])
def test_domain_label_ambiguous_has_no_label(title):
    from scope import domain_label
    assert domain_label(title) is None


def test_card_has_domain_line_and_stays_parsable():
    from telegram_listener import parse_card
    fin = bs.format_card("B", {"id": "1", "title": "Stage Audit", "location": "Luxembourg", "url": "https://x/1"})
    non = bs.format_card("B", {"id": "1", "title": "Stage Legal", "location": "Luxembourg", "url": "https://x/1"})
    amb = bs.format_card("B", {"id": "1", "title": "Stage Legal & Compliance", "location": "Luxembourg", "url": "https://x/1"})
    assert "Domaine :</b> finance" in fin and "Domaine :</b> hors finance probable" in non and "Domaine" not in amb
    plain = fin.replace("<b>", "").replace("</b>", "")
    card = parse_card(plain, [{"type": "text_link", "url": "https://x/1"}])
    assert card["location"] == "Luxembourg" and card["title"] == "Stage Audit"
    import scope
    assert not scope.is_finance("Stage Audit") and not scope.is_finance("Tax")  # is_finance (périmètre France) inchangée


def test_state_file_ignored_and_scripts_under_500_lines():
    """prepub_alerted.json est un état local (comme edr_known) ; aucun fichier de scripts/ ne dépasse 500 lignes."""
    import subprocess
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    r = subprocess.run(["git", "check-ignore", "config/prepub_alerted.json"], cwd=root, capture_output=True)
    assert r.returncode == 0, "config/prepub_alerted.json n'est pas dans .gitignore"
    tracked = subprocess.run(["git", "ls-files", "scripts"], cwd=root, capture_output=True, text=True, check=True).stdout
    for rel in (p for p in tracked.splitlines() if p.endswith(".py")):
        with open(os.path.join(root, rel), encoding="utf-8") as fh:
            assert sum(1 for _ in fh) <= 500, f"{os.path.basename(rel)} dépasse 500 lignes"
