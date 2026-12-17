"""Tests rapides du cœur (sans réseau) : santé, état corrompu, retry, Telegram 429, token, budget, filtres."""
import contextlib
import json
import logging
import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import notify_telegram as nt  # noqa: E402
import banks_scanner as bs  # noqa: E402
import check_all_offers as cao  # noqa: E402
import schroders_internships_scanner as ss  # noqa: E402
import http_util as hu  # noqa: E402

TOKEN = "123456789:AAH-fake_token_for_tests_0123456789abc"


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    """Aucun envoi réel, aucun fichier d'état réel."""
    monkeypatch.setattr(nt, "CONFIG_PATH", str(tmp_path / "absent.json"))
    monkeypatch.setattr(nt, "HEALTH_FILE", str(tmp_path / "source_health.json"))
    monkeypatch.setattr(nt, "DETAIL_CACHE_FILE", str(tmp_path / "detail_cache.json"))
    monkeypatch.setattr(bs, "KNOWN_FILE", str(tmp_path / "banks_known.json"))
    monkeypatch.setattr(ss, "KNOWN_FILE", str(tmp_path / "schroders_known_internships.json"))
    monkeypatch.setattr(nt, "DISABLED_FILE", str(tmp_path / "sources_disabled.json"))
    monkeypatch.setattr(requests.Session, "request", requests.Session.request)  # restauré après install()
    monkeypatch.setattr(hu, "_robots", {})
    hu.counts.clear()

    def no_network(*a, **k):
        raise AssertionError("réseau interdit dans les tests")
    monkeypatch.setattr(requests, "get", no_network)
    monkeypatch.setattr(requests, "post", no_network)


@pytest.fixture
def sent(monkeypatch):
    msgs = []

    def fake(msg, *a, **k):
        msgs.append(msg)
        return True
    for mod in (nt, bs, cao, ss):
        monkeypatch.setattr(mod, "send_telegram_message", fake)
    return msgs


class Resp:
    def __init__(self, code, body):
        self.status_code, self._body = code, body
        self.text = json.dumps(body)

    def json(self):
        return self._body


# --- santé des sources ---

def test_health_three_failures_one_alert_then_recovery(sent):
    for _ in range(5):
        nt.record_health("Banque X", requests.Timeout("lent"))
    assert len(sent) == 1 and "Source Banque X en panne depuis" in sent[0] and "Timeout" in sent[0]
    h = nt.load_health()["Banque X"]
    assert h["fails"] == 5 and h["alerted"] is True
    nt.record_health("Banque X")
    nt.record_health("Banque X")
    assert len(sent) == 2 and "Banque X rétablie" in sent[1]
    assert nt.load_health()["Banque X"] == {"fails": 0, "since": None, "alerted": False}


def test_health_two_failures_no_alert(sent):
    nt.record_health("Y", ValueError("x"))
    nt.record_health("Y", ValueError("x"))
    nt.record_health("Y")
    assert sent == []


def test_heartbeat_once_per_day(sent):
    today = cao.datetime.now().strftime("%Y-%m-%d")
    nt.save_health({"A": {"fails": 0, "since": None, "alerted": False},
                    "B": {"fails": 4, "since": "01/01/2026 10:00", "alerted": True},
                    "_seen": {"A": today, "B": today}})
    cao.daily_heartbeat()
    cao.daily_heartbeat()
    assert sent == ["🤖 Bot actif : 1 sources OK, 1 en panne (B)\n⏳ En panne depuis plus de 24 h : B (depuis 01/01/2026 10:00)"]


# --- fichiers d'état corrompus ---

def test_corrupt_known_quarantined_and_silent_reinit(sent, tmp_path):
    open(bs.KNOWN_FILE, "w", encoding="utf-8").write('{"BIL": ["1", ')  # coupure de courant
    known = bs.load_known()
    assert known == {}
    assert len(list(tmp_path.glob("banks_known.json.corrupt-*"))) == 1
    assert len(sent) == 1 and "illisible" in sent[0]
    jobs = [{"id": i, "title": "Internship", "url": "u"} for i in range(30)]
    assert bs.process_bank(known, "BIL", lambda: jobs) == 0  # ré-init sans alerter le stock
    assert len(sent) == 1 and len(known["BIL"]) == 30


def test_empty_schroders_and_health_files(sent, tmp_path):
    open(ss.KNOWN_FILE, "w").close()
    assert ss.load_known() is None  # = 1er passage : init silencieuse
    open(nt.HEALTH_FILE, "w").write("[]")
    nt.record_health("Z")
    assert len(sent) == 2
    assert len(list(tmp_path.glob("*.corrupt-*"))) == 2
    h = nt.load_health()
    h.pop("_seen")
    assert h == {"Z": {"fails": 0, "since": None, "alerted": False}}


def test_atomic_write_retries_permission_error(monkeypatch, tmp_path):
    calls, real = [], os.replace
    monkeypatch.setattr(nt.time, "sleep", lambda s: None)

    def flaky(a, b):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("verrou OneDrive")
        real(a, b)
    monkeypatch.setattr(nt.os, "replace", flaky)
    p = str(tmp_path / "f.json")
    nt.atomic_write(p, "{}")
    assert open(p).read() == "{}" and len(calls) == 3


# --- retry réseau des sources ---

def _http_error(code):
    r = requests.Response()
    r.status_code = code
    return requests.HTTPError(response=r)


@pytest.mark.parametrize("exc,retried", [
    (requests.ConnectionError("x"), True), (requests.Timeout("x"), True),
    (_http_error(503), True), (_http_error(429), True),
    (_http_error(404), False), (KeyError("items"), False), (RuntimeError("0 lieu"), False),
])
def test_fetch_retry_only_on_network(monkeypatch, exc, retried):
    monkeypatch.setattr(bs.time, "sleep", lambda s: None)
    calls = []

    def fetch():
        calls.append(1)
        if len(calls) == 1:
            raise exc
        return ["ok"]
    if retried:
        assert bs.fetch_with_retry("B", fetch) == ["ok"] and len(calls) == 2
    else:
        with pytest.raises(type(exc)):
            bs.fetch_with_retry("B", fetch)
        assert len(calls) == 1


def test_wrapped_network_error_is_retried():
    """Les sources font raise RuntimeError(...) from exc : le retry doit suivre la chaîne."""
    try:
        try:
            raise requests.ConnectTimeout("lent")
        except requests.RequestException as e:
            raise RuntimeError("X: robots.txt injoignable") from e
    except RuntimeError as wrapped:
        assert bs.is_network_error(wrapped)
    try:
        try:
            raise _http_error(404)
        except requests.RequestException as e:
            raise RuntimeError("X: page illisible") from e
    except RuntimeError as wrapped:
        assert not bs.is_network_error(wrapped)


# --- notify_telegram ---

@pytest.fixture
def tg(tmp_path, monkeypatch):
    cfg = tmp_path / "telegram.json"
    cfg.write_text(json.dumps({"bot_token": TOKEN, "chat_id": "42"}), encoding="utf-8")
    monkeypatch.setattr(nt, "CONFIG_PATH", str(cfg))
    sleeps = []
    monkeypatch.setattr(nt.time, "sleep", sleeps.append)
    return sleeps


def test_telegram_429_waits_retry_after_then_retries(tg, monkeypatch):
    answers = [Resp(429, {"ok": False, "description": "Too Many Requests", "parameters": {"retry_after": 7}}),
               Resp(200, {"ok": True})]
    monkeypatch.setattr(nt.requests, "post", lambda *a, **k: answers.pop(0))
    assert nt.send_telegram_message("x") is True and tg == [7]


def test_telegram_429_capped_and_final_failure(tg, monkeypatch):
    big = Resp(429, {"ok": False, "parameters": {"retry_after": 900}})
    monkeypatch.setattr(nt.requests, "post", lambda *a, **k: big)
    assert nt.send_telegram_message("x") is False and tg == [60, 60, 60]  # 4 essais, pause plafonnée à 60 s


def test_telegram_5xx_one_retry(tg, monkeypatch):
    answers = [Resp(502, {"ok": False}), Resp(200, {"ok": True})]
    monkeypatch.setattr(nt.requests, "post", lambda *a, **k: answers.pop(0))
    assert nt.send_telegram_message("x") is True and tg == [3]


def test_token_never_logged(tg, monkeypatch, caplog, tmp_path):
    def boom(url, **k):
        raise requests.ConnectionError(f"HTTPSConnectionPool(host='api.telegram.org'): Max retries ({url})")
    monkeypatch.setattr(nt.requests, "post", boom)
    caplog.set_level(logging.DEBUG)
    assert nt.send_telegram_message("x") is False
    assert tg == [3, 10, 20] and "injoignable" in caplog.text and TOKEN not in caplog.text
    # filet de sécurité du fichier scan.log : même un message tiers est masqué
    monkeypatch.setattr(cao, "LOG_DIR", str(tmp_path / "logs"))
    root = logging.getLogger()
    old = list(root.handlers)
    try:
        cao.setup_logging()
        logging.getLogger("tiers").error("url https://api.telegram.org/bot%s/sendMessage", TOKEN)
        for h in root.handlers:
            h.flush()
    finally:
        for h in root.handlers[:]:
            if h not in old:
                root.removeHandler(h)
                h.close()
    text = (tmp_path / "logs" / "scan.log").read_text(encoding="utf-8")
    assert "sendMessage" in text and TOKEN not in text


# --- budget de temps ---

def test_banks_deadline_stops_new_sources(sent, monkeypatch):
    clock = [0.0]
    called = []

    def src(name, advance):
        def f():
            called.append(name)
            clock[0] += advance
            return []
        return f
    monkeypatch.setattr(bs.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(bs, "WORKERS", 1)  # séquentiel : l'ordre est déterministe
    monkeypatch.setattr(bs, "SOURCES", {"A": src("A", 800), "B": src("B", 0), "C": src("C", 0)})
    bs.main(deadline=720)
    assert called == ["A"]


def test_banks_parallel_fetch_isolates_errors(sent, monkeypatch):
    health = []
    monkeypatch.setattr(bs, "record_health", lambda name, err=None: health.append((name, err is None)))
    monkeypatch.setattr(bs, "load_known", lambda: {"OK": [], "KO": []})
    monkeypatch.setattr(bs, "save_known", lambda known: None)
    monkeypatch.setattr(bs, "_watch", lambda *a: None)

    def ko():
        raise RuntimeError("structure changée")

    job = {"id": "1", "title": "Intern Finance", "location": "Luxembourg", "url": "https://x.example/1"}
    monkeypatch.setattr(bs, "SOURCES", {"KO": ko, "OK": lambda: [job]})
    bs.main()
    assert sorted(health) == [("KO", False), ("OK", True)]  # une source cassée n'empêche pas les autres
    assert len(sent) == 1


def test_check_all_offers_budget(sent, monkeypatch, tmp_path):
    clock = [0.0]
    called = []

    def step(name, advance):
        def f(deadline):
            called.append(name)
            clock[0] += advance
            return "ok"
        return f
    monkeypatch.setattr(cao, "LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(cao.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(cao, "STEPS", (("S1", step("S1", 100)), ("S2", step("S2", 700)), ("S3", step("S3", 0))))
    root = logging.getLogger()
    old = list(root.handlers)
    try:
        cao.main()
    finally:
        for h in root.handlers[:]:
            if h not in old:
                root.removeHandler(h)
                h.close()
    assert called == ["S1", "S2"]
    assert "étape S3 sautée" in (tmp_path / "logs" / "scan.log").read_text(encoding="utf-8")


def test_schroders_scan_capped_by_budget(monkeypatch):
    monkeypatch.setattr(ss, "fetch_single_id", lambda s, j: (None, False))
    with pytest.raises(RuntimeError, match="budget"):
        ss.scan_range(0, 100, max_workers=2, budget=-1)
    assert ss.scan_range(0, 100, max_workers=2) == []


# --- filtres et contrôles des sources internes ---

@pytest.mark.parametrize("title,ok", [
    ("Praktikant (m/w/d) Audit", True), ("Deutschsprachige Audit-Praktikanten (m/w/d)", True),
    ("Praktikum Risk", True), ("Praktika 2027", True), ("Internship Finance", True),
    ("Internal Auditor", False), ("International Tax Manager", False), ("Praktisch Manager", False),
])
def test_internship_regex(title, ok):
    assert bool(bs.INTERNSHIP_REGEX.search(title)) is ok


def test_oracle_ce_requires_keys_and_full_count(monkeypatch):
    pages = [Resp(200, {"items": [{"TotalJobsCount": 3, "requisitionList": [
        {"Id": "1", "Title": "Intern"}, {"Id": "2", "Title": "Stage"}]}]})]
    pages[0].raise_for_status = lambda: None
    monkeypatch.setattr(bs.requests, "get", lambda *a, **k: pages[0])
    with pytest.raises(RuntimeError, match="2 offres lues sur 3"):
        bs.fetch_oracle_ce("h", "s", "f")
    pages[0]._body = {"items": [{"requisitionList": []}]}
    with pytest.raises(RuntimeError, match="TotalJobsCount"):
        bs.fetch_oracle_ce("h", "s", "f")


# --- cache des fiches détail (config/detail_cache.json) ---

def test_detail_cache_purge_canary_and_ts(monkeypatch):
    monkeypatch.setattr(nt.random, "choice", lambda keys: keys[0])  # canari déterministe
    nt.save_detail_cache("S", {"a": {"lu": True}, "b": {"lu": False}, "c": {"lu": True}})
    data = json.load(open(nt.DETAIL_CACHE_FILE, encoding="utf-8"))
    assert all(e["ts"] for e in data["S"].values())
    c = nt.detail_cache("S", ["b", "c", "d"])  # "a" purgée (absente de la liste), "b" = canari ré-ouvert
    assert set(c) == {"c"}
    nt.save_detail_cache("T", {"x": {}})
    assert set(json.load(open(nt.DETAIL_CACHE_FILE, encoding="utf-8"))) == {"S", "T"}  # autres sources gardées


def test_detail_cache_corrupt_is_quarantined(sent, tmp_path):
    with open(nt.DETAIL_CACHE_FILE, "w", encoding="utf-8") as f:
        f.write('{"S": [1, 2')
    assert nt.detail_cache("S", ["a"]) == {}
    assert any(p.name.startswith("detail_cache.json.corrupt-") for p in tmp_path.iterdir())


class _Page:
    def __init__(self, text):
        self.text, self.content = text, text.encode()


def _fake_ey(monkeypatch, pages):
    from sources import ey
    calls = []
    sitemap = "<urlset>" + "".join(
        f"<url><loc>https://careers.ey.com/ey/job/Luxembourg-Job-{i}/{i}/</loc></url>" for i in pages) + "</urlset>"

    def get(url):
        calls.append(url)
        if url == ey.SITEMAP_URL:
            return _Page(sitemap)
        page = pages[url.rstrip("/").rsplit("/", 1)[-1]]
        if isinstance(page, Exception):
            raise page
        return _Page(page)
    monkeypatch.setattr(ey, "_get", get)
    monkeypatch.setattr(ey.time, "sleep", lambda s: None)
    return ey, calls


def _ey_page(title, addr="Luxembourg"):
    return f'<span itemprop="title">{title}</span><meta itemprop="streetAddress" content="{addr}"/>'


def test_ey_same_result_with_cache_and_few_requests(monkeypatch):
    pages = {str(i): _ey_page(f"Audit Intern {i}" if i % 2 else f"Senior Manager {i}") for i in range(1, 11)}
    pages["11"] = _ey_page("Tax Intern", addr="Frankfurt, DE")
    ey, calls = _fake_ey(monkeypatch, pages)
    first = ey.fetch_ey()
    assert len(calls) == 12 and len(first) == 5
    calls.clear()
    assert ey.fetch_ey() == first and len(calls) == 2  # sitemap + 1 fiche témoin


def test_ey_cache_still_detects_format_change(monkeypatch):
    pages = {str(i): _ey_page(f"Audit Intern {i}") for i in range(1, 6)}
    ey, _ = _fake_ey(monkeypatch, pages)
    ey.fetch_ey()
    for k in pages:
        pages[k] = "<html>nouveau gabarit</html>"
    with pytest.raises(RuntimeError, match="toutes les fiches EY"):
        ey.fetch_ey()  # fiche témoin illisible (HTTP 200) -> la source lève malgré le cache


def test_ey_one_new_404_with_cache_does_not_raise(monkeypatch):
    pages = {str(i): _ey_page(f"Audit Intern {i}") for i in range(1, 6)}
    ey, _ = _fake_ey(monkeypatch, pages)
    first = ey.fetch_ey()
    monkeypatch.setattr(nt.random, "choice", lambda keys: keys[0])
    pages["1"] = RuntimeError("HTTP 404 sur fiche")  # le canari (fiche 1) disparaît entre sitemap et lecture
    pages["6"] = RuntimeError("HTTP 404 sur fiche")  # nouvelle fiche pas encore en ligne
    assert ey.fetch_ey() == first[1:]


# --- garde-fous : lever seulement si la STRUCTURE est cassée, jamais si 0 offre au Luxembourg ---

def _lh_posting(i, city):
    from sources import langhamhall as lh
    return {"id": i, "title": "Fund Accountant", "url": lh.PUBLIC_PREFIX + str(i),
            "location": {"name": city} if city is not None else {}}


def test_langhamhall_zero_lu_is_legit_but_no_location_raises(monkeypatch):
    from sources import langhamhall as lh
    monkeypatch.setattr(lh, "_get_postings", lambda: [_lh_posting(1, "London"), _lh_posting(2, "Jersey")])
    monkeypatch.setattr(lh.sys, "stderr", None)  # pythonw
    assert lh.fetch_langhamhall() == []
    monkeypatch.setattr(lh, "_get_postings", lambda: [_lh_posting(1, ""), _lh_posting(2, "")])
    with pytest.raises(RuntimeError, match="aucun lieu"):
        lh.fetch_langhamhall()


def test_blackrock_one_odd_url_tolerated(monkeypatch):
    from sources import blackrock as br
    ok = "".join(f"<loc>https://careers.blackrock.com/job/london/analyst-{i}/45831/{i}</loc>" for i in range(5))
    odd = "<loc>https://careers.blackrock.com/job/luxembourg/intern/</loc>"
    resp = Resp(200, {})
    resp.text = ok + odd
    monkeypatch.setattr(br.requests, "get", lambda *a, **k: resp)
    assert br.fetch_blackrock() == []
    resp.text = "<loc>https://careers.blackrock.com/job/london/analyst-0/45831/0</loc>" + odd * 6
    with pytest.raises(RuntimeError, match="illisibles"):
        br.fetch_blackrock()


def test_legacy_ids_migrate_silently_then_new_offer_alerts(sent):
    job = {"id": "legal-intern", "title": "Legal Intern", "url": "https://x/a", "legacy_ids": ["785040"]}
    known = {"L": ["784999", "785040"]}
    assert bs.process_bank(known, "L", lambda: [job]) == 0 and sent == []  # ancien id connu : pas d'alerte
    assert "legal-intern" in known["L"]
    assert bs.process_bank(known, "L", lambda: [job]) == 0 and sent == []
    other = {"id": "summer-internship", "title": "Summer Internship", "url": "https://x/b", "legacy_ids": ["785099"]}
    assert bs.process_bank(known, "L", lambda: [job, other]) == 1  # vraie nouvelle offre : alerte


def test_burst_recap_drop_alert_and_kill_switch(sent, monkeypatch):
    def jobs(ids):
        return lambda: [{"id": i, "title": f"Internship {i}", "url": f"https://x/{i}"} for i in ids]
    known, burst, called = {}, jobs(range(100, 120)), []  # 20 ids au nouveau format > max(5, 10/2)
    assert bs.process_bank(known, "S", jobs(range(10))) == 0 and sent == []  # init silencieuse
    assert bs.process_bank(known, "S", burst) == 0 and len(known["S"]) == 10  # rien marqué vu
    assert sent == ["⚠️ Source S suspecte : 20 nouvelles offres d'un coup, alertes retenues"]
    assert bs.process_bank(known, "S", burst) == 1 and len(known["S"]) == 30  # 2e fois : 1 récap
    assert len(sent) == 2 and "20 NOUVELLES OFFRES" in sent[1] and "Internship 119" in sent[1]
    assert bs.process_bank(known, "S", jobs(list(range(100, 120)) + [7001, 7002])) == 2 and len(sent) == 4
    for n in [10] * 6 + [3] * 4 + [10]:  # anti-chute : un message par épisode
        bs.process_bank(known, "D", jobs(range(n)))
    assert len(sent) == 5 and "chute anormale, 3 stage(s)" in sent[4]
    assert nt.load_health()["_rafale"]["D"]["chute"] == 0 and len(nt.load_health()["_rafale"]["D"]["hist"]) == 10
    cfg = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "sources_disabled.json")
    assert json.load(open(cfg, encoding="utf-8")) == []  # kill-switch livré vide
    open(nt.DISABLED_FILE, "w", encoding="utf-8").write('["B"]')
    monkeypatch.setattr(bs, "SOURCES", {n: (lambda n=n: called.append(n) or []) for n in "ABC"})
    bs.main()
    assert called == ["A", "C"]
    open(nt.DISABLED_FILE, "w", encoding="utf-8").write("{oops")
    assert nt.load_disabled() == set()  # fichier invalide : ignoré


@pytest.mark.parametrize("path,ok", [("/", True), ("/private/x", False), ("/private/ok/1", True),  # plus longue
                                     ("/jobs/1", True), ("/a/b.pdf", False), ("/a/b.pdf?x=1", True)])  # égalité
def test_robots_rfc9309(path, ok):
    robots = ("User-agent: *\nDisallow: /private\nAllow: /private/ok\nDisallow: /jobs/\nAllow: /jobs/\n"
              "Disallow: /*.pdf$\n\nUser-agent: OtherBot\nDisallow: /\n")
    assert hu.allowed(hu.parse_robots(robots), path) is ok
    assert hu.allowed(hu.parse_robots("User-agent: *\nDisallow: /\nUser-agent: StageWatch\nAllow: /x"), "/x")


def _fake_http(monkeypatch, code, robots=""):
    seen = []
    def fake(self, method, url, *a, **k):  # noqa: E306
        return seen.append((url, (k.get("headers") or {}).get("User-Agent"))) or type("R", (), {
            "status_code": code if url.endswith("/robots.txt") else 200, "text": robots,
            "history": [], "headers": {}, "url": url})()
    monkeypatch.setattr(requests.Session, "request", fake)
    return hu.install() or seen


def test_polite_layer_ua_robots_counter(monkeypatch, caplog):
    seen, s = _fake_http(monkeypatch, 200, "User-agent: *\nDisallow: /secret"), requests.Session()
    s.get("https://a.lu/jobs", headers={"User-Agent": "Mozilla/5.0 Chrome/120"})
    with pytest.raises(RuntimeError, match="robots.txt interdit https://a.lu/secret"):
        s.get("https://a.lu/secret")
    assert [u for u, _ in seen].count("https://a.lu/robots.txt") == 1 and all(ua == hu.UA for _, ua in seen)
    monkeypatch.setattr(hu, "UA_EXCEPTIONS", {"b.lu"})
    s.get("https://b.lu/x", headers={"User-Agent": "Mozilla/5.0"})
    assert seen[-1] == ("https://b.lu/x", "Mozilla/5.0")
    caplog.set_level(logging.INFO)
    hu.log_counts()
    assert "a.lu=2" in caplog.text and "b.lu=2" in caplog.text and not hu.counts


@pytest.mark.parametrize("code,ok", [(404, True), (403, True), (500, False), (503, False)])
def test_robots_4xx_free_5xx_abstain(monkeypatch, code, ok):
    _fake_http(monkeypatch, code, "User-agent: *\nDisallow: /")
    with (contextlib.nullcontext() if ok else pytest.raises(RuntimeError, match="indisponible")):
        requests.Session().get("https://c.lu/x")


def test_readable_alerts_and_quintet_info(sent, monkeypatch, tmp_path):
    err = RuntimeError("HTTPSConnectionPool(host='h.oraclecloud.com'): Max retries exceeded with url: /hcmRestApi/x"
                       f"?finder=a (https://api.telegram.org/bot{TOKEN}/send) " * 3)
    [nt.record_health("O", err) for _ in range(3)]
    short = nt.short_error(err)
    assert len(short) <= 120 and "http" not in short and "hcmRestApi" not in short and TOKEN not in sent[0]
    assert sent[0].endswith(nt.esc(short))
    monkeypatch.setattr(cao, "CONFIG_DIR", str(tmp_path))
    (tmp_path / "quintet_state.txt").write_text("CLOSED", encoding="utf-8")
    monkeypatch.setattr(cao.requests, "get", lambda *a, **k: Resp(200, "<html>Applications open</html>"))
    cao.check_quintet()
    assert sent[1].startswith("ℹ️ Quintet : la page Graduate &amp; Interns a changé") and len(sent) == 2


def test_admin_chat_routing(tg, monkeypatch, tmp_path):
    monkeypatch.setattr(nt, "ADMIN_TELEGRAM", True)  # routage admin : n'a de sens que si l'envoi technique est activé
    chats = []
    monkeypatch.setattr(nt.requests, "post", lambda u, json, **k: chats.append(json["chat_id"]) or Resp(200, {"ok": True}))
    for cfg in ({}, {"admin_chat_id": "7"}):
        (tmp_path / "telegram.json").write_text(json.dumps({"bot_token": TOKEN, "chat_id": "42", **cfg}), "utf-8")
        nt.send_telegram_message("offre")
        nt.send_telegram_message("santé", admin=True)
    assert chats == ["42", "42", "42", "7"]


# --- filtres de titres (audit de rappel 04/11/2026) ---

def test_title_filters_edge_cases():
    is_stage = lambda t: bool(bs.INTERNSHIP_REGEX.search(t)) and not bs.NOT_INTERNSHIP.search(t)
    for t in ("Summer Analyst Programme 2027 – Luxembourg", "Off-Cycle Internship – Fund Administration",
              "Stagiaires – Risk", "Intern (f/m/d) Compliance", "Internship – Permanent Representation"):
        assert is_stage(t), t
    for t in ("Graduate Trainee Programme", "Senior Internal Auditor", "International Tax Manager",
              "Working Student Finance (m/w/d)", "Alternance – Contrôle de gestion", "Stage – CDI"):
        assert not is_stage(t), t
