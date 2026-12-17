"""Envoi Telegram durci (retries, panne) et chien de garde : Telegram simulé, aucun réseau."""
import json
from datetime import datetime

import pytest
import requests

import notify_telegram as nt
import watchdog as wd


class _Resp:
    def __init__(self, code, body=None):
        self.status_code, self._body, self.text = code, body or {}, json.dumps(body or {})

    def json(self):
        return self._body


def _setup(monkeypatch, tmp_path, script):
    """script : liste de codes HTTP ou d'exceptions, un par appel."""
    cfg = tmp_path / "telegram.json"
    cfg.write_text(json.dumps({"bot_token": "T", "chat_id": "1", "admin_chat_id": "2"}), encoding="utf-8")
    monkeypatch.setattr(nt, "CONFIG_PATH", str(cfg))
    sleeps = []
    monkeypatch.setattr(nt.time, "sleep", lambda s: sleeps.append(s))
    calls = []

    def post(url, json=None, timeout=None):
        calls.append(json)
        step = script[len(calls) - 1]
        if isinstance(step, Exception):
            raise step
        body = {"ok": step == 200, "description": "x"}
        if isinstance(step, tuple):
            step, body = step[0], {"ok": False, "parameters": {"retry_after": step[1]}} if False else step[1]
        return _Resp(step, body)

    monkeypatch.setattr(requests, "post", post)
    return calls, sleeps


def test_network_errors_retried_then_ok(monkeypatch, tmp_path):
    t = requests.ConnectTimeout("t")
    calls, sleeps = _setup(monkeypatch, tmp_path, [t, t, t, 200])
    assert nt.send_telegram_message("x") is True and len(calls) == 4 and sleeps == [3, 10, 20]


def test_network_down_returns_false_and_records_outage(monkeypatch, tmp_path):
    t = requests.ReadTimeout("t")
    calls, _ = _setup(monkeypatch, tmp_path, [t] * 4)
    assert nt.send_telegram_message("x") is False and len(calls) == 4
    assert json.load(open(nt.OUTAGE_FILE))["since"]


def test_429_honours_retry_after_and_5xx_retried(monkeypatch, tmp_path):
    calls, sleeps = _setup(monkeypatch, tmp_path, [(429, {"ok": False, "parameters": {"retry_after": 17}}), 502, 200])
    assert nt.send_telegram_message("x") is True and sleeps == [17.0, 10]


def test_429_retry_after_capped_at_60(monkeypatch, tmp_path):
    _, sleeps = _setup(monkeypatch, tmp_path, [(429, {"ok": False, "parameters": {"retry_after": 900}}), 200])
    assert nt.send_telegram_message("x") is True and sleeps == [60]


def test_persistent_5xx_false(monkeypatch, tmp_path):
    calls, _ = _setup(monkeypatch, tmp_path, [500] * 4)
    assert nt.send_telegram_message("x") is False and len(calls) == 4


def test_401_not_retried(monkeypatch, tmp_path):
    calls, _ = _setup(monkeypatch, tmp_path, [401])
    assert nt.send_telegram_message("x") is False and len(calls) == 1


def test_outage_recovery_message_after_long_outage(monkeypatch, tmp_path):
    calls, _ = _setup(monkeypatch, tmp_path, [200])
    nt.atomic_write(nt.OUTAGE_FILE, json.dumps({"since": "2020-01-01 10:00"}))
    assert nt.send_telegram_message("offre") is True
    assert len(calls) == 1  # le message « de nouveau joignable » est technique : muet (ADMIN_TELEGRAM False)
    import os
    assert not os.path.exists(nt.OUTAGE_FILE)


def test_short_outage_no_recovery_message(monkeypatch, tmp_path):
    calls, _ = _setup(monkeypatch, tmp_path, [200])
    nt.atomic_write(nt.OUTAGE_FILE, json.dumps({"since": datetime.now().strftime("%Y-%m-%d %H:%M")}))
    assert nt.send_telegram_message("offre") is True and len(calls) == 1


def test_long_message_truncated_to_4096(monkeypatch, tmp_path):
    calls, _ = _setup(monkeypatch, tmp_path, [200])
    assert nt.send_telegram_message("<b>" + "a" * 6000 + "</b>") is True
    assert len(calls[0]["text"]) <= 4096 and calls[0]["text"].endswith("</b>")


# --- chien de garde -----------------------------------------------------------------

def ts(h, m=0, d=7):
    return datetime(2026, 12, d, h, m).timestamp()


@pytest.fixture
def sent(monkeypatch, tmp_path):
    out = []
    monkeypatch.setattr(nt, "send_telegram_message", lambda msg, **kw: out.append((msg, kw)) or True)
    return out


def test_watchdog_alert_after_grace_then_remind_then_recovery(sent):
    last = ts(9, 0)
    assert wd.check(ts(10, 30), last_run=last, status="Disabled") == "pending" and sent == []
    assert wd.check(ts(10, 45), last_run=last, status="Disabled") == "alert"
    assert "Disabled" in sent[0][0] and sent[0][1] == {"admin": True}
    assert wd.check(ts(11, 30), last_run=last, status="Disabled") is None  # pas de spam
    assert wd.check(ts(13, 50), last_run=last, status="Disabled") == "remind"
    assert wd.check(ts(14, 0), last_run=ts(13, 55), status="Ready") == "recovered"
    assert wd.check(ts(14, 20), last_run=ts(14, 15), status="Ready") is None and len(sent) == 3


def test_watchdog_fresh_run_never_alerts(sent):
    assert wd.check(ts(10, 0), last_run=ts(9, 50)) is None and sent == []


def test_watchdog_silent_outside_window(sent):
    assert wd.check(ts(22, 0), last_run=ts(18, 0)) is None
    assert wd.check(ts(22, 30), last_run=ts(18, 0)) is None
    assert wd.check(ts(6, 0, d=8), last_run=ts(18, 0)) is None and sent == []


def test_watchdog_morning_catchup_no_false_alarm(sent):
    # PC allumé à 9 h, dernier passage hier ; la tâche rattrape à 9 h 05 : le 2e contrôle voit un passage frais
    assert wd.check(ts(9, 0), last_run=ts(19, 0, d=6)) == "pending"
    assert wd.check(ts(9, 12), last_run=ts(9, 5)) is None and sent == []


def test_watchdog_unknown_last_run_alerts_and_retries_if_send_fails(monkeypatch, tmp_path):
    res = iter([False, True])
    monkeypatch.setattr(nt, "send_telegram_message", lambda msg, **kw: next(res))
    assert wd.check(ts(10, 0), last_run=None, status=None) == "pending"
    assert wd.check(ts(10, 15), last_run=None, status=None) is None  # envoi raté : pas marqué
    assert wd.check(ts(10, 30), last_run=None, status=None) == "alert"


def test_watchdog_reads_last_run_from_health_file(tmp_path):
    p = tmp_path / "h.json"
    p.write_text(json.dumps({"_last_run": 123.5}))
    assert wd.read_last_run(str(p)) == 123.5
    p.write_text("{pas du json")
    assert wd.read_last_run(str(p)) is None
    assert wd.read_last_run(str(tmp_path / "absent.json")) is None


def test_second_send_in_outage_single_attempt_and_reset(monkeypatch, tmp_path):
    t = requests.ReadTimeout("t")
    calls, sleeps = _setup(monkeypatch, tmp_path, [t] * 4 + [t, 200])
    assert nt.send_telegram_message("a") is False and len(calls) == 4 and len(sleeps) == 3
    assert nt.send_telegram_message("b") is False and len(calls) == 5 and len(sleeps) == 3  # 1 post, 0 sleep
    assert nt.send_telegram_message("c") is True  # un succes remet le drapeau a zero
    assert nt._tg_down is False


def test_task_status_no_window_and_replace_decoding(monkeypatch):
    seen = {}

    class R:
        stdout = '"\JobOffersMonitor_15min","08/12/2026 07:00:00","D�sactiv�"'

    def run(cmd, **kw):
        seen.update(kw)
        return R()

    monkeypatch.setattr(wd.os, "name", "nt")
    monkeypatch.setattr(wd.subprocess, "run", run)
    assert wd.task_status().startswith("D")
    assert seen["errors"] == "replace" and "creationflags" in seen
