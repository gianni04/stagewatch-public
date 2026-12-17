"""Garde-fou : aucun test ne doit joindre la vraie API Telegram (un test oublié a déjà envoyé un message réel)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))


@pytest.fixture(autouse=True)
def _no_real_telegram(monkeypatch):
    import requests

    real_post = requests.post

    def guarded_post(url, *a, **kw):
        if "api.telegram.org" in str(url):
            raise RuntimeError("test : appel réel à api.telegram.org bloqué (remplace send_telegram_message)")
        return real_post(url, *a, **kw)

    monkeypatch.setattr(requests, "post", guarded_post)


@pytest.fixture(autouse=True)
def _no_real_scope_dropped(tmp_path, monkeypatch):
    """banks_scanner.scoped() mémorise les offres écartées du jour : jamais dans le vrai config/."""
    import banks_scanner
    monkeypatch.setattr(banks_scanner, "DROPPED_FILE", str(tmp_path / "scope_dropped.json"), raising=False)


@pytest.fixture(autouse=True)
def _no_real_detail_cache(tmp_path, monkeypatch):
    """Les sources avec cache de fiches (detail_cache) ne doivent jamais écrire dans le vrai config/detail_cache.json."""
    import notify_telegram
    monkeypatch.setattr(notify_telegram, "DETAIL_CACHE_FILE", str(tmp_path / "detail_cache_test.json"))


@pytest.fixture(autouse=True)
def _no_real_state_files(tmp_path, monkeypatch):
    """Santé, kill-switch, base des banques : jamais dans le vrai config/ (lot B : plus aucun test n'y écrit)."""
    import notify_telegram
    import banks_scanner
    monkeypatch.setattr(notify_telegram, "HEALTH_FILE", str(tmp_path / "source_health.json"))
    monkeypatch.setattr(notify_telegram, "DISABLED_FILE", str(tmp_path / "sources_disabled.json"))
    monkeypatch.setattr(notify_telegram, "_tg_down", False)  # drapeau de panne : jamais hérité d'un test
    monkeypatch.setattr(notify_telegram, "OUTAGE_FILE", str(tmp_path / "telegram_outage.json"))
    import watchdog
    monkeypatch.setattr(watchdog, "STATE_FILE", str(tmp_path / "watchdog_state.json"))
    monkeypatch.setattr(banks_scanner, "KNOWN_FILE", str(tmp_path / "banks_known.json"))
    import check_all_offers
    monkeypatch.setattr(check_all_offers, "listener_running", lambda lock_path=None: True)  # jamais le vrai verrou
    monkeypatch.setattr(banks_scanner, "_halted", False)  # drapeau « état non inscriptible » : jamais hérité d'un test


@pytest.fixture(autouse=True)
def _no_real_prepub(tmp_path, monkeypatch):
    """Offres signalées avant publication : jamais dans le vrai config/prepub_alerted.json."""
    import prepub
    monkeypatch.setattr(prepub, "PREPUB_FILE", str(tmp_path / "prepub_alerted.json"))


@pytest.fixture(autouse=True)
def _no_real_lazard_scan_files(tmp_path, monkeypatch):
    """Scan par numéro de Lazard : ses fichiers d'état ne sont jamais ceux du vrai config/ (lot D)."""
    import schroders_internships_scanner as ss
    monkeypatch.setattr(ss.LAZARD, "known_file", str(tmp_path / "lazard_known_internships.json"))
    monkeypatch.setattr(ss.LAZARD, "state_file", str(tmp_path / "lazard_scan_state.json"))


@pytest.fixture(autouse=True)
def _no_real_alerted_keys(tmp_path, monkeypatch):
    """Clés anti-doublons persistantes : jamais dans le vrai config/alerted_keys.json."""
    import dedup
    monkeypatch.setattr(dedup, "ALERTED_FILE", str(tmp_path / "alerted_keys.json"))
