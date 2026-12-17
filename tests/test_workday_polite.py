"""Limiteur Workday de http_util, robots 429, Ferrero (filtre serveur), BNY (offre hors LU tolérée). Aucun réseau."""
import json
import threading
import time

import pytest
import requests

import banks_scanner
import http_util as hu


class _R:
    def __init__(self, code=200, headers=None, text="ok"):
        self.status_code, self.headers, self.text, self.url, self.history = code, headers or {}, text, "u", []


@pytest.fixture
def clock(monkeypatch):
    """Horloge virtuelle : _sleep avance le temps sans attendre."""
    t = [1000.0]
    sleeps = []
    monkeypatch.setattr(hu.time, "monotonic", lambda: t[0])
    monkeypatch.setattr(hu, "_sleep", lambda s: (sleeps.append(s), t.__setitem__(0, t[0] + s)))
    monkeypatch.setattr(hu, "_wd_last", 0.0)
    return t, sleeps


def test_workday_hosts():
    assert hu.is_workday_host("wellington.wd5.myworkdayjobs.com")
    assert hu.is_workday_host("wd3.myworkdaysite.com")
    assert not hu.is_workday_host("example.com") and not hu.is_workday_host("myworkdayjobs.com.evil.org")


def test_interval_between_requests(clock):
    t, sleeps = clock
    times = []
    for _ in range(3):
        hu._wd_send(lambda: (times.append(t[0]), _R())[1])
    assert times[1] - times[0] >= hu.WD_INTERVAL and times[2] - times[1] >= hu.WD_INTERVAL


def test_serialized_across_threads(monkeypatch):
    monkeypatch.setattr(hu, "WD_INTERVAL", 0.0)
    monkeypatch.setattr(hu, "_wd_last", 0.0)
    state = {"in": 0, "max": 0}
    guard = threading.Lock()

    def send():
        with guard:
            state["in"] += 1
            state["max"] = max(state["max"], state["in"])
        time.sleep(0.02)
        with guard:
            state["in"] -= 1
        return _R()

    ths = [threading.Thread(target=hu._wd_send, args=(send,)) for _ in range(8)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    assert state["max"] == 1


@pytest.fixture(autouse=True)
def _rearm():
    hu.reset_workday_cooling()
    yield
    hu.reset_workday_cooling()


def test_429_no_sleep_no_retry_and_cools(clock):
    t, sleeps = clock
    calls = []

    def send():
        calls.append(1)
        return _R(429, {"Retry-After": "9"})

    hu._wd_last = t[0]  # intervalle déjà respecté : aucune attente attendue
    t[0] += hu.WD_INTERVAL
    with pytest.raises(hu.WorkdayCooled, match="Workday 429 : reporté au prochain passage"):
        hu._wd_send(send)
    assert len(calls) == 1 and sleeps == []  # ni pause ni retentative


def test_cooled_short_circuits_next_workday_requests(clock):
    with pytest.raises(hu.WorkdayCooled):
        hu._wd_send(lambda: _R(429))
    with pytest.raises(hu.WorkdayCooled):
        hu._wd_send(lambda: pytest.fail("requête Workday envoyée alors que refroidi"))
    hu.reset_workday_cooling()
    assert hu._wd_send(lambda: _R(200)).status_code == 200


def test_interval_kept_between_requests_after_ok(clock):
    t, sleeps = clock
    hu._wd_send(lambda: _R(200))
    hu._wd_send(lambda: _R(200))
    assert any(abs(x - hu.WD_INTERVAL) < 1e-6 for x in sleeps)


def test_cadence_one_pass_in_two():
    from datetime import datetime
    from sources import wellington, ferrero
    todo = [("W", wellington.fetch_wellington), ("F", ferrero.fetch_ferrero)]
    assert [hu.workday_due(datetime(2026, 12, 10, 9, m)) for m in (0, 15, 30, 45)] == [True, False, True, False]
    assert sorted(b for b, _ in hu.start_pass(todo, datetime(2026, 12, 10, 9, 0))) == ["F", "W"]
    assert [b for b, _ in hu.start_pass(todo, datetime(2026, 12, 10, 9, 15))] == ["F"]


def test_workday_order_rotates_every_source_first_once(monkeypatch):
    from datetime import datetime, timedelta
    fs = {n: (lambda: []) for n in "ABCD"}
    todo = [(n, f) for n, f in fs.items()] + [("OTHER", lambda: [])]
    monkeypatch.setattr(hu, "source_uses_workday", lambda f: any(f is g for g in fs.values()))
    t0, firsts = datetime(2026, 12, 10, 9, 0), set()
    for i in range(4):  # 4 passages Workday successifs (:00, :30, :00, :30)
        out = [b for b, _ in hu.start_pass(todo, t0 + timedelta(minutes=30 * i))]
        assert out[0] == "OTHER" and sorted(out[1:]) == list("ABCD")
        firsts.add(out[1])
    assert firsts == set("ABCD")


def _scan(monkeypatch, tmp_path, due, workday_fetch, other_fetch=None):
    """banks_scanner.main sur 2 fausses sources (une Workday, une non) ; enregistre record_health. Aucun réseau."""
    from datetime import datetime
    health = []
    monkeypatch.setattr(banks_scanner, "SOURCES", {"WD": workday_fetch, "OTHER": other_fetch or (lambda: [])})
    monkeypatch.setattr(hu, "source_uses_workday", lambda f: f is workday_fetch)
    monkeypatch.setattr(hu, "workday_due", lambda now=None: due)
    monkeypatch.setattr(banks_scanner, "check_disk_space", lambda: None)
    monkeypatch.setattr(banks_scanner, "load_known", lambda: {})
    monkeypatch.setattr(banks_scanner, "load_disabled", lambda: set())
    monkeypatch.setattr(banks_scanner, "_persist", lambda known: True)
    monkeypatch.setattr(banks_scanner, "process_bank", lambda *a, **k: 0)
    monkeypatch.setattr(banks_scanner, "record_raw_count", lambda *a, **k: None)
    monkeypatch.setattr(banks_scanner, "migrate_scope", lambda *a, **k: None)
    monkeypatch.setattr(banks_scanner.dedup, "Seen", lambda *a, **k: type("D", (), {
        "observe": lambda *a, **k: None, "save": lambda self: None})())
    monkeypatch.setattr(banks_scanner, "record_health", lambda bank, error=None: health.append((bank, error)))
    banks_scanner.main()
    return health


def test_scan_skipped_workday_not_called_and_health_untouched(monkeypatch, tmp_path):
    calls = []
    health = _scan(monkeypatch, tmp_path, False, lambda: calls.append(1) or [])
    assert calls == [] and [b for b, _ in health] == ["OTHER"]  # Workday : aucune entrée de santé


def test_scan_cooled_workday_no_health_failure(monkeypatch, tmp_path):
    def wd():
        raise hu.WorkdayCooled(hu.WorkdayCooled.MSG)

    def wd_wrapped():
        try:
            raise hu.WorkdayCooled(hu.WorkdayCooled.MSG)
        except hu.WorkdayCooled as e:
            raise RuntimeError("source KO") from e

    for f in (wd, wd_wrapped):
        health = _scan(monkeypatch, tmp_path, True, f)
        assert [b for b, _ in health] == ["OTHER"] and all(err is None for _, err in health)


def test_scan_real_error_still_recorded(monkeypatch, tmp_path):
    def wd():
        raise ValueError("boom")

    health = _scan(monkeypatch, tmp_path, True, wd)
    assert any(b == "WD" and isinstance(err, ValueError) for b, err in health)


def test_non_workday_untouched(monkeypatch):
    monkeypatch.setattr(hu, "_orig", lambda self, m, u, *a, **k: _R(200))
    monkeypatch.setattr(hu, "_wd_send", lambda f: pytest.fail("limiteur Workday pour un autre site"))
    monkeypatch.setattr(hu, "_robots_rules", lambda *a: None)
    assert hu._polite_request(requests.Session(), "GET", "https://example.com/x").status_code == 200


def test_workday_request_goes_through_limiter(monkeypatch):
    seen = []
    monkeypatch.setattr(hu, "_orig", lambda self, m, u, *a, **k: _R(200))
    monkeypatch.setattr(hu, "_wd_send", lambda f: (seen.append(1), f())[1])
    monkeypatch.setattr(hu, "_robots_rules", lambda *a: None)
    hu._polite_request(requests.Session(), "POST", "https://x.wd3.myworkdayjobs.com/wday/cxs/x/y/jobs")
    assert seen == [1]


@pytest.mark.parametrize("code", [429, 503])
def test_robots_429_is_not_a_ban(monkeypatch, code):
    """429/5xx sur robots.txt : on s'abstient (RuntimeError « indisponible »), rien n'est mis en cache comme « tout autorisé »."""
    monkeypatch.setattr(hu, "_cache_file", None)
    monkeypatch.setattr(hu, "_orig", lambda *a, **k: _R(code))
    monkeypatch.setattr(hu, "_sleep", lambda s: None)
    hu._robots.pop("https://t.wd3.myworkdayjobs.com", None)
    with pytest.raises(hu.WorkdayCooled if code == 429 else RuntimeError, match="reporté" if code == 429 else "indisponible"):
        hu._robots_rules(requests.Session(), "https://t.wd3.myworkdayjobs.com", "ua")
    assert "https://t.wd3.myworkdayjobs.com" not in hu._robots


def test_robots_429_reuses_recent_stale_rules(monkeypatch, tmp_path):
    f = tmp_path / "rc.json"
    f.write_text(json.dumps({"https://s.example": {"ts": time.time() - 2 * 86400, "rules": [[False, "/z"]]}}), encoding="utf-8")
    monkeypatch.setattr(hu, "_cache_file", str(f))
    monkeypatch.setattr(hu, "_orig", lambda *a, **k: _R(429))
    hu._robots.pop("https://s.example", None)
    assert hu._robots_rules(requests.Session(), "https://s.example", "ua") == [[False, "/z"]]


def test_workday_sources_use_dedicated_pool():
    from sources import wellington, ferrero
    assert hu.source_uses_workday(wellington.fetch_wellington)
    assert not hu.source_uses_workday(ferrero.fetch_ferrero)


# --- BNY ---------------------------------------------------------------------

def _bny(monkeypatch, reqs):
    from sources import bny
    total = len(reqs)

    def http_get(url, accept):
        if url.endswith("robots.txt"):
            return 404, "text/plain", b""
        if "keyword=France" in url:
            raise RuntimeError("France HS")
        if "keyword=Luxembourg" in url:
            return 200, "application/json", json.dumps({"items": [{"TotalJobsCount": total, "locationsFacet": {"items": [{"Name": "Luxembourg", "Id": 5}]}}]}).encode()
        return 200, "application/json", json.dumps({"items": [{"TotalJobsCount": total, "requisitionList": {"items": reqs}}]}).encode()

    monkeypatch.setattr(bny, "_http_get", http_get)
    monkeypatch.setattr(bny.time, "sleep", lambda s: None)
    return bny


def _req(i, loc="Luxembourg, Luxembourg", cc="LU", title="Finance Intern"):
    return {"Id": str(i), "Title": title, "PrimaryLocation": loc, "PrimaryLocationCountry": cc}


def test_bny_ignores_single_misclassified_offer(monkeypatch, caplog):
    bny = _bny(monkeypatch, [_req(1), _req(2), _req(83816, "Bruxelles, Belgique", "BE"), _req(3)])
    with caplog.at_level("WARNING"):
        assert [o["id"] for o in bny.fetch_bny()] == ["1", "2", "3"]
    assert "83816" in caplog.text


def test_bny_majority_foreign_raises(monkeypatch):
    reqs = [_req(i) for i in (1, 2, 3)] + [_req(i, "Paris", "FR") for i in (4, 5, 6, 7, 8)]
    bny = _bny(monkeypatch, reqs)  # 5 hors LU sur 8
    with pytest.raises(RuntimeError, match="facette cassee"):
        bny.fetch_bny()


def test_bny_single_misclassified_offer_of_one_is_not_a_broken_facet(monkeypatch):
    bny = _bny(monkeypatch, [_req(83816, "Bruxelles, Belgique", "BE")])  # foreign=1, offset=1
    assert bny.fetch_bny() == []


# --- Détection Workday par module --------------------------------------------

WORKDAY_MODULES = {
    "apex", "apollo", "ardian", "arendt", "ats_workday", "ayvens", "aztec", "blackstone", "brookfield", "capitalgroup",
    "deutschebank", "fidelity", "forvismazars", "invesco", "juliusbaer", "linklaters", "lombardodier", "mandg",
    "neubergerberman", "northerntrust", "prestige_workday", "pwc", "rothschildco", "ssc", "statestreet", "tarkett", "w2a_workday", "w3e_workday", "wellington",
    "neubergerberman", "northerntrust", "pwc", "rothschildco", "ssc", "statestreet", "tarkett", "w2a_workday", "w3a_workday", "wellington",
}


def test_workday_classification_of_all_source_modules():
    import glob
    import importlib
    import os
    found = set()
    for f in glob.glob(os.path.join(os.path.dirname(hu.__file__), "sources", "*.py")):
        name = os.path.basename(f)[:-3]
        if name.startswith("_"):
            continue
        mod = importlib.import_module(f"sources.{name}")
        fn = next(v for k, v in vars(mod).items() if k.startswith("fetch_") and callable(v) and v.__module__ == mod.__name__)
        if hu.source_uses_workday(fn):
            found.add(name)
    assert found == WORKDAY_MODULES
    assert "franklintempleton" not in found


def test_workday_detection_ignores_comments_and_docstrings():
    nl = chr(10)
    assert not hu._code_mentions_workday(nl.join(['"""x.myworkdayjobs.com"""', "# a.myworkdayjobs.com", "X = 1"]))
    assert not hu._code_mentions_workday(nl.join(["def f():", '    """doc myworkday"""', "    return 1"]))
    assert hu._code_mentions_workday('H = "a.wd3.myworkdayjobs.com"')
    assert hu._code_mentions_workday('H = f"https://{t}.wd3.myworkdayjobs.com"')
