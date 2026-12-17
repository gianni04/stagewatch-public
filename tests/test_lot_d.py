"""Lot D : scan par numéro de Lazard (stages Luxembourg + France finance). Aucun accès réseau."""
import json
import os
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import banks_scanner as bs  # noqa: E402
import check_all_offers as cao  # noqa: E402
import notify_telegram as nt  # noqa: E402
import oracle_probe as op  # noqa: E402
import prepub  # noqa: E402
import schroders_internships_scanner as ss  # noqa: E402

BANK = "Lazard"
HOST = "icbpjb.fa.ocs.oraclecloud.com"


def job(title, country="FR", loc="Paris, France", typ="Internship", posted="2026-11-01"):
    return {"Title": title, "PrimaryLocation": loc, "PrimaryLocationCountry": country,
            "RequisitionType": typ, "ExternalPostedStartDate": posted}


class Resp:
    def __init__(self, code, items=None):
        self.status_code, self._items = code, items or []

    def json(self):
        return {"items": self._items}


class FakeSession:
    def __init__(self, jobs, blocked=()):
        self.jobs, self.blocked, self.asked = jobs, set(blocked), []

    def get(self, url, timeout=None):
        jid = int(re.search(r"Id=%22(\d+)%22", url).group(1))
        self.asked.append(jid)
        if jid in self.blocked:
            return Resp(429)
        return Resp(200, [dict(self.jobs[jid])] if jid in self.jobs else [])


def serve(monkeypatch, jobs, **kw):
    sess = FakeSession(jobs, **kw)
    monkeypatch.setattr(ss, "_session", lambda workers: sess)
    return sess


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Lazard de test (plage 100-109, tranches de 5, mêmes réglages que la vraie) ; sent = [(texte, kwargs)]."""
    sent = []

    def fake(msg, *a, **k):
        sent.append((msg, k))
        return True
    for mod in (ss, op, bs):
        monkeypatch.setattr(mod, "send_telegram_message", fake)
    monkeypatch.setattr(nt, "CONFIG_PATH", str(tmp_path / "absent.json"))
    monkeypatch.setattr(op, "STATE_FILE", str(tmp_path / "op.json"))
    monkeypatch.setattr(ss.time, "sleep", lambda s: None)
    monkeypatch.setattr(bs.time, "sleep", lambda s: None)
    lz = ss.Target(BANK, "LAZARD", HOST, "LazardStudentCareers", 100, 109,
                   known_file=str(tmp_path / "lz_known.json"), state_file=str(tmp_path / "lz_state.json"),
                   detail_site="LazardStudentCareers", workers=2, slice_size=5, stop_on_block=True, banks_key=BANK,
                   scope="stages-lu-fr-v1", perimeter=ss.lu_fr_perimeter, alert_above=107)
    monkeypatch.setattr(ss, "LAZARD", lz)
    (tmp_path / "banks_known.json").write_text(json.dumps({BANK: ["50"]}), encoding="utf-8")
    return sent, lz


def day(lz, monkeypatch, jobs):
    """Un balayage complet du jour (2 tranches) sur l'annuaire `jobs`."""
    serve(monkeypatch, jobs)
    st = json.load(open(lz.state_file))
    st["last_full_scan"] = "2000-01-01"
    json.dump(st, open(lz.state_file, "w"))
    ss.main(lz)
    ss.main(lz)


def init(lz, monkeypatch, jobs=None):
    serve(monkeypatch, jobs or {})
    ss.main(lz)
    ss.main(lz)
    assert ss.load_known(lz) is not None and not ss.full_scan_due(t=lz)


def list_job(jid, title="Stage M&A Paris"):
    return {"id": jid, "title": title, "location": "Paris, France", "country": "FR",
            "url": f"https://{HOST}/hcmUI/CandidateExperience/en/sites/LazardStudentCareers/job/{jid}"}


# --- filtre : périmètre Luxembourg + France finance, stages uniquement ---------------------------------------

def test_perimeter_and_internship_filter(world):
    _, lz = world
    sess = FakeSession({
        1: job("May 2027 - M&A Internship - Generalist team - Paris"),             # Paris finance : retenu
        2: job("2027 Q1 - M&A Internship - Zurich", "CH", "Zurich, Switzerland"),  # hors périmètre
        3: job("Analyst CDI", "LU", "Luxembourg", "Permanent"),                    # CDI
        4: job("Stage H/F - Marketing digital - Paris"),                           # France non finance
        5: job("Internship Compliance", "LU", "Luxembourg"),                       # Luxembourg : tout
        6: job("VP - PCA Secondaries Distribution", "GB", "London"),               # pas un stage
        7: job("Stage H/F - Contrôle de gestion - Paris"),                         # France finance
    })
    got = {i: ss.fetch_single_id(sess, i, lz) for i in range(1, 8)}
    assert not any(err for _, err in got.values())
    assert {i: bool(g[0]) for i, g in got.items()} == {1: True, 2: False, 3: False, 4: False, 5: True, 6: False, 7: True}
    assert ss.EDR.perimeter is None and ss.SCHRODERS.perimeter is None  # EdR / Schroders : toujours tous pays


# --- init silencieuse, alerte d'une nouvelle offre, boutons ---------------------------------------------------

def test_silent_init_then_new_internship_alerted(monkeypatch, world):
    sent, lz = world
    serve(monkeypatch, {103: job("Stage M&A Paris")})
    ss.main(lz)
    assert ss.load_known(lz) == {"103"} and sent == []  # 1re tranche : stock en ligne mémorisé, rien envoyé
    ss.main(lz)
    assert sent == [] and ss.load_known(lz) == {"103"}  # 2e tranche : toujours silencieux
    day(lz, monkeypatch, {103: job("Stage M&A Paris"), 106: job("Stage Risk Management Paris")})
    assert len(sent) == 1 and "LAZARD" in sent[0][0] and "#106" in sent[0][0]
    assert f"{HOST}/hcmUI/CandidateExperience/en/sites/LazardStudentCareers/job/106" in sent[0][0]
    assert sent[0][1]["apply_url"]  # publiée : bouton Postuler
    assert "106" in json.load(open(bs.KNOWN_FILE))[BANK]  # la liste publique ne la ré-alertera pas


def test_known_from_public_list_not_realerted(monkeypatch, world):
    sent, lz = world
    init(lz, monkeypatch)
    known = json.load(open(bs.KNOWN_FILE))
    known[BANK].append("101")
    json.dump(known, open(bs.KNOWN_FILE, "w"))
    day(lz, monkeypatch, {101: job("Stage Corporate Finance Paris"), 102: job("Stage Audit", "LU", "Luxembourg")})
    assert len(sent) == 1 and "#102" in sent[0][0]
    assert ss.load_known(lz) == {"101", "102"}


def test_unpublished_no_apply_button_then_published_card(monkeypatch, world):
    sent, lz = world
    init(lz, monkeypatch)
    day(lz, monkeypatch, {104: job("Stage M&A Paris", posted=None)})
    assert len(sent) == 1 and "Pas encore publiée" in sent[0][0] and sent[0][1]["apply_url"] is None
    assert "104" not in json.load(open(bs.KNOWN_FILE))[BANK] and prepub.has(BANK, "104")
    day(lz, monkeypatch, {104: job("Stage M&A Paris")})  # publiée : le scan se tait, c'est la liste qui parle
    assert len(sent) == 1
    assert bs.process_bank(bs.load_known(), BANK, lambda: [list_job("50"), list_job("104")]) == 1
    msg, kw = sent[-1]
    assert len(sent) == 2 and "MAINTENANT PUBLIÉE" in msg and "NOUVELLE OFFRE" not in msg and kw["apply_url"]
    assert not prepub.has(BANK, "104")


def test_probe_and_scan_give_one_card(monkeypatch, world):
    sent, lz = world
    init(lz, monkeypatch)
    monkeypatch.setattr(op, "public_max", lambda s, h, si: 103)
    monkeypatch.setattr(op, "detail", lambda s, h, si, jid: job("Stage M&A Paris", posted=None) if jid == 104 else None)
    op.probe_host(None, {}, bs.load_known(), BANK, HOST, "LazardStudentCareers")
    assert len(sent) == 1 and "REPÉRÉ AVANT LA LISTE" in sent[0][0]
    day(lz, monkeypatch, {104: job("Stage M&A Paris", posted=None)})
    assert len(sent) == 1  # le scan par numéro se tait
    # ordre inverse : le scan alerte d'abord, la sonde se tait
    day(lz, monkeypatch, {107: job("Internship Treasury", posted=None)})
    assert len(sent) == 2
    monkeypatch.setattr(op, "public_max", lambda s, h, si: 106)
    monkeypatch.setattr(op, "detail", lambda s, h, si, jid: job("Internship Treasury", posted=None) if jid == 107 else None)
    op.probe_host(None, {}, bs.load_known(), BANK, HOST, "LazardStudentCareers")
    assert len(sent) == 2


# --- plage, tranches, blocage ---------------------------------------------------------------------------------

def test_range_and_slices_respected(monkeypatch, world):
    _, lz = world
    sess = serve(monkeypatch, {})
    ss.main(lz)
    assert sorted(sess.asked) == [100, 101, 102, 103, 104]  # 1re tranche seulement
    sess.asked.clear()
    ss.main(lz)
    assert sorted(sess.asked) == [105, 106, 107, 108, 109]  # 2e tranche, jamais au-delà de la borne
    sess.asked.clear()
    ss.main(lz)
    assert sess.asked == []  # balayage du jour terminé : plus rien jusqu'à demain


def test_block_429_stops_scan(monkeypatch, world):
    _, lz = world
    serve(monkeypatch, {}, blocked={102})
    with pytest.raises(RuntimeError, match="403/429"):
        ss.scan_range(100, 109, max_workers=1, t=lz)


def test_real_lazard_target_settings():
    lz = ss.LAZARD
    assert (lz.scan_min, lz.scan_max, lz.slice_size) == (6500, 7300, 201)
    assert lz.host == HOST and lz.ui_site == lz.detail_site == "LazardStudentCareers" and lz.banks_key == "Lazard"
    assert lz.stop_on_block and lz.min_gap >= ss.EDR.min_gap and lz.workers <= 2
    assert lz.perimeter is ss.lu_fr_perimeter and lz.alert_above == 7000
    assert os.path.basename(lz.known_file) == "lazard_known_internships.json"
    assert os.path.basename(lz.state_file) == "lazard_scan_state.json"
    slices = -(-(lz.scan_max - lz.scan_min + 1) // lz.slice_size)
    assert slices == 4 and lz.slice_size * lz.min_gap < 300  # ~200 s par passage, 801 requêtes par jour


def test_bound_alert_uses_alert_above(monkeypatch):
    sent = []
    monkeypatch.setattr(ss, "send_telegram_message", lambda msg, *a, **k: sent.append(msg) or True)
    ss.scan_watch(ss.LAZARD, False, 6841, now=1.0)  # id réel actuel : pas d'alerte (90 % de 7300 serait 6570)
    assert sent == []
    ss.scan_watch(ss.LAZARD, False, 7001, now=2.0)
    assert len(sent) == 1 and "7001" in sent[0]


def test_check_step_after_edr_and_not_run(monkeypatch):
    names = [n for n, _ in cao.STEPS]
    assert names.index("Lazard (n°)") == names.index("Edmond de Rothschild (n°)") + 1
    monkeypatch.setattr(ss, "main", lambda t=None, deadline=None: "not_run")
    assert isinstance(cao.check_lazard_scan(), cao.NotRun)
    monkeypatch.setattr(ss, "main", lambda t=None, deadline=None: None)
    assert not isinstance(cao.check_lazard_scan(), cao.NotRun)


def test_lazard_state_files_ignored():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for f in ("lazard_known_internships.json", "lazard_scan_state.json"):
        assert subprocess.run(["git", "check-ignore", f"config/{f}"], cwd=root, capture_output=True).returncode == 0


# --- budget du passage (12 min) : EdR et Lazard ne se suivent jamais, une tranche ne démarre que si elle tient ----

def test_lazard_waits_when_edr_slice_ran(monkeypatch):
    calls = []
    monkeypatch.setattr(ss, "main", lambda t=None, deadline=None: calls.append(t) or None)
    monkeypatch.setattr(cao, "_edr_ran", False)
    cao.check_edr_scan()
    res = cao.check_lazard_scan()
    assert isinstance(res, cao.NotRun) and calls == [ss.EDR]  # tranche EdR faite : Lazard au passage suivant
    monkeypatch.setattr(cao, "_edr_ran", False)  # passage où EdR n'a rien tenté
    monkeypatch.setattr(ss, "main", lambda t=None, deadline=None: calls.append(t) or ("not_run" if t is ss.EDR else None))
    cao.check_edr_scan()
    assert not isinstance(cao.check_lazard_scan(), cao.NotRun) and calls[-1] is ss.LAZARD


def test_slice_skipped_without_failure_when_budget_too_short(monkeypatch, world):
    _, lz = world
    lz.min_gap = 1.0  # tranche de 5 ids = 5 s ; il faut 5 + SLICE_MARGIN de budget
    sess = serve(monkeypatch, {})
    assert ss.main(lz, deadline=ss.time.monotonic() + 40) == "not_run"
    assert sess.asked == [] and "last_failed_attempt" not in ss._st(lz)  # ni scan raté ni délai de 2 h
    ss.main(lz, deadline=ss.time.monotonic() + 600)
    assert sorted(sess.asked) == [100, 101, 102, 103, 104]
