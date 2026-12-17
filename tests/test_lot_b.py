"""Lot B : le bot ne peut plus être mort ou aveugle sans que l'utilisateur le sache (hors réseau)."""
import os
import sys
from datetime import datetime

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import notify_telegram as nt  # noqa: E402
import banks_scanner as bs  # noqa: E402
import check_all_offers as cao  # noqa: E402
import schroders_internships_scanner as ss  # noqa: E402

_real_listener_running = cao.listener_running  # conftest le remplace par un faux pour chaque test
TODAY = datetime.now().strftime("%Y-%m-%d")


@pytest.fixture
def sent(monkeypatch):
    msgs = []

    def fake(msg, *a, **k):
        msgs.append(msg)
        return True
    for mod in (nt, bs, cao, ss):
        monkeypatch.setattr(mod, "send_telegram_message", fake)
    return msgs


# --- 1. « Bot actif » honnête --------------------------------------------------

def test_banques_step_failure_recorded_and_alerts_on_third(monkeypatch, sent):
    def boom(deadline=None):
        raise OSError("disque")
    monkeypatch.setattr(cao, "STEPS", (("Banques", boom),))
    monkeypatch.setattr(cao, "check_missed_run", lambda: None)
    monkeypatch.setattr(cao, "daily_heartbeat", lambda: None)
    for _ in range(3):
        cao._run()
    assert nt.load_health()["Banques"]["fails"] == 3
    assert len(sent) == 1 and "Banques" in sent[0] and "en panne" in sent[0]


def test_banques_step_success_clears_previous_failure(monkeypatch, sent):
    nt.save_health({"Banques": {"fails": 3, "since": "x", "alerted": True}})
    monkeypatch.setattr(cao, "STEPS", (("Banques", lambda deadline=None: "ok"),))
    monkeypatch.setattr(cao, "check_missed_run", lambda: None)
    monkeypatch.setattr(cao, "daily_heartbeat", lambda: None)
    cao._run()
    assert nt.load_health()["Banques"]["fails"] == 0 and any("rétablie" in m for m in sent)


def test_heartbeat_counts_ok_only_for_sources_seen_today(sent):
    nt.save_health({"A": {"fails": 0, "since": None, "alerted": False},
                    "B": {"fails": 0, "since": None, "alerted": False},
                    "_seen": {"A": TODAY, "B": "2020-01-01"}})
    cao.daily_heartbeat()
    assert sent[0].startswith("🤖 Bot actif : 1 sources OK, 0 en panne")
    assert "B (dernier : 2020-01-01)" in sent[0]


def test_heartbeat_all_stale_means_zero_ok(sent):
    """L'état d'avant (aucune date du jour) ne doit pas passer pour « N sources OK »."""
    nt.save_health({"A": {"fails": 0, "since": None, "alerted": False}})
    cao.daily_heartbeat()
    assert "0 sources OK" in sent[0] and "jamais" in sent[0]


def test_record_health_marks_seen_today():
    nt.record_health("A")
    assert nt.load_health()["_seen"]["A"] == TODAY


# --- 2. record_health / load_health protégés -----------------------------------

def test_record_health_survives_permission_error(monkeypatch):
    def locked():
        raise PermissionError("verrou antivirus")
    monkeypatch.setattr(nt, "load_health", locked)
    nt.record_health("A", ValueError("x"))  # ne lève pas


def test_banks_main_continues_after_health_oserror(monkeypatch, sent):
    calls = []

    def flaky(bank, err=None):
        calls.append(bank)
        if bank == "S1":
            raise PermissionError("verrou")
    monkeypatch.setattr(bs, "record_health", flaky)
    monkeypatch.setattr(bs, "SOURCES", {"S1": lambda: [], "S2": lambda: [], "S3": lambda: []})
    monkeypatch.setattr(bs, "record_raw_count", lambda *a: None)
    bs.main()
    assert sorted(calls) == ["S1", "S2", "S3"]


# --- 3. Maintenance Workday sans limite ----------------------------------------

def _maint(name="W", now=None):
    from http_util import WorkdayMaintenance
    nt.record_health(name, WorkdayMaintenance("maint"), now=now)


def test_workday_maintenance_alerts_once_after_24h_then_recovers(sent):
    t0 = datetime(2026, 11, 14, 8, 0)
    _maint(now=t0)
    assert nt.load_health()["W"]["maint_since"] == "2026-11-14 08:00"
    _maint(now=datetime(2026, 11, 15, 7, 0))
    assert sent == []  # 23 h : pas d'alerte
    _maint(now=datetime(2026, 11, 15, 9, 0))
    _maint(now=datetime(2026, 11, 15, 10, 0))
    assert len(sent) == 1 and "maintenance Workday depuis 2026-11-14 08:00" in sent[0]
    assert nt.load_health()["W"]["fails"] == 0
    nt.record_health("W", now=datetime(2026, 11, 15, 11, 0))
    assert len(sent) == 2 and "terminée" in sent[1]
    h = nt.load_health()["W"]
    assert "maint_since" not in h and "maint_alerted" not in h and "maint" not in h


def test_workday_maintenance_short_ends_silently(sent):
    _maint(now=datetime(2026, 11, 14, 8, 0))
    nt.record_health("W", now=datetime(2026, 11, 14, 9, 0))
    assert sent == [] and "maint_since" not in nt.load_health()["W"]


# --- 4. Scan EdR par numéro ------------------------------------------------------

def _edr_copy(tmp_path):
    t = ss.Target("EdRtest", "EDRTEST", "h", "S", 1900, 4000, known_file=str(tmp_path / "k.json"),
                  state_file=str(tmp_path / "s.json"), slice_size=250)
    return t


def test_edr_not_run_pass_does_not_reset_failures(monkeypatch, sent):
    nt.save_health({"Edmond de Rothschild (n°)": {"fails": 2, "since": "x", "alerted": False}})
    monkeypatch.setattr(ss, "main", lambda t=None, deadline=None: "not_run")
    monkeypatch.setattr(cao, "STEPS", (("Edmond de Rothschild (n°)", cao.check_edr_scan),))
    monkeypatch.setattr(cao, "check_missed_run", lambda: None)
    monkeypatch.setattr(cao, "daily_heartbeat", lambda: None)
    cao._run()
    assert nt.load_health()["Edmond de Rothschild (n°)"]["fails"] == 2


def test_edr_main_returns_not_run_when_retry_delay_active(tmp_path, monkeypatch, sent):
    import json
    import time
    t = _edr_copy(tmp_path)
    (tmp_path / "k.json").write_text("[]")
    (tmp_path / "s.json").write_text(json.dumps({"last_failed_attempt": time.time() - 60, "cursor": 1900}))
    assert ss.main(t) == "not_run"


def test_scan_stuck_alerts_once_after_6h(tmp_path, sent):
    import json
    t = _edr_copy(tmp_path)
    now = 1_000_000.0
    (tmp_path / "s.json").write_text(json.dumps({"last_failed_attempt": now - 7 * 3600}))
    ss.scan_watch(t, None, now=now)
    ss.scan_watch(t, None, now=now + 900)
    assert len(sent) == 1 and "en échec depuis 7 h" in sent[0]
    ss.scan_watch(t, False, now=now + 1800)  # réussi : remis à zéro
    assert "first_fail" not in nt.load_health()["_scan"]["EdRtest"]


def test_scan_failure_tracked_from_first_fail(tmp_path, sent):
    t = _edr_copy(tmp_path)
    ss.scan_watch(t, True, now=1000.0)
    ss.scan_watch(t, True, now=1000.0 + 5 * 3600)
    assert sent == []
    ss.scan_watch(t, True, now=1000.0 + 7 * 3600)
    assert len(sent) == 1


def test_scan_bound_alert_once_above_90_percent(tmp_path, sent):
    t = _edr_copy(tmp_path)  # borne 4000
    ss.scan_watch(t, False, max_id=3600)
    assert sent == []
    ss.scan_watch(t, False, max_id=3601)
    ss.scan_watch(t, False, max_id=3900)
    assert len(sent) == 1 and "3601" in sent[0] and "4000" in sent[0]


def test_fetch_single_id_tracks_max_existing_id(tmp_path):
    t = _edr_copy(tmp_path)
    ss._MAX_SEEN.clear()

    class R:
        status_code = 200

        def json(self):
            return {"items": [{"Title": "Senior Accountant"}]}

    class S:
        def get(self, *a, **k):
            return R()
    assert ss.fetch_single_id(S(), 3777, t) == (None, False)
    assert ss._MAX_SEEN["EdRtest"] == 3777
    ss._MAX_SEEN.clear()


# --- 5. Rappel d'une panne qui dure ---------------------------------------------

def test_heartbeat_reminds_outage_over_24h(sent):
    nt.save_health({"Copie e-mail": {"fails": 9, "since": "04/11/2026 10:00", "alerted": True},
                    "Fresh": {"fails": 3, "since": datetime.now().strftime("%d/%m/%Y %H:%M"), "alerted": True},
                    "_seen": {"Copie e-mail": TODAY, "Fresh": TODAY}})
    cao.daily_heartbeat()
    assert "2 en panne" in sent[0]
    assert "En panne depuis plus de 24 h : Copie e-mail (depuis 04/11/2026 10:00)" in sent[0]
    assert "Fresh (depuis" not in sent[0]
    assert len(sent) == 1  # pas de message supplémentaire


# --- 6. Sources désactivées visibles ---------------------------------------------

def test_heartbeat_lists_disabled_sources(sent):
    import json
    open(nt.DISABLED_FILE, "w", encoding="utf-8").write(json.dumps(["Zed", "Alpha"]))
    nt.save_health({"A": {"fails": 0, "since": None, "alerted": False},
                    "Alpha": {"fails": 0, "since": None, "alerted": False},
                    "_seen": {"A": TODAY}})
    cao.daily_heartbeat()
    assert sent[0].startswith("🤖 Bot actif : 1 sources OK")  # Alpha désactivée : ni OK ni « pas tourné »
    assert "Sources désactivées" in sent[0] and "Alpha, Zed" in sent[0] and "Pas tourné" not in sent[0]


def test_heartbeat_flags_invalid_disabled_file(sent):
    open(nt.DISABLED_FILE, "w", encoding="utf-8").write('{"pas": "une liste"')
    nt.save_health({"A": {"fails": 0, "since": None, "alerted": False}, "_seen": {"A": TODAY}})
    cao.daily_heartbeat()
    assert "sources_disabled.json invalide" in sent[0]


def test_heartbeat_silent_without_disabled_file(sent):
    nt.save_health({"A": {"fails": 0, "since": None, "alerted": False}, "_seen": {"A": TODAY}})
    cao.daily_heartbeat()
    assert "désactivées" not in sent[0] and "invalide" not in sent[0]


# --- 7. Disque plein ---------------------------------------------------------------

def _usage(free_mb):
    return lambda path: type("U", (), {"total": 10**12, "used": 0, "free": int(free_mb * 1e6)})()


def test_low_disk_alerts_once_per_day(monkeypatch, sent):
    monkeypatch.setattr(bs.shutil, "disk_usage", _usage(150))
    assert bs.check_disk_space() is False
    assert bs.check_disk_space() is False
    assert len(sent) == 1 and "150 Mo libres" in sent[0]


def test_enough_disk_no_alert(monkeypatch, sent):
    monkeypatch.setattr(bs.shutil, "disk_usage", _usage(500))
    assert bs.check_disk_space() is True and sent == []


def test_save_known_failure_stops_sends_and_alerts(monkeypatch, sent):
    cards = []

    def send(msg, *a, **k):
        (sent if k.get("admin") else cards).append(msg)
        return True
    monkeypatch.setattr(bs, "send_telegram_message", send)

    def full(known):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(bs, "save_known", full)
    known = {"B": ["0"]}
    jobs = [{"id": str(i), "title": "Stage analyste", "location": "Luxembourg", "url": f"https://x/{i}"} for i in range(1, 4)]
    assert bs.process_bank(known, "B", lambda: jobs) == 1  # 1re carte partie, état non écrit -> arrêt
    assert len(cards) == 1
    assert len(sent) == 1 and "non écrit" in sent[0]
    assert bs.process_bank(known, "B", lambda: jobs) == 0  # autre banque du même passage : rien n'est envoyé
    assert len(cards) == 1 and len(sent) == 1  # et pas de 2e alerte


# --- 8. Listener du bouton non surveillé --------------------------------------------

def test_listener_lock_probe(tmp_path):
    import msvcrt
    path = str(tmp_path / "telegram_listener.lock")
    assert _real_listener_running(path) is False  # pas de fichier : jamais lancé, et il n'est pas créé
    assert not os.path.exists(path)
    holder = open(path, "a+")
    holder.seek(0)
    msvcrt.locking(holder.fileno(), msvcrt.LK_NBLCK, 1)  # comme telegram_listener.acquire_lock
    try:
        assert _real_listener_running(path) is True
        assert _real_listener_running(path) is True  # la sonde n'a rien relâché ni pris
    finally:
        holder.seek(0)
        msvcrt.locking(holder.fileno(), msvcrt.LK_UNLCK, 1)
        holder.close()
    assert _real_listener_running(path) is False  # verrou libre = listener arrêté
    assert _real_listener_running(path) is False  # la sonde a bien relâché le verrou


def test_heartbeat_reports_stopped_listener(monkeypatch, sent):
    monkeypatch.setattr(cao, "listener_running", lambda lock_path=None: False)
    nt.save_health({"A": {"fails": 0, "since": None, "alerted": False}, "_seen": {"A": TODAY}})
    cao.daily_heartbeat()
    assert "Listener du bouton" in sent[0] and "arrêté" in sent[0]


def test_heartbeat_silent_when_listener_running_or_unknown(monkeypatch, sent):
    nt.save_health({"A": {"fails": 0, "since": None, "alerted": False}, "_seen": {"A": TODAY}})
    for state in (True, None):
        monkeypatch.setattr(cao, "listener_running", lambda lock_path=None, s=state: s)
        nt.save_health({"A": {"fails": 0, "since": None, "alerted": False}, "_seen": {"A": TODAY}})
        cao.daily_heartbeat()
    assert len(sent) == 2 and all("Listener" not in m for m in sent)


# --- 9. scope.py : Esch, LU ------------------------------------------------------------

import scope  # noqa: E402


@pytest.mark.parametrize("loc", ["Esch, Germany", "Esch, Deutschland", "Lu'an, China", "Lu-Lu", "Lu'an", "Lulu Island",
                                 "Berchem, Belgium", "Berchem, Antwerp, Belgium"])
def test_scope_not_luxembourg(loc):
    assert not scope.is_luxembourg(loc)


@pytest.mark.parametrize("loc", ["Esch", "Esch-sur-Alzette", "Esch, Luxembourg", "LU", "lu", "Paris, LU", "Kirchberg, LU",
                                 "Luxembourg (LU)", "Berchem", "Cents", "Cents, Luxembourg", "Belval, lu"])
def test_scope_luxembourg(loc):
    assert scope.is_luxembourg(loc)
