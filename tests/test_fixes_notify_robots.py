"""Double HTTP 400 Telegram, plafond d'âge des règles robots périmées, health_slot silencieux (sans réseau)."""
import json
import logging
import time

import pytest
import requests

import http_util as hu
import notify_telegram as nt


class _Resp:
    def __init__(self, code, body=None):
        self.status_code, self._body, self.text = code, body or {}, json.dumps(body or {})

    def json(self):
        return self._body


def _fake_post(monkeypatch, tmp_path, codes):
    cfg = tmp_path / "telegram.json"
    cfg.write_text(json.dumps({"bot_token": "T", "chat_id": "1", "admin_chat_id": "2"}), encoding="utf-8")
    monkeypatch.setattr(nt, "CONFIG_PATH", str(cfg))
    monkeypatch.setattr(nt.time, "sleep", lambda *_: None)
    calls = []

    def post(url, json=None, timeout=None):
        calls.append(json)
        c = codes[len(calls) - 1]
        return _Resp(c, {"ok": c == 200, "description": "chat not found"})

    monkeypatch.setattr(requests, "post", post)
    return calls


def test_400_then_plain_text_ok(monkeypatch, tmp_path):
    calls = _fake_post(monkeypatch, tmp_path, [400, 200])
    assert nt.send_telegram_message("<b>x</b>") is True
    assert len(calls) == 2 and "parse_mode" not in calls[1]


def test_double_400_offer_is_false_and_no_admin_message(monkeypatch, tmp_path):
    calls = _fake_post(monkeypatch, tmp_path, [400, 400, 200])
    assert nt.send_telegram_message("<b>x</b>") is False  # retentée au passage suivant, silencieusement
    assert len(calls) == 2 and all(c["chat_id"] == "1" for c in calls)  # jamais vers le chat admin


@pytest.mark.parametrize("age_days, expect_rules", [(3, True), (8, False)])
def test_stale_robots_capped_at_7_days(monkeypatch, tmp_path, age_days, expect_rules):
    f = tmp_path / "robots_cache.json"
    f.write_text(json.dumps({"https://x.example": {"ts": time.time() - age_days * 86400, "rules": [["*", "d", "/z"]]}}),
                 encoding="utf-8")
    monkeypatch.setattr(hu, "_cache_file", str(f))
    monkeypatch.setattr(hu.time, "sleep", lambda *_: None)

    def down(*a, **k):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(hu, "_orig", down)
    if expect_rules:
        assert hu._robots_rules(requests.Session(), "https://x.example", "ua") == [["*", "d", "/z"]]
    else:
        with pytest.raises(RuntimeError, match="on s'abstient"):
            hu._robots_rules(requests.Session(), "https://x.example", "ua")


def test_health_slot_missing_key_silent_corrupt_logged(caplog):
    h = {}
    with caplog.at_level(logging.ERROR):
        nt.health_slot(h, "_raw", "B")
    assert h == {"_raw": {"B": {}}} and not caplog.records
    h = {"_raw": []}
    with caplog.at_level(logging.ERROR):
        nt.health_slot(h, "_raw", "B")
    assert any("corrompu" in r.getMessage() for r in caplog.records)
