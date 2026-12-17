"""Lot 4 (sources B, 2/2) : ey, ferrero, citco, bny, forvismazars. Aucun reseau (reponses minimales en ligne)."""
import json as _json

import pytest


class R:
    def __init__(self, body=None, status=200, text="", ctype="application/json"):
        self.status_code, self._body, self.headers = status, body, {"Content-Type": ctype}
        self.text = text or (_json.dumps(body) if body is not None else "")
        self.content = self.text.encode()

    def json(self):
        return self._body


# --------------------------------------------------------------- ey

def _ey(monkeypatch, urls, pages, year=2026):
    from sources import ey
    sitemap = "<urlset>" + "".join(f"<url><loc>https://careers.ey.com{u}</loc></url>" for u in urls) + "</urlset>"

    def get(url):
        if url == ey.SITEMAP_URL:
            return R(text=sitemap)
        return R(text=pages[url.rstrip("/").rsplit("/", 1)[-1]])

    class FakeDate:
        @staticmethod
        def today():
            return type("D", (), {"year": year})()

    monkeypatch.setattr(ey, "_get", get)
    monkeypatch.setattr(ey, "detail_cache", lambda source, keys: {})
    monkeypatch.setattr(ey, "save_detail_cache", lambda source, cache: None)
    monkeypatch.setattr(ey.time, "sleep", lambda s: None)
    monkeypatch.setattr(ey, "date", FakeDate)
    return ey


def _ey_page(title, addr="Luxembourg"):
    return f'<span itemprop="title">{title}</span><meta itemprop="streetAddress" content="{addr}"/>'


def test_ey_lu_commune_prefix_accepted_and_summer_2025_kept(monkeypatch):
    ey = _ey(monkeypatch, ["/ey/job/Howald-Audit-Intern/55/", "/ey/job/Luxembourg-Summer-Internship-2025/56/",
                           "/ey/job/Luxembourg-Winter-Internship-2023/57/"],
             {"55": _ey_page("Audit Intern", "Howald, LU"), "56": _ey_page("Summer Internship 2025"),
              "57": _ey_page("Winter Internship 2023")})
    assert [o["id"] for o in ey.fetch_ey()] == ["ey-55", "ey-56"]  # 2023 < 2026-1 : masque ; 2025 : visible


def test_ey_past_rule():
    from sources import ey
    from datetime import date
    y = date.today().year
    assert not ey._past(f"Summer {y - 1}") and not ey._past(f"Summer {y}") and ey._past(f"Summer {y - 2}")


def test_ey_no_lu_url_raises(monkeypatch):
    ey = _ey(monkeypatch, ["/ey/job/Frankfurt-Audit/1/"], {})
    with pytest.raises(RuntimeError, match="0 offre LU"):
        ey.fetch_ey()


# --------------------------------------------------------------- ferrero

def _fe_card(jid, title, href, contract=""):
    return (f'<article class="node--type-job"><a rel="bookmark" href="{href}"></a>'
            f'<h3><span class="field--name-title">{title}</span></h3><div class="location">Luxembourg</div>'
            f'<div class="field--name-field-type-of-contract">{contract}</div>'
            f'<div class="field--name-field-id">{jid}</div></article>')


def test_ferrero_stage_kept_and_href_joined(monkeypatch):
    from sources import ferrero as fe
    page = (_fe_card("1", "Finance Intern", "/lu/en/job/1") + _fe_card("2", "Sales Intern", "https://www.ferrerocareers.com/lu/en/job/2")
            + _fe_card("3", "Manager", "/lu/en/job/3"))
    monkeypatch.setattr(fe, "_get", lambda url, params=None: page if params["page"] == 0 else '<div class="view-jobs"><div class="view-empty"></div></div>')
    monkeypatch.setattr(fe.time, "sleep", lambda s: None)
    assert {o["id"]: o["url"] for o in fe.fetch_ferrero()} == {
        "1": "https://www.ferrerocareers.com/lu/en/job/1", "2": "https://www.ferrerocareers.com/lu/en/job/2"}


def test_ferrero_broken_structure_raises(monkeypatch):
    from sources import ferrero as fe
    monkeypatch.setattr(fe, "_get", lambda url, params=None: "<html>nouveau gabarit</html>")
    with pytest.raises(RuntimeError, match="structure"):
        fe.fetch_ferrero()


# --------------------------------------------------------------- citco

def _citco(monkeypatch, by_keyword):
    from sources import citco
    seen = []

    def get(url, **k):
        kw = "stage" if "%22stage%22" in url else "intern"
        seen.append(kw)
        rows = by_keyword[kw]
        return R({"items": [{"TotalJobsCount": len(rows), "requisitionList": rows}]})

    monkeypatch.setattr(citco.requests, "get", get)
    monkeypatch.setattr(citco.time, "sleep", lambda s: None)
    return citco, seen


def _creq(i, title, loc="Luxembourg", cc="LU"):
    return {"Id": str(i), "Title": title, "PrimaryLocation": loc, "PrimaryLocationCountry": cc}


def test_citco_two_queries_and_trainee(monkeypatch):
    citco, seen = _citco(monkeypatch, {"intern": [_creq(1, "Fund Intern"), _creq(2, "Trainees Tax")],
                                       "stage": [_creq(3, "Stage Finance", "Paris", "FR"), _creq(1, "Fund Intern")]})
    assert sorted(o["id"] for o in citco.fetch_citco()) == ["1", "2", "3"]
    assert set(seen) == {"intern", "stage"}


def test_citco_broken_schema_raises(monkeypatch):
    from sources import citco
    monkeypatch.setattr(citco.requests, "get", lambda url, **k: R({"autre": 1}))
    with pytest.raises(RuntimeError, match="schema"):
        citco.fetch_citco()


# --------------------------------------------------------------- bny

def _bny(monkeypatch, france_error=True, lu_facet=True):
    from sources import bny
    req = {"Id": "100", "Title": "Finance Intern", "PrimaryLocation": "Luxembourg, Luxembourg", "PrimaryLocationCountry": "LU"}

    def http_get(url, accept):
        if url.endswith("robots.txt"):
            return 404, "text/plain", b""
        if "keyword=France" in url:
            if france_error:
                raise RuntimeError("France HS")
            return 200, "application/json", _json.dumps({"items": [{"TotalJobsCount": 0, "locationsFacet": {"items": []}}]}).encode()
        if "keyword=Luxembourg" in url:
            facet = {"items": [{"Name": "Luxembourg", "Id": 5}]} if lu_facet else {"autre": 1}
            return 200, "application/json", _json.dumps({"items": [{"TotalJobsCount": 1, "locationsFacet": facet}]}).encode()
        return 200, "application/json", _json.dumps(
            {"items": [{"TotalJobsCount": 1, "requisitionList": {"items": [req]}}]}).encode()

    monkeypatch.setattr(bny, "_http_get", http_get)
    monkeypatch.setattr(bny.time, "sleep", lambda s: None)
    return bny


def test_bny_france_error_keeps_lu(monkeypatch):
    bny = _bny(monkeypatch)
    assert [o["id"] for o in bny.fetch_bny()] == ["100"]


def test_bny_broken_lu_structure_raises(monkeypatch):
    bny = _bny(monkeypatch, lu_facet=False)
    with pytest.raises(RuntimeError, match="locationsFacet"):
        bny.fetch_bny()


# --------------------------------------------------------------- forvismazars

def _fm(monkeypatch, subtype_values, postings, subtype_facet=True):
    from sources import forvismazars as fm
    facets = [{"facetParameter": "locations", "values": [{"descriptor": "Luxembourg", "id": "L1", "count": len(postings)}]}]
    if subtype_facet:
        facets.append({"facetParameter": "workerSubType", "values": subtype_values})

    class S:
        headers = {}

        def post(self, url, json=None, **k):
            return R({"total": len(postings), "jobPostings": postings if json["limit"] > 1 else postings[:1], "facets": facets})

        def close(self):
            pass

    monkeypatch.setattr(fm, "_session", lambda: S())
    monkeypatch.setattr(fm, "_check_robots", lambda *a: None)
    monkeypatch.setattr(fm.time, "sleep", lambda s: None)
    return fm


def _fp(rid, title, loc="Luxembourg"):
    p = {"title": title, "externalPath": f"/job/x_{rid}", "bulletFields": [rid]}
    if loc:
        p["locationsText"] = loc
    return p


def test_forvis_no_intern_value_falls_back_to_title(monkeypatch):
    fm = _fm(monkeypatch, [{"descriptor": "Employee", "id": "W1", "count": 3}],
             [_fp("R10001", "Audit Intern"), _fp("R10002", "Manager")])
    assert [o["id"] for o in fm.fetch_forvismazars()] == ["R10001"]


def test_forvis_missing_subtype_facet_raises(monkeypatch):
    fm = _fm(monkeypatch, [], [_fp("R10001", "Audit Intern")], subtype_facet=False)
    with pytest.raises(RuntimeError, match="workerSubType"):
        fm.fetch_forvismazars()


def test_forvis_majority_malformed_raises(monkeypatch):
    fm = _fm(monkeypatch, [{"descriptor": "Employee", "id": "W1", "count": 3}],
             [_fp("R10001", "Audit Intern"), _fp("R10002", "Intern B", loc=None), _fp("R10003", "Intern C", loc=None)])
    with pytest.raises(RuntimeError, match="mal formees"):
        fm.fetch_forvismazars()
