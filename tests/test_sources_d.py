"""Lot 4 : sources pwc, quintet, rothschildco, utmost, vistra, luxse, statestreet, foyer, wealins, ing, jpmorgan, hsbc.

Pour chaque source modifiee : (a) une offre de stage LU retenue ; (b) structure cassee -> leve ; + test cible.
Aucun reseau : requetes HTTP monkeypatchees, reponses minimales en ligne.
"""
import json
import os
import sys

import pytest
import requests

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "sources"))


class Resp:
    def __init__(self, status=200, data=None, text=None, headers=None):
        self.status_code = status
        self._data = data
        self.text = text if text is not None else (json.dumps(data) if data is not None else "")
        self.content = self.text.encode("utf-8")
        self.headers = headers or {"Content-Type": "application/json"}

    def json(self):
        if self._data is None:
            raise ValueError("pas de JSON")
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


# ---------------------------------------------------------------- PwC

def _pwc_setup(monkeypatch, facets, lux_postings):
    import pwc
    monkeypatch.setattr(pwc.requests, "get", lambda *a, **k: Resp(404, text=""))

    def post(self, url, json=None, **k):
        applied = json["appliedFacets"]
        if json["limit"] == 1:
            return Resp(200, {"jobPostings": [], "total": 0, "facets": facets})
        if "workerSubType" in applied or applied.get("locations") != [pwc.LUX_LOCATION_ID]:
            return Resp(200, {"jobPostings": [], "total": 0})
        return Resp(200, {"jobPostings": lux_postings, "total": len(lux_postings)})

    monkeypatch.setattr(requests.Session, "post", post)
    return pwc


def _pwc_facets(lux=True, intern=True):
    import pwc
    return [
        {"facetParameter": "locations", "values": ([{"id": pwc.LUX_LOCATION_ID, "descriptor": "Luxembourg"}] if lux else [])
         + [{"id": "fr1", "descriptor": "Paris"}]},
        {"facetParameter": "workerSubType", "values": [{"id": i, "descriptor": "Intern"} for i in pwc.INTERN_TYPE_IDS] if intern else []},
    ]


def _pwc_posting(title, n=1):
    return {"title": title, "externalPath": f"/job/Luxembourg/x_{n}", "locationsText": "Luxembourg", "bulletFields": [f"R{n}"]}


def test_pwc_trainee_title_kept(monkeypatch):
    pwc = _pwc_setup(monkeypatch, _pwc_facets(), [_pwc_posting("Audit Trainees 2027", 1), _pwc_posting("Senior Manager", 2)])
    out = pwc.fetch_pwc()
    assert [o["id"] for o in out] == ["R1"] and out[0]["country"] == "LU"


def test_pwc_stale_hardcoded_ids_raise(monkeypatch):
    pwc = _pwc_setup(monkeypatch, _pwc_facets(intern=False), [_pwc_posting("Audit Intern")])
    with pytest.raises(RuntimeError, match="workerSubType"):
        pwc.fetch_pwc()
    pwc = _pwc_setup(monkeypatch, _pwc_facets(lux=False), [_pwc_posting("Audit Intern")])
    with pytest.raises(RuntimeError, match="Luxembourg"):
        pwc.fetch_pwc()


# ---------------------------------------------------------------- Quintet

def _quintet_get(monkeypatch, pages_fn):
    import quintet

    def get(url, **k):
        page = int(url.rsplit("page=", 1)[1]) if "page=" in url else 0
        return Resp(200, text=pages_fn(page))

    monkeypatch.setattr(quintet.requests, "get", get)
    return quintet


def _qlink(i, title="Summer Internships Risk", loc="Luxembourg, LUX, L-1855"):
    return f'<a href="/en-gb/vacancies/job/x{i}/{i}">{title} ({loc})</a>'


def test_quintet_lu_internship_kept_and_broken_structure_raises(monkeypatch):
    q = _quintet_get(monkeypatch, lambda p: _qlink(1) + _qlink(2, "Risk Manager"))
    assert [o["id"] for o in q.fetch_quintet()] == ["1"]
    q = _quintet_get(monkeypatch, lambda p: "<html>nouveau gabarit</html>")
    with pytest.raises(RuntimeError, match="aucune offre"):
        q.fetch_quintet()


def test_quintet_exactly_ten_pages_does_not_raise(monkeypatch):
    q = _quintet_get(monkeypatch, lambda p: _qlink(p + 1) if p < 10 else _qlink(10))  # 10 pages, puis rien de neuf
    assert len(q.fetch_quintet()) == 10
    q = _quintet_get(monkeypatch, lambda p: _qlink(p + 1))  # liste infinie
    with pytest.raises(RuntimeError, match="sans fin"):
        q.fetch_quintet()


# ---------------------------------------------------------------- Rothschild & Co

def _roth_setup(monkeypatch, lateral_postings, interns=None, interns_status=200):
    import rothschildco as r
    monkeypatch.setattr(r.time, "sleep", lambda s: None)
    facets = [{"facetParameter": "locationMainGroup", "values": [
        {"values": [{"descriptor": "Luxembourg", "id": "lu1"}, {"descriptor": "France", "id": "fr1"}]}]}]

    def post(self, url, json=None, **k):
        if "Interns" in url:
            if interns_status != 200:
                return Resp(interns_status, {})
            posts = interns or []
            return Resp(200, {"jobPostings": posts[json["offset"]:], "total": len(posts)})
        if json["limit"] == 1:
            return Resp(200, {"jobPostings": [], "total": 5, "facets": facets})
        return Resp(200, {"jobPostings": lateral_postings, "total": len(lateral_postings)})

    monkeypatch.setattr(requests.Session, "post", post)
    return r


def _rp(title, n, loc="Luxembourg"):
    return {"externalPath": f"/job/p/{n}", "title": title, "locationsText": loc, "bulletFields": [f"JR{n}"]}


def test_rothschild_stagiaires_and_interns_site(monkeypatch):
    r = _roth_setup(monkeypatch, [_rp("Stagiaires Banque privee", 1), _rp("Analyst", 2)],
                    interns=[_rp("Summer Programme", 3), _rp("Intern London", 4, "London")])
    out = r.fetch_rothschildco()
    assert sorted(o["id"] for o in out) == ["JR1", "JR3"]
    assert [o["url"] for o in out if o["id"] == "JR3"][0].startswith("https://" + r.HOST + "/Rothschildandco_Interns/")


def test_rothschild_interns_site_error_tolerated_and_broken_schema_raises(monkeypatch):
    r = _roth_setup(monkeypatch, [_rp("Intern", 1)], interns_status=500)
    assert [o["id"] for o in r.fetch_rothschildco()] == ["JR1"]
    monkeypatch.setattr(requests.Session, "post", lambda self, url, **k: Resp(200, {"autre": 1}))
    with pytest.raises(RuntimeError, match="schema"):
        r.fetch_rothschildco()


# ---------------------------------------------------------------- Utmost

def _utmost_get(monkeypatch, payload):
    import utmost
    monkeypatch.setattr(utmost.requests, "get", lambda *a, **k: Resp(200, payload))
    return utmost


def test_utmost_lu_internship_kept_and_missing_key_raises(monkeypatch):
    u = _utmost_get(monkeypatch, {"result": [
        {"id": 7, "jobOpeningName": "Summer Internship Finance", "location": {"city": "Luxembourg", "state": None}},
        {"id": 8, "jobOpeningName": "Accountant", "location": {"city": "Luxembourg"}}]})
    assert [o["id"] for o in u.fetch_utmost()] == ["7"]
    u = _utmost_get(monkeypatch, {"jobs": []})
    with pytest.raises(RuntimeError, match="schéma"):
        u.fetch_utmost()


def test_utmost_empty_result_is_legit(monkeypatch):
    u = _utmost_get(monkeypatch, {"result": [], "meta": {"totalCount": 0}})
    assert u.fetch_utmost() == []
    u = _utmost_get(monkeypatch, {"result": [], "meta": {"totalCount": 3}})
    with pytest.raises(RuntimeError, match="totalCount"):
        u.fetch_utmost()


# ---------------------------------------------------------------- Vistra

def _vistra_setup(monkeypatch, sitemap, detail):
    import vistra
    monkeypatch.setattr(vistra.time, "sleep", lambda s: None)
    monkeypatch.setattr(vistra.requests, "get",
                        lambda url, **k: Resp(200, text=sitemap if url.endswith("sitemap.xml") else detail))
    return vistra


_V_SITEMAP = "<loc>https://jobs.vistra.com/global/en/job/123/Summer-Internships-Fund</loc>"


def test_vistra_uses_joblocation_block(monkeypatch):
    detail = '{"location":"London, GB"} "jobLocation":{"address":{"addressLocality":"Luxembourg","addressCountry":"LU"}}'
    v = _vistra_setup(monkeypatch, _V_SITEMAP, detail)
    out = v.fetch_vistra()
    assert out[0]["location"] == "Luxembourg, LU" and out[0]["id"] == "123"
    v = _vistra_setup(monkeypatch, _V_SITEMAP, '{"location":"London, GB"}')  # repli sur le 1er "location" : hors perimetre
    assert v.fetch_vistra() == []


def test_vistra_empty_sitemap_raises(monkeypatch):
    v = _vistra_setup(monkeypatch, "<urlset/>", "")
    with pytest.raises(RuntimeError, match="aucune offre"):
        v.fetch_vistra()


# ---------------------------------------------------------------- LuxSE

def _lux_card(title, link=None):
    btn = f',"buttonLink":{{"value":"{link}"}}' if link else ""
    return ('"componentName":"CurrentOffersCard","fields":{"title":{"value":"%s"},"role":{"value":"Finance"}%s}' % (title, btn))


def test_luxse_cards_without_link_keep_distinct_ids():
    import luxse
    html = _lux_card("Finance Intern") + _lux_card("Legal Intern") + _lux_card("Dev Intern", "/careers/dev-intern")
    cards = luxse._parse_cards(html)
    assert len(cards) == 3 and len({c["id"] for c in cards}) == 3
    assert [c["id"] for c in cards][:2] == ["card-finance-intern", "card-legal-intern"]
    assert all(luxse.is_internship(c) for c in cards)


def test_luxse_broken_page_raises(monkeypatch):
    import luxse
    monkeypatch.setattr(luxse, "_check_robots", lambda s: None)
    monkeypatch.setattr(requests.Session, "get", lambda self, url, **k: Resp(200, text="<html>autre</html>"))
    with pytest.raises(RuntimeError, match="CurrentOffersContainer"):
        luxse.fetch_luxse_all()


# ---------------------------------------------------------------- State Street

def test_statestreet_fr_error_does_not_cancel_lu(monkeypatch, caplog):
    import statestreet as ss
    lu = {"id": "R1", "title": "Finance Intern", "location": "Luxembourg", "country": "LU", "url": "https://x/R1"}
    monkeypatch.setattr(ss, "_session", lambda: requests.Session())
    monkeypatch.setattr(ss, "_check_robots", lambda s, u: None)
    monkeypatch.setattr(ss, "_post_jobs", lambda *a, **k: {})
    monkeypatch.setattr(ss.time, "sleep", lambda s: None)
    monkeypatch.setattr(ss, "_find_luxembourg_facet",
                        lambda data, name="Luxembourg", required=True: ("Location_Country", name, 1))

    def crawl(session, param, fid, count, country):
        if country == "FR":
            raise RuntimeError("FR casse")
        return [lu], 1

    monkeypatch.setattr(ss, "_crawl_country", crawl)
    with caplog.at_level("ERROR"):
        assert [s["id"] for s in ss.fetch_statestreet()] == ["R1"]
    assert "FR casse" in caplog.text


def test_statestreet_lu_error_still_raises(monkeypatch):
    import statestreet as ss
    monkeypatch.setattr(ss, "_session", lambda: requests.Session())
    monkeypatch.setattr(ss, "_check_robots", lambda s, u: None)
    monkeypatch.setattr(ss, "_post_jobs", lambda *a, **k: {})
    monkeypatch.setattr(ss, "_find_luxembourg_facet", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("facette")))
    with pytest.raises(RuntimeError, match="facette"):
        ss.fetch_statestreet()


# ---------------------------------------------------------------- Foyer / Wealins

_CID = "0123456789abcdef01234567"


def _card_html(city, title="Stagiaire Finance", kind="Stage", logo=True, cid=_CID):
    img = '<img src="/logo-wealins.png">' if logo else ""
    return (f'<div class="job-card" id="{cid}">{img}<div class="job-card-title">{title}</div>'
            f'<span class="icon city">{city}</span><span class="icon employment-type">{kind}</span>'
            f'<a href="/fr/jobs/postes-vacants/{cid}">voir</a></div>')


def _jobs_payload(html, count=1):
    return Resp(200, {"html": html, "jobsCount": count, "nothingMoreToDisplay": True})


@pytest.mark.parametrize("modname,errname,logo", [("foyer", "FoyerError", False), ("wealins", "WealinsError", True)])
def test_foyer_wealins_scope_localities(monkeypatch, modname, errname, logo):
    mod = __import__(modname)
    assert mod._is_luxembourg("Walferdange") and mod._is_luxembourg("Luxembourg-Ville") and mod._is_luxembourg("Kopstal")
    assert not mod._is_luxembourg("Paris")
    monkeypatch.setattr(mod, "_get", lambda s, u, g: _jobs_payload(_card_html("Walferdange", logo=logo)))
    out = mod._scrape()[0]
    assert [o["id"] for o in out] == [_CID]
    monkeypatch.setattr(mod, "_get", lambda s, u, g: Resp(200, {"autre": 1}))
    with pytest.raises(getattr(mod, errname), match="schema"):
        mod._scrape()


# ---------------------------------------------------------------- ING

_ING_SITEMAP = """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>https://careers.ing.com/fr/emploi/walferdange/stage-finance/111</loc></url>
<url><loc>https://careers.ing.com/fr/emploi/london/stage-finance/222</loc></url>
<url><loc>https://careers.ing.com/fr/emploi/paris/stage-risk/333</loc></url>
<url><loc>https://careers.ing.com/fr/emploi/luxembourg/cdi-analyst/444</loc></url></urlset>"""


class _Sess:
    def __init__(self, text):
        self.text = text

    def get(self, url, **k):
        return Resp(200, text=self.text)


def test_ing_prefilter_uses_scope_and_empty_lu_raises():
    import ing
    cands = ing._lu_candidates(_Sess(_ING_SITEMAP))
    assert sorted(c.rsplit("/", 1)[-1] for c in cands) == ["111", "333"]  # Walferdange (scope) + Paris, pas London/cdi
    with pytest.raises(RuntimeError, match="0 URL Luxembourg"):
        ing._lu_candidates(_Sess(_ING_SITEMAP.replace("walferdange", "london").replace("luxembourg", "london")
                                 .replace("paris", "london")))


def test_ing_location_check():
    import ing
    assert ing._is_lu_internship({"location": "Luxembourg, LU", "title": "Finance Intern"})
    assert ing._is_lu_internship({"location": "Walferdange, LU", "title": "Stage Risque"})
    assert not ing._is_lu_internship({"location": "London, GB", "title": "Finance Intern"})


# ---------------------------------------------------------------- JPMorgan

def test_jpmorgan_scope_locality_kept_and_zero_raises(monkeypatch):
    import jpmorgan as jp
    monkeypatch.setattr(jp, "_check_robots", lambda s: None)
    monkeypatch.setattr(jp.time, "sleep", lambda s: None)
    reqs = [{"Id": "1", "Title": "Summer Analyst Intern", "PrimaryLocation": "Walferdange", "PrimaryLocationCountry": ""},
            {"Id": "2", "Title": "Intern London", "PrimaryLocation": "London", "PrimaryLocationCountry": "GB"}]
    monkeypatch.setattr(jp, "_search", lambda s, kw: reqs)
    assert [o["id"] for o in jp.fetch_jpmorgan()] == ["1"]
    monkeypatch.setattr(jp, "_search", lambda s, kw: [])
    with pytest.raises(RuntimeError, match="0 offre"):
        jp.fetch_jpmorgan()


def test_jpmorgan_unplanned_outage_clear_message_single_request():
    import jpmorgan as jp
    calls = []

    class S:
        def get(self, url, **k):
            calls.append(url)
            return Resp(302, text="<html><title>Unplanned Outage</title></html>",
                        headers={"x-oracle-rats-data": "unplanned-outage"})
    with pytest.raises(RuntimeError, match="Unplanned Outage servie aux robots depuis le 12/12"):
        jp._check_robots(S())
    assert len(calls) == 1


# ---------------------------------------------------------------- HSBC

def test_hsbc_trainee_alone_accepted_and_broken_structure_raises(monkeypatch):
    import hsbc
    monkeypatch.setattr(hsbc.time, "sleep", lambda s: None)
    pos = [{"id": 1, "name": "Graduate Trainee Risk", "location": "Luxembourg", "job_description": ""},
           {"id": 2, "name": "Relationship Manager", "location": "Luxembourg", "job_description": ""}]
    monkeypatch.setattr(hsbc, "_get", lambda start, location="Luxembourg": {"positions": pos if location == "Luxembourg" else [],
                                                                            "count": len(pos) if location == "Luxembourg" else 0})
    assert [o["id"] for o in hsbc.fetch_hsbc()] == ["1"]
    monkeypatch.undo()
    monkeypatch.setattr(hsbc.requests, "get", lambda *a, **k: Resp(200, {"autre": 1}))
    with pytest.raises(RuntimeError, match="structure JSON"):
        hsbc._get(0)


def test_hsbc_zero_luxembourg_legit_but_zero_everywhere_raises(monkeypatch):
    """2026-12-07 : l'API renvoie count=0 pour Luxembourg (France : 20) => pas une panne ; 0 partout = panne."""
    import hsbc
    monkeypatch.setattr(hsbc.time, "sleep", lambda s: None)
    fr = [{"id": 5, "name": "Stage Front Office", "location": "PARIS, Paris, France", "job_description": ""}]
    monkeypatch.setattr(hsbc, "_get", lambda start, location="Luxembourg": {
        "positions": fr if location == "France" else [], "count": 1 if location == "France" else 0})
    assert [o["id"] for o in hsbc.fetch_hsbc()] == ["5"]
    monkeypatch.setattr(hsbc, "_get", lambda start, location="Luxembourg": {"positions": [], "count": 0})
    with pytest.raises(RuntimeError, match="0 offre"):
        hsbc.fetch_hsbc()
