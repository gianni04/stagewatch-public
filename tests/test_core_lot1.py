"""Lot 1 « ne jamais perdre une offre » : tests hors réseau (état restauré, verrou, Telegram 400 / timeout,
sauvegarde après chaque envoi, sondage Oracle, Schroders, regex, plafond du hold)."""
import json
import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import notify_telegram as nt  # noqa: E402
import banks_scanner as bs  # noqa: E402
import check_all_offers as cao  # noqa: E402
import oracle_probe as op  # noqa: E402
import schroders_internships_scanner as ss  # noqa: E402


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(nt, "CONFIG_PATH", str(tmp_path / "absent.json"))
    monkeypatch.setattr(nt, "HEALTH_FILE", str(tmp_path / "source_health.json"))
    monkeypatch.setattr(nt, "DETAIL_CACHE_FILE", str(tmp_path / "detail_cache.json"))
    monkeypatch.setattr(nt, "DISABLED_FILE", str(tmp_path / "sources_disabled.json"))
    monkeypatch.setattr(bs, "KNOWN_FILE", str(tmp_path / "banks_known.json"))
    monkeypatch.setattr(ss, "KNOWN_FILE", str(tmp_path / "schroders_known_internships.json"))
    monkeypatch.setattr(ss, "SCAN_STATE_FILE", str(tmp_path / "schroders_scan_state.json"))
    monkeypatch.setattr(op, "STATE_FILE", str(tmp_path / "oracle_probe_state.json"))
    monkeypatch.setattr(bs.time, "sleep", lambda s: None)
    monkeypatch.setattr(nt.time, "sleep", lambda s: None)


@pytest.fixture
def sent(monkeypatch):
    msgs = []

    def fake(msg, *a, **k):
        msgs.append(msg)
        return True
    for mod in (nt, bs, ss, op):
        monkeypatch.setattr(mod, "send_telegram_message", fake)
    return msgs


class Resp:
    def __init__(self, code, body=None):
        self.status_code, self._body = code, body if body is not None else {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


@pytest.fixture
def tg(tmp_path, monkeypatch):
    """Vraie send_telegram_message, config factice, requests.post simulé : renvoie (payloads, réponses à jouer)."""
    cfg = tmp_path / "telegram.json"
    cfg.write_text(json.dumps({"bot_token": "123456789:AAH-fake_token_for_tests_0123456789abc", "chat_id": "1"}))
    monkeypatch.setattr(nt, "CONFIG_PATH", str(cfg))
    import notify_email
    monkeypatch.setattr(notify_email, "send_offer_email", lambda *a, **k: None)  # jamais de vrai e-mail
    payloads, answers = [], []

    def post(url, json=None, **k):
        payloads.append(json)
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(nt.requests, "post", post)
    return payloads, answers


# --- 1. banks_known.json : restauration depuis .bak ---

def test_known_restored_from_bak(sent, tmp_path):
    bs.save_known({"A": ["2", "1"]})
    assert os.path.exists(bs.KNOWN_FILE + ".bak")
    open(bs.KNOWN_FILE, "w").close()  # fichier principal vide
    assert bs.load_known() == {"A": ["1", "2"]}
    assert json.load(open(bs.KNOWN_FILE, encoding="utf-8")) == {"A": ["1", "2"]}
    assert any("restauré" in m for m in sent)
    assert any(".corrupt-" in n for n in os.listdir(tmp_path))  # le corrompu reste en quarantaine


def test_known_without_bak_starts_empty(sent):
    with open(bs.KNOWN_FILE, "w") as f:
        f.write("{oops")
    assert bs.load_known() == {}


# --- 2. verrou inter-processus ---

def test_lock_second_acquire_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(cao, "LOG_DIR", str(tmp_path / "logs"))
    assert cao.acquire_lock() is True
    try:
        assert cao.acquire_lock() is False
    finally:
        cao.release_lock()
    assert cao.acquire_lock() is True  # libéré : de nouveau disponible
    cao.release_lock()


def test_main_exits_when_locked(monkeypatch, tmp_path):
    monkeypatch.setattr(cao, "LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(cao, "setup_logging", lambda: None)
    called = []
    monkeypatch.setattr(cao, "STEPS", (("S", lambda d: called.append(1) or "ok"),))
    assert cao.acquire_lock()
    try:
        cao.main()
    finally:
        cao.release_lock()
    assert called == []


# --- 3. Telegram 400 : repli texte brut, puis abandon + alerte admin ---

def test_telegram_400_falls_back_to_plain_text(tg):
    payloads, answers = tg
    answers += [Resp(400, {"ok": False, "description": "can't parse entities"}), Resp(200, {"ok": True})]
    msg = '<b>Poste</b> <a href="https://x.example/1">Consulter</a>'
    assert nt.send_telegram_message(msg, with_letter_button=True, apply_url="https://x.example/apply") is True
    assert "parse_mode" in payloads[0] and "reply_markup" in payloads[0]
    assert "parse_mode" not in payloads[1] and "reply_markup" not in payloads[1]
    assert payloads[1]["text"] == "Poste Consulter https://x.example/1"


def test_telegram_400_twice_offer_retried_no_admin_message(tg):
    payloads, answers = tg
    answers += [Resp(400, {"ok": False, "description": "bad"}), Resp(400, {"ok": False, "description": "bad"}),
                Resp(200, {"ok": True})]
    assert nt.send_telegram_message("<b>x</b>") is False  # non consommé : l'offre sera retentée, jamais perdue
    assert len(payloads) == 2 and not any("rejeté" in p["text"] for p in payloads)  # aucun message technique


def test_telegram_admin_muted_by_default(tg, monkeypatch):
    payloads, answers = tg
    posts = []
    monkeypatch.setattr(nt.requests, "post", lambda *a, **k: posts.append(1))
    assert nt.ADMIN_TELEGRAM is False
    assert nt.send_telegram_message("connexion perdue", admin=True) is True
    assert posts == [] and payloads == []


def test_telegram_admin_400_no_recursion(tg, monkeypatch):
    monkeypatch.setattr(nt, "ADMIN_TELEGRAM", True)
    payloads, answers = tg
    answers += [Resp(400, {"ok": False}), Resp(400, {"ok": False})]
    assert nt.send_telegram_message("x", admin=True) is False
    assert len(payloads) == 2


# --- 4. nouvel essai sur ReadTimeout ---

def test_telegram_retries_on_read_timeout(tg):
    payloads, answers = tg
    answers += [requests.ReadTimeout("lent"), Resp(200, {"ok": True})]
    assert nt.send_telegram_message("x") is True and len(payloads) == 2


# --- 5. save_known après chaque envoi réussi ---

def test_save_known_after_each_send(sent, monkeypatch):
    snaps = []
    monkeypatch.setattr(bs, "save_known", lambda known: snaps.append(len(known["S"])))
    jobs = lambda ids: [{"id": i, "title": f"Intern {i}", "url": f"https://x/{i}"} for i in ids]  # noqa: E731
    known = {"S": ["a", "b"]}
    assert bs.process_bank(known, "S", lambda: jobs([1, 2, 3])) == 3
    assert snaps == [3, 4, 5] and len(sent) == 3


# --- 6. oracle_probe : l'état n'avance qu'après envoi réussi, jamais au-delà d'une erreur réseau ---

def _probe(monkeypatch, detail_by_id, send_ok):
    job = {"Title": "Finance Intern", "PrimaryLocation": "Luxembourg", "PrimaryLocationCountry": "LU"}
    monkeypatch.setattr(op, "public_max", lambda s, h, si: 100)
    monkeypatch.setattr(op, "detail", lambda s, h, si, jid: job if detail_by_id.get(jid) == "job"
                        else op.ERR if detail_by_id.get(jid) == "err" else None)
    monkeypatch.setattr(op, "send_telegram_message", lambda *a, **k: send_ok)
    state = {}
    op.probe_host(None, state, {}, "Edmond de Rothschild", "h.example", "CX")
    return state


def test_oracle_state_not_advanced_when_send_fails(monkeypatch):
    assert _probe(monkeypatch, {101: "job"}, send_ok=False) == {}
    assert _probe(monkeypatch, {101: "job"}, send_ok=True) == {"h.example": 101}


def test_oracle_state_stops_before_network_error(monkeypatch):
    assert _probe(monkeypatch, {101: "job", 102: "err", 103: "job"}, send_ok=True) == {"h.example": 101}
    assert _probe(monkeypatch, {101: "err", 102: "job"}, send_ok=True) == {}


# --- 7. Schroders ---

def test_schroders_raises_when_list_down_and_no_scan(monkeypatch):
    monkeypatch.setattr(ss, "load_known", lambda: {"1"})
    monkeypatch.setattr(ss, "full_scan_due", lambda: False)

    def down():
        raise requests.ConnectionError("liste HS")
    monkeypatch.setattr(ss, "fetch_public_list", down)
    with pytest.raises(RuntimeError, match="liste publique"):
        ss.main()


def test_schroders_error_ids_kept_then_rescanned(sent, monkeypatch):
    bad = {7, 9}
    monkeypatch.setattr(ss, "fetch_single_id", lambda s, j: (None, j in bad))
    errs = []
    assert ss.scan_range(0, 99, max_workers=2, error_ids=errs) == [] and sorted(errs) == [7, 9]
    ss.mark_full_scan(True, retry_ids=errs)
    assert ss.load_retry_ids() == [7, 9]
    # passage suivant (scan non dû) : l'id 7 répond, 9 reste en erreur ; l'offre trouvée est alertée
    job = {"Id": "7", "Title": "Intern", "PrimaryLocation": "Luxembourg", "PrimaryLocationCountry": "LU"}
    monkeypatch.setattr(ss, "fetch_single_id", lambda s, j: (job, False) if j == 7 else (None, True))
    monkeypatch.setattr(ss, "fetch_public_list", lambda: ([], 0))
    monkeypatch.setattr(ss, "full_scan_due", lambda: False)
    monkeypatch.setattr(ss, "load_known", lambda: {"1"})
    monkeypatch.setattr(ss, "save_known", lambda added: None)
    monkeypatch.setattr(ss.time, "sleep", lambda s: None)
    ss.main()
    assert len(sent) == 1 and ss.load_retry_ids() == [9]
    assert json.load(open(ss.SCAN_STATE_FILE))["last_full_scan"]  # le reste de l'état est conservé


# --- 8. regex ---

@pytest.mark.parametrize("title,ok", [
    ("Traineeship Finance", True), ("Finance Traineeships 2027", True), ("Trainee Analyst", True),
    ("Stagiair Finance", True), ("Stagiaire Risque", True), ("Responsable vie scolaire", False),
])
def test_internship_regex(title, ok):
    assert bool(bs.INTERNSHIP_REGEX.search(title)) is ok


def test_graduate_programme_exclusion_needs_no_explicit_stage():
    assert bs.not_internship("Graduate Programme Analyst") is True
    assert bs.not_internship("Graduate Programme Intern") is False
    assert bs.not_internship("Graduate Programme Intern CDI") is True  # autre motif d'exclusion
    assert bs.not_internship("Working Student Intern") is True  # inchangé


# --- 9. plafond du hold ---

def test_hold_capped_then_normal_cards(sent):
    jobs = lambda ids: lambda: [{"id": i, "title": f"Internship {i}", "url": f"https://x/{i}"} for i in ids]  # noqa: E731
    known = {}
    assert bs.process_bank(known, "S", jobs(range(10))) == 0  # init
    for start in (100, 200, 300):  # 3 lots différents : retenus
        assert bs.process_bank(known, "S", jobs(range(start, start + 20))) == 0
    assert len(known["S"]) == 10 and len(sent) == 1  # une seule alerte « suspecte »
    assert bs.process_bank(known, "S", jobs(range(400, 420))) == 20  # 4e passage : cartes normales
    assert len(known["S"]) == 30 and len(sent) == 21 and "NOUVELLE OFFRE DE STAGE" in sent[1]
    assert "hold" not in nt.load_health()["_rafale"]["S"]
