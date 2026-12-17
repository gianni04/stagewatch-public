"""Copie e-mail des alertes : construction, absence de config, échec isolé de Telegram (sans réseau)."""
import json

import notify_email
import notify_telegram

CARD = ("🎓 <b>NOUVELLE OFFRE DE STAGE (EY LUXEMBOURG)</b>\n\n🏢 <b>Entreprise :</b> EY Luxembourg\n"
        "💼 <b>Poste :</b> Finance &amp; Accounting Intern\n📍 <b>Lieu :</b> Luxembourg\n"
        '🔗 <b>Lien :</b> <a href="https://careers.ey.com/job/1">Consulter l\'offre</a>')
CFG = {"smtp_host": "smtp.example", "user": "a@uni.lu", "password": "x", "to": "a@uni.lu", "subject_prefix": "[Stage LU]"}


def test_build_email_subject_and_links():
    msg = notify_email.build_email(CARD, "https://apply.example/1", CFG)
    assert msg["Subject"] == "[Stage LU] EY Luxembourg – Finance & Accounting Intern"
    assert msg["From"] == "a@uni.lu" and msg["To"] == "a@uni.lu"
    text = msg.get_body(("plain",)).get_content()
    assert "https://careers.ey.com/job/1" in text and "https://apply.example/1" in text
    assert "<b>" not in text


def test_no_config_sends_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(notify_email, "CONFIG_PATH", str(tmp_path / "absent.json"))
    assert notify_email.send_offer_email(CARD) is None  # pas de config : e-mail non utilisé, pas d'alerte


def test_placeholder_password_is_a_failure(tmp_path, monkeypatch):
    p = tmp_path / "email.json"
    p.write_text(json.dumps({**CFG, "password": "MOT_DE_PASSE_D_APPLICATION_GMAIL"}), encoding="utf-8")
    monkeypatch.setattr(notify_email, "CONFIG_PATH", str(p))

    def no_smtp(*a, **k):
        raise AssertionError("aucune connexion SMTP ne doit être tentée")

    monkeypatch.setattr(notify_email.smtplib, "SMTP", no_smtp)
    assert notify_email.send_offer_email(CARD) is False


def test_email_failure_tracked_in_health(tmp_path, monkeypatch):
    cfg = tmp_path / "telegram.json"
    cfg.write_text(json.dumps({"bot_token": "1:abc", "chat_id": "1"}), encoding="utf-8")
    monkeypatch.setattr(notify_telegram, "CONFIG_PATH", str(cfg))

    class Resp:
        status_code = 200
        text = "{}"

        def json(self):
            return {"ok": True}

    monkeypatch.setattr(notify_telegram.requests, "post", lambda *a, **k: Resp())
    calls = []
    monkeypatch.setattr(notify_telegram, "record_health", lambda name, err=None: calls.append((name, err)))
    for result in (False, True, None):
        monkeypatch.setattr(notify_email, "send_offer_email", lambda card, url=None, r=result: r)
        notify_telegram.send_telegram_message(CARD, with_letter_button=True)
    assert [n for n, _ in calls] == ["Copie e-mail", "Copie e-mail"]  # None (pas de config) : non suivi
    assert calls[0][1] is not None and calls[1][1] is None


def test_incomplete_config_disabled(tmp_path, monkeypatch):
    p = tmp_path / "email.json"
    p.write_text(json.dumps({"smtp_host": "h", "user": "u"}), encoding="utf-8")
    monkeypatch.setattr(notify_email, "CONFIG_PATH", str(p))
    assert notify_email.load_config() is None


def test_email_only_for_offers_and_never_breaks_telegram(tmp_path, monkeypatch):
    cfg = tmp_path / "telegram.json"
    cfg.write_text(json.dumps({"bot_token": "1:abc", "chat_id": "1"}), encoding="utf-8")
    monkeypatch.setattr(notify_telegram, "CONFIG_PATH", str(cfg))

    class Resp:
        status_code = 200
        text = "{}"

        def json(self):
            return {"ok": True}

    monkeypatch.setattr(notify_telegram.requests, "post", lambda *a, **k: Resp())
    sent = []

    def boom(card, url=None):
        sent.append(card)
        raise RuntimeError("smtp down")

    monkeypatch.setattr(notify_email, "send_offer_email", boom)
    assert notify_telegram.send_telegram_message(CARD, with_letter_button=True) is True  # e-mail en échec : alerte OK
    assert notify_telegram.send_telegram_message("✅ Source X rétablie", admin=True) is True  # muet (ADMIN_TELEGRAM False)
    assert notify_telegram.send_telegram_message("ℹ️ info") is True
    assert len(sent) == 1  # seule l'alerte d'offre est copiée par e-mail
