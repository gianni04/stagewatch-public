"""Scan par numéro (Schroders + Edmond de Rothschild) : stages tous pays, CDI rejeté, pas de double alerte,
reprise des ids en erreur, plage / tranches respectées, initialisation silencieuse. Aucun accès réseau."""
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import notify_telegram as nt  # noqa: E402
import banks_scanner as bs  # noqa: E402
import oracle_probe as op  # noqa: E402
import schroders_internships_scanner as ss  # noqa: E402

BANK = "Edmond de Rothschild"


def job(title, country="CH", loc="Zurich", typ="Internship", posted="2026-11-01"):
    return {"Title": title, "PrimaryLocation": loc, "PrimaryLocationCountry": country,
            "RequisitionType": typ, "ExternalPostedStartDate": posted}


class Resp:
    def __init__(self, code, items=None):
        self.status_code, self._items = code, items or []

    def json(self):
        return {"items": self._items}


class FakeSession:
    """Annuaire {id: offre} ; `errors` = ids en HTTP 500 ; `blocked` = ids en HTTP 429 ; garde les ids demandés."""
    def __init__(self, jobs, errors=(), blocked=()):
        self.jobs, self.errors, self.blocked, self.asked = jobs, set(errors), set(blocked), []

    def get(self, url, timeout=None):
        jid = int(re.search(r"Id=%22(\d+)%22", url).group(1))
        self.asked.append(jid)
        if jid in self.blocked:
            return Resp(429)
        if jid in self.errors:
            return Resp(500)
        return Resp(200, [dict(self.jobs[jid])] if jid in self.jobs else [])


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    for name, fname in (("CONFIG_PATH", "absent.json"), ("HEALTH_FILE", "source_health.json"),
                        ("DETAIL_CACHE_FILE", "detail_cache.json"), ("DISABLED_FILE", "sources_disabled.json")):
        monkeypatch.setattr(nt, name, str(tmp_path / fname))
    monkeypatch.setattr(bs, "KNOWN_FILE", str(tmp_path / "banks_known.json"))
    monkeypatch.setattr(ss, "KNOWN_FILE", str(tmp_path / "schroders_known.json"))
    monkeypatch.setattr(ss, "SCAN_STATE_FILE", str(tmp_path / "schroders_state.json"))
    monkeypatch.setattr(op, "STATE_FILE", str(tmp_path / "oracle_probe_state.json"))
    monkeypatch.setattr(ss.time, "sleep", lambda s: None)
    monkeypatch.setattr(ss, "BOUND_ALERT_RATIO", 10)  # plages de test minuscules : pas d'alerte « borne haute » ici


@pytest.fixture
def sent(monkeypatch):
    msgs = []

    def fake(msg, *a, **k):
        msgs.append(msg)
        return True
    monkeypatch.setattr(ss, "send_telegram_message", fake)
    monkeypatch.setattr(op, "send_telegram_message", fake)
    return msgs


@pytest.fixture
def edr(tmp_path):
    """Cible EdR de test : plage 100-109, tranches de 5, mêmes réglages que la vraie sinon."""
    return ss.Target(BANK, "EDMOND DE ROTHSCHILD", "evht.fa.ocs.oraclecloud.eu", "CX_7001", 100, 109,
                     known_file=str(tmp_path / "edr_known.json"), state_file=str(tmp_path / "edr_state.json"),
                     detail_site="CX_7001", workers=2, min_gap=0.55, slice_size=5, stop_on_block=True, banks_key=BANK)


def serve(monkeypatch, jobs, **kw):
    sess = FakeSession(jobs, **kw)
    monkeypatch.setattr(ss, "_session", lambda workers: sess)
    return sess


def write_banks(tmp_path, ids):
    (tmp_path / "banks_known.json").write_text(json.dumps({BANK: ids}), encoding="utf-8")


def init_edr(edr, monkeypatch, sent, jobs):
    """Initialise l'état EdR (toute la plage, silencieux) puis vide `sent`."""
    serve(monkeypatch, jobs)
    ss.main(edr)
    ss.main(edr)
    assert ss.load_known(edr) is not None and not ss.full_scan_due(t=edr)
    assert sent == []


# --- 1. filtre : stage hors Luxembourg retenu, CDI rejeté ---

@pytest.mark.parametrize("target_name", ["edr", "schroders"])
def test_foreign_internship_kept_and_cdi_rejected(monkeypatch, edr, target_name):
    t = edr if target_name == "edr" else ss.SCHRODERS
    sess = FakeSession({1: job("Internship Finance", "CH"), 2: job("Stagiaire RH", "FR", "Paris"),
                        3: job("Graduate Trainee CDI", "LU", "Luxembourg", "Permanent"),
                        4: job("Senior Analyst", "GB", "London", "Full time"), 5: job("Summer Analyst", "US", "New York")})
    got = [ss.fetch_single_id(sess, i, t) for i in range(1, 6)]
    assert [g[0]["Id"] if g[0] else None for g in got] == ["1", "2", None, None, "5"]
    assert not any(err for _, err in got)
    assert ss.fetch_single_id(sess, 99, t) == (None, False)  # id inexistant : pas une erreur


def test_cdi_with_internship_word_in_contract_rejected():
    sess = FakeSession({1: job("Intern CDI", "LU")})
    assert ss.fetch_single_id(sess, 1) == (None, False)


def test_foreign_internship_alerted_by_main(monkeypatch, sent, edr):
    init_edr(edr, monkeypatch, sent, {})
    serve(monkeypatch, {105: job("Stage Gestion", "CH", "Genève")})
    ss.main(edr)  # la plage est déjà balayée aujourd'hui : rien
    assert sent == []
    st = json.load(open(edr.state_file))
    st["last_full_scan"] = "2000-01-01"
    json.dump(st, open(edr.state_file, "w"))
    ss.main(edr)
    ss.main(edr)
    assert len(sent) == 1 and "EDMOND DE ROTHSCHILD" in sent[0] and "Genève" in sent[0]
    assert "sites/CX_7001/job/105" in sent[0] and "Pas encore publiée" not in sent[0]
    assert ss.load_known(edr) == {"105"}


def test_schroders_foreign_internship_alerted_and_lu_still_alerted(monkeypatch, sent, tmp_path):
    ss.save_known(["1"])
    ss.mark_full_scan(True)  # périmètre à jour : plus de migration
    monkeypatch.setattr(ss, "fetch_public_list", lambda: ([{"Id": 7, "Title": "Internship Sales", "PrimaryLocationCountry": "SG",
                                                           "PrimaryLocation": "Singapore"},
                                                          {"Id": 8, "Title": "Engineer", "PrimaryLocationCountry": "SG"}], 2))
    ss.main()
    assert len(sent) == 1 and "SCHRODERS" in sent[0] and "Singapore" in sent[0]
    assert ss.load_known() == {"1", "7"}


# --- 2. pas de double alerte avec la liste publique ---

def test_offer_known_from_list_not_realerted(monkeypatch, sent, tmp_path, edr):
    init_edr(edr, monkeypatch, sent, {})
    write_banks(tmp_path, ["101"])  # déjà alertée par la liste publique
    serve(monkeypatch, {101: job("Stagiaire A", "LU", "Luxembourg"), 102: job("Stagiaire B", "LU", "Luxembourg")})
    st = json.load(open(edr.state_file))
    st["last_full_scan"] = "2000-01-01"
    json.dump(st, open(edr.state_file, "w"))
    ss.main(edr)
    ss.main(edr)
    assert len(sent) == 1 and "#102" in sent[0]
    assert ss.load_known(edr) == {"101", "102"}
    # l'offre alertée par le numéro est inscrite dans banks_known : la liste ne la ré-alertera pas
    assert set(json.load(open(bs.KNOWN_FILE))[BANK]) == {"101", "102"}


def test_probe_alert_marks_edr_scan_known(monkeypatch, sent, tmp_path):
    monkeypatch.setattr(ss, "EDR", ss.Target(BANK, "E", "evht.fa.ocs.oraclecloud.eu", "CX_7001", 0, 1,
                                              known_file=str(tmp_path / "edr_known.json")))
    monkeypatch.setattr(op, "public_max", lambda s, h, si: 100)
    monkeypatch.setattr(op, "detail", lambda s, h, si, jid: job("Finance Intern", "LU", "Luxembourg") if jid == 101 else None)
    op.probe_host(None, {}, {}, BANK, "evht.fa.ocs.oraclecloud.eu", "CX_7001")
    assert len(sent) == 1 and ss.load_known(ss.EDR) == {"101"}


# --- 3. un id en erreur est repris au passage suivant ---

def test_error_id_retried_next_pass(monkeypatch, sent, edr):
    init_edr(edr, monkeypatch, sent, {})
    st = json.load(open(edr.state_file))
    st["last_full_scan"] = "2000-01-01"
    json.dump(st, open(edr.state_file, "w"))
    serve(monkeypatch, {103: job("Internship Risk", "CH")}, errors={103})
    ss.main(edr)  # tranche 100-104 : 103 en erreur (1/5 = 20 %, toléré)
    assert sent == [] and ss.load_retry_ids(edr) == [103]
    sess = serve(monkeypatch, {103: job("Internship Risk", "CH")})  # l'hôte répond de nouveau
    ss.main(edr)  # tranche 105-109 + reprise de 103
    assert 103 in sess.asked and len(sent) == 1 and "#103" in sent[0]
    assert ss.load_retry_ids(edr) == []


def test_too_many_errors_marks_failure_and_raises(monkeypatch, sent, edr):
    init_edr(edr, monkeypatch, sent, {})
    st = json.load(open(edr.state_file))
    st["last_full_scan"] = "2000-01-01"
    json.dump(st, open(edr.state_file, "w"))
    serve(monkeypatch, {}, errors=set(range(100, 110)))
    with pytest.raises(RuntimeError, match="scan par numéro en échec"):  # signalé à record_health par check_all_offers
        ss.main(edr)
    assert not ss.full_scan_due(t=edr)  # pas de nouvel essai avant le délai


def test_block_429_stops_scan(monkeypatch, sent, edr):
    serve(monkeypatch, {}, blocked={102})
    with pytest.raises(RuntimeError, match="403/429"):
        ss.scan_range(100, 109, max_workers=1, t=edr)


# --- 4. la plage configurée est respectée ---

def test_range_and_slices_respected(monkeypatch, sent, edr):
    sess = serve(monkeypatch, {150: job("Internship hors plage", "CH"), 109: job("Stage dernier id", "CH")})
    ss.main(edr)  # tranche 1
    assert sorted(sess.asked) == [100, 101, 102, 103, 104] and ss.full_scan_due(t=edr)
    assert json.load(open(edr.state_file))["cursor"] == 105
    ss.main(edr)  # tranche 2 : fin de plage
    assert sorted(sess.asked) == list(range(100, 110)) and not ss.full_scan_due(t=edr)
    assert 150 not in sess.asked and 99 not in sess.asked
    assert ss.load_known(edr) == {"109"} and sent == []  # init : stock mémorisé sans alerte


def test_real_targets_ranges():
    assert (ss.SCHRODERS.scan_min, ss.SCHRODERS.scan_max) == (ss.SCAN_MIN, ss.SCAN_MAX)
    assert ss.EDR.scan_min < ss.EDR.scan_max <= 10000
    assert ss.EDR.known_file.endswith("edr_known_internships.json") and ss.EDR.state_file.endswith("edr_scan_state.json")


# --- 5. initialisation sans rafale ---

def test_first_pass_silent_then_new_offer_alerted(monkeypatch, sent, edr):
    jobs = {101: job("Stagiaire Ancien", "LU", "Luxembourg"), 107: job("Internship Ancien", "GB", "London")}
    init_edr(edr, monkeypatch, sent, jobs)
    assert ss.load_known(edr) == {"101", "107"}
    st = json.load(open(edr.state_file))
    assert "init" not in st and "cursor" not in st and st["scope"] == edr.scope
    # lendemain : une nouvelle offre apparaît (sans date de publication : trouvée par numéro uniquement)
    jobs[104] = job("Stage Nouveau", "LU", "Luxembourg", posted=None)
    serve(monkeypatch, jobs)
    st["last_full_scan"] = "2000-01-01"
    json.dump(st, open(edr.state_file, "w"))
    ss.main(edr)
    ss.main(edr)
    assert len(sent) == 1 and "#104" in sent[0] and "Pas encore publiée" in sent[0]


def test_schroders_scope_widening_silences_only_foreign_stock(monkeypatch, sent):
    ss.save_known(["1", "2"])  # base existante (Luxembourg seulement)
    json.dump({"last_full_scan": "2000-01-01"}, open(ss.SCAN_STATE_FILE, "w"))  # état d'avant : sans « scope »
    monkeypatch.setattr(ss, "fetch_public_list", lambda: ([], 0))
    jobs = {10: job("Internship Tokyo", "JP", "Tokyo"), 11: job("Internship Lux Nouveau", "LU", "Luxembourg"),
            12: job("Internship Zurich", "CH", "Zurich")}
    monkeypatch.setattr(ss, "scan_range", lambda lo, hi, max_workers=10, budget=0, error_ids=None, t=None:
                        [dict(j, Id=str(i)) for i, j in jobs.items()])
    ss.main()
    assert len(sent) == 1 and "Lux Nouveau" in sent[0]  # hors Luxembourg : mémorisé sans alerte
    assert ss.load_known() == {"1", "2", "10", "11", "12"}
    assert json.load(open(ss.SCAN_STATE_FILE))["scope"] == ss.SCOPE and not ss.full_scan_due()


# --- 6. charge ---

def test_edr_slice_fits_pass_budget():
    t = ss.EDR
    assert 1 / t.min_gap <= 2  # au plus 2 requêtes par seconde, quel que soit le nombre de fils
    assert t.slice_size * t.min_gap <= ss.SCAN_BUDGET  # une tranche tient dans le plafond du scan


def test_min_gap_spaces_requests(monkeypatch, edr):
    clock, naps = [0.0], []
    monkeypatch.setattr(ss.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(ss.time, "sleep", lambda s: (naps.append(s), clock.__setitem__(0, clock[0] + s)))
    serve(monkeypatch, {})
    ss.scan_range(100, 104, max_workers=1, budget=1e9, t=edr)
    assert len(naps) == 4 and all(abs(n - 0.55) < 1e-9 for n in naps)  # 5 requêtes : 4 attentes de 0,55 s


def test_main_skipped_when_global_budget_nearly_over(monkeypatch, sent, edr):
    sess = serve(monkeypatch, {})
    ss.main(edr, deadline=ss.time.monotonic() + 5)
    assert sess.asked == []
