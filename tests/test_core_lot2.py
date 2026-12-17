"""Lot 2 « ne jamais tomber en silence » : tests hors réseau (passage manqué, source tombée à 0, cache robots
périmé, verrou du cache de fiches, échappement du heartbeat, timeout par défaut, sujet e-mail, santé corrompue)."""
import json
import logging
import os
import sys
import threading
from datetime import datetime

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import notify_telegram as nt  # noqa: E402
import notify_email as ne  # noqa: E402
import banks_scanner as bs  # noqa: E402
import check_all_offers as cao  # noqa: E402
import http_util as hu  # noqa: E402

TOKEN = "123456789:AAH-fake_token_for_tests_0123456789abc"


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(nt, "CONFIG_PATH", str(tmp_path / "absent.json"))
    monkeypatch.setattr(nt, "HEALTH_FILE", str(tmp_path / "source_health.json"))
    monkeypatch.setattr(nt, "DETAIL_CACHE_FILE", str(tmp_path / "detail_cache.json"))
    monkeypatch.setattr(nt, "DISABLED_FILE", str(tmp_path / "sources_disabled.json"))
    monkeypatch.setattr(requests.Session, "request", requests.Session.request)  # restauré après install()
    monkeypatch.setattr(hu, "_robots", {})
    monkeypatch.setattr(hu, "_cache_file", None)
    monkeypatch.setattr(hu.time, "sleep", lambda s: None)
    hu.counts.clear()


@pytest.fixture
def sent(monkeypatch):
    msgs = []

    def fake(msg, *a, **k):
        msgs.append(msg)
        return True
    for mod in (nt, bs, cao):
        monkeypatch.setattr(mod, "send_telegram_message", fake)
    return msgs


def ts(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute).timestamp()


# --- 1. passage manqué ---

def test_missed_run_alert_same_day_only(sent):
    assert cao.check_missed_run(ts(10, 10)) is None and sent == []  # 1er passage : rien à comparer
    assert cao.check_missed_run(ts(10, 11)) is None and sent == []  # 1 h : normal
    gap = cao.check_missed_run(ts(10, 14))  # 3 h plus tard, même jour : manqué
    assert gap == pytest.approx(3.0) and len(sent) == 1 and "Passage manqué de 3.0 h" in sent[0]
    assert cao.check_missed_run(ts(11, 8)) is None and len(sent) == 1  # nuit : pas d'alerte au 1er passage du matin
    assert nt.load_health()["_last_run"] == ts(11, 8)


# --- 2. source brute tombée à 0 ---

def test_raw_zero_four_passes_one_alert(sent):
    for _ in range(3):
        nt.record_raw_count("S", 5)
    for n in range(1, 8):
        nt.record_raw_count("S", 0)
        assert len(sent) == (1 if n >= 4 else 0)  # une seule alerte, au 4e passage à 0
    assert "Source S : 0 offre brute depuis 4 passages" in sent[0]
    nt.record_raw_count("S", 2)  # rétablie : nouvelle alerte possible
    for _ in range(4):
        nt.record_raw_count("S", 0)
    assert len(sent) == 2


def test_raw_zero_never_seen_no_alert(sent):
    for _ in range(10):
        nt.record_raw_count("Filtree", 0)  # source déjà filtrée stage+LU : 0 est son état normal
    assert sent == []


# --- 3. cache robots.txt sur disque ---

def _fake_orig(monkeypatch, answers):
    calls = []

    def fake(session, method, url, **k):
        calls.append(url)
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return type("R", (), {"status_code": a[0], "text": a[1], "history": [], "headers": {}, "url": url})()
    monkeypatch.setattr(hu, "_orig", fake)
    return calls


def test_robots_stale_disk_rules_reused_on_failure(monkeypatch, tmp_path):
    path = str(tmp_path / "robots_cache.json")
    monkeypatch.setattr(hu, "_cache_file", path)
    calls = _fake_orig(monkeypatch, [(200, "User-agent: *\nDisallow: /secret")])
    rules = hu._robots_rules(None, "https://a.lu", hu.UA)
    assert not hu.allowed(rules, "/secret") and os.path.exists(path)
    # nouveau processus (cache mémoire vide) : entrée fraîche lue sur disque, aucune requête
    hu._robots.clear()
    again = hu._robots_rules(None, "https://a.lu", hu.UA)
    assert not hu.allowed(again, "/secret") and hu.allowed(again, "/ok") and len(calls) == 1
    # entrée périmée + robots.txt en 503 puis injoignable : règles périmées réutilisées
    data = json.load(open(path))
    data["https://a.lu"]["ts"] -= 2 * hu.ROBOTS_TTL
    json.dump(data, open(path, "w"))
    for answer in ([(503, "")], [requests.ConnectionError("x")] * 2):
        hu._robots.clear()
        _fake_orig(monkeypatch, list(answer))
        got = hu._robots_rules(None, "https://a.lu", hu.UA)
        assert not hu.allowed(got, "/secret") and hu.allowed(got, "/ok")


def test_robots_failure_without_cache_still_abstains(monkeypatch, tmp_path):
    monkeypatch.setattr(hu, "_cache_file", str(tmp_path / "robots_cache.json"))
    _fake_orig(monkeypatch, [(503, "")])
    with pytest.raises(RuntimeError, match="indisponible"):
        hu._robots_rules(None, "https://b.lu", hu.UA)


# --- 4. cache des fiches : lecture-modif-écriture sous verrou ---

def test_detail_cache_threads_lose_nothing():
    names = [f"S{i}" for i in range(12)]
    threads = [threading.Thread(target=nt.save_detail_cache, args=(n, {"k": {"stage": True}})) for n in names]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(json.load(open(nt.DETAIL_CACHE_FILE))) == sorted(names)


# --- 5. heartbeat échappé ---

def test_heartbeat_escapes_source_names(sent):
    nt.save_health({"A<b>&": {"fails": 3, "since": "x", "alerted": True}})
    cao.daily_heartbeat()
    assert "A&lt;b&gt;&amp;" in sent[0] and "A<b>" not in sent[0]


# --- 6. timeout par défaut ---

def test_default_timeout_added(monkeypatch):
    seen = []

    def fake(self, method, url, *a, **k):
        seen.append((url, k.get("timeout")))
        return type("R", (), {"status_code": 404, "text": "", "history": [], "headers": {}, "url": url})()
    monkeypatch.setattr(requests.Session, "request", fake)
    hu.install()
    s = requests.Session()
    s.get("https://a.lu/x")
    s.get("https://a.lu/y", timeout=5)
    assert ("https://a.lu/x", 30) in seen and ("https://a.lu/y", 5) in seen


# --- 7. listener : exception fatale tracée, sans token ---

def test_listener_logs_fatal_exception_without_token(monkeypatch, caplog):
    import telegram_listener as tl

    def boom():
        raise requests.ConnectionError(f"HTTPSConnectionPool: https://api.telegram.org/bot{TOKEN}/getMe")
    monkeypatch.setattr(tl, "main", boom)
    monkeypatch.setattr(tl, "_token", TOKEN)
    caplog.set_level(logging.ERROR)
    assert tl.run() == 1
    assert "exception fatale" in caplog.text and "ConnectionError" in caplog.text and TOKEN not in caplog.text


# --- 8. sujet d'e-mail sur une seule ligne ---

def test_email_subject_single_line():
    card = "🏢 <b>Entreprise :</b> Banque\n💼 <b>Poste :</b> Intern"
    msg = ne.build_email(card, None, {"subject_prefix": "[A]\nBcc: x", "to": "a@b.c", "from": "a@b.c"})
    assert str(msg["Subject"]) == "[A] Bcc: x Banque – Intern"


# --- 9. _rafale corrompu ---

@pytest.mark.parametrize("bad", [{"_rafale": ["x"]}, {"_rafale": "oops"}, {"_rafale": {"B": "oops"}}])
def test_watch_survives_corrupt_rafale(sent, bad):
    nt.save_health(bad)
    assert bs._watch("B", 5, [], 5) is None
    assert nt.load_health()["_rafale"]["B"]["hist"] == [5]
