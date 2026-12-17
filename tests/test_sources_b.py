"""Lot 4 (sources B, 1/2) : creditagricole, dekabank, deloitte, fidelity, deutschebank, deutscheboerse.

Aucun reseau : les requetes HTTP sont remplacees par des reponses minimales en ligne.
"""
import pytest
import requests


class R:
    def __init__(self, body=None, status=200, text="", ctype="application/json"):
        self.status_code, self._body, self.headers = status, body, {"Content-Type": ctype}
        self.text = text or (str(body) if body is not None else "")
        self.content = self.text.encode()

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))


class FakeSession:
    """Session factice : get/post delegues a des fonctions fournies par le test."""
    on_get = staticmethod(lambda url, **k: R(status=404))
    on_post = staticmethod(lambda url, **k: R(status=404))

    def __init__(self):
        self.headers, self.max_redirects = {}, 5

    def get(self, url, **k):
        return self.on_get(url, **k)

    def post(self, url, **k):
        return self.on_post(url, **k)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def close(self):
        pass


def fake_session(monkeypatch, module, on_get=None, on_post=None):
    cls = type("S", (FakeSession,), {})
    if on_get:
        cls.on_get = staticmethod(on_get)
    if on_post:
        cls.on_post = staticmethod(on_post)
    monkeypatch.setattr(module.requests, "Session", cls)
    monkeypatch.setattr(module.time, "sleep", lambda s: None)


# --------------------------------------------------------------- creditagricole

def _ca_card(ref, title, country="Luxembourg", contract="Stage", entity="Amundi"):
    return (f'<article class="card offer detail" data-gtm-jobContract="{contract}" data-gtm-jobCountry="{country}"'
            f' data-gtm-jobEntity="{entity}"><span data-reference="{ref}"></span><h3 class="offer-title">'
            f'<a href="/fr/offre/{ref}">{title}</a></h3><ul><li class="offer-location x">Luxembourg</li></ul></article>')


def _ca(monkeypatch, html):
    from sources import creditagricole as ca
    monkeypatch.setattr(ca.requests, "get", lambda url, **k: R(status=404) if "robots" in url else R(text=html))
    return ca


def test_creditagricole_lu_stage_kept(monkeypatch):
    ca = _ca(monkeypatch, '<div data-param-total-offers="2"></div>' + _ca_card("R1", "Stagiaire Risk")
             + _ca_card("R2", "Analyst", contract="CDI"))
    assert [o["id"] for o in ca.fetch_creditagricole()] == ["R1"]


def test_creditagricole_gap_over_2_raises_gap_2_tolerated(monkeypatch):
    ca = _ca(monkeypatch, '<div data-param-total-offers="4"></div>' + _ca_card("R1", "Stagiaire Risk"))
    with pytest.raises(RuntimeError, match="annoncees"):
        ca.fetch_creditagricole()  # 1 parsee / 4 annoncees : ecart 3 > 2
    ca = _ca(monkeypatch, '<div data-param-total-offers="3"></div>' + _ca_card("R1", "Stagiaire Risk"))
    assert len(ca.fetch_creditagricole()) == 1  # ecart 2 tolere
    ca = _ca(monkeypatch, '<div data-param-total-offers="400"></div>' + _ca_card("R1", "Stagiaire Risk"))
    with pytest.raises(RuntimeError):
        ca.fetch_creditagricole()  # plus de tolerance proportionnelle (total//20)


def test_creditagricole_broken_markup_raises(monkeypatch):
    ca = _ca(monkeypatch, "<html>nouveau gabarit</html>")
    with pytest.raises(RuntimeError):
        ca.fetch_creditagricole()


# --------------------------------------------------------------- dekabank

def _deka(monkeypatch, urls, pages):
    from sources import dekabank as dk
    sitemap = "<urlset>" + "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>"

    def on_get(url, **k):
        if url.endswith("robots.txt"):
            return R(status=404)
        if url == dk.SITEMAP_URL:
            return R(text=sitemap)
        return R(text=pages[url])

    monkeypatch.setattr(dk.requests, "Session", type("S", (FakeSession,), {"on_get": staticmethod(on_get)}))
    monkeypatch.setattr(dk, "PAUSE_S", 0)
    monkeypatch.setattr(dk, "_DETAIL_CACHE", {})
    return dk


def _deka_page(title, addr):
    return ('<div itemtype="http://schema.org/JobPosting"><span itemprop="title">%s</span>'
            '<meta itemprop="streetAddress" content="%s"/></div>' % (title, addr))


def test_dekabank_howald_pflichtpraktikum_kept(monkeypatch):
    u1 = "https://karriere.deka.de/job/Howald-Pflichtpraktikum-Treasury/1000001/"
    u2 = "https://karriere.deka.de/job/Howald-Trainee-Risk/1000002/"
    dk = _deka(monkeypatch, [u1, u2], {u1: _deka_page("Pflichtpraktikum Treasury", "Howald, LU"),
                                       u2: _deka_page("Trainee Risk", "Howald, LU")})
    assert [j["id"] for j in dk.fetch_dekabank()] == ["deka-1000001", "deka-1000002"]


def test_dekabank_stage_regex():
    from sources import dekabank as dk
    assert dk._is_stage("Pflichtpraktikum Treasury") and dk._is_stage("Trainees Audit") and dk._is_stage("Stages Risk")
    assert not dk._is_stage("Internal Auditor")


def test_dekabank_no_job_url_raises(monkeypatch):
    dk = _deka(monkeypatch, ["https://karriere.deka.de/autre/page"], {})
    with pytest.raises(dk.DekaError):
        dk.fetch_dekabank()


def test_dekabank_odd_url_ignored_unless_majority():
    from sources import dekabank as dk
    ok = [f"https://karriere.deka.de/job/Luxembourg-X/{1000000 + i}/" for i in range(4)]
    assert len(dk._job_index(ok + ["https://karriere.deka.de/job/bizarre/"])) == 4
    with pytest.raises(dk.DekaError):
        dk._job_index(ok[:1] + ["https://karriere.deka.de/job/a/", "https://karriere.deka.de/job/b/"])


# --------------------------------------------------------------- deloitte

def _deloitte(monkeypatch, feed):
    from sources import deloitte as dl
    cls = type("S", (FakeSession,), {"on_get": staticmethod(
        lambda url, **k: R(status=404) if "robots" in url else R(text=feed))})
    monkeypatch.setattr(dl.requests, "Session", cls)
    return dl


def _item(i, title, loc="Luxembourg"):
    return (f"<item><g:id>{i}</g:id><title>{title}</title><g:location>{loc}</g:location>"
            f"<link>https://jobs.deloitte.lu/job/{i}</link></item>")


def test_deloitte_plural_stage_kept(monkeypatch):
    dl = _deloitte(monkeypatch, _item(1, "Stages Audit") + _item(2, "Interns Tax") + _item(3, "Senior Manager"))
    assert [o["id"] for o in dl.fetch_deloitte()] == ["1", "2"]


def test_deloitte_broken_feed_raises(monkeypatch):
    dl = _deloitte(monkeypatch, "<html>autre format</html>")
    with pytest.raises(RuntimeError, match="item"):
        dl.fetch_deloitte()


# --------------------------------------------------------------- fidelity

def _fid_post(postings, lu_facet=True):
    facets = [{"facetParameter": "locationMainGroup", "values": [
        {"facetParameter": "locationCountry", "values": [{"descriptor": "Luxembourg", "id": "lu1"}]}]}]

    def on_post(url, json=None, **k):
        return R({"total": len(postings), "jobPostings": postings if json["limit"] > 1 else postings[:1],
                  "facets": facets if lu_facet else []})
    return on_post


def _fid_job(path, title, bullets=()):
    return {"externalPath": path, "title": title, "locationsText": "Luxembourg", "bulletFields": list(bullets)}


def test_fidelity_summer_analyst_and_id_fallback(monkeypatch):
    from sources import fidelity as fid
    jobs = [_fid_job("/job/Luxembourg/Summer-Analyst_J777-1", "Summer Analyst Risk"),
            _fid_job("/job/Luxembourg/Interns_J888", "Internships Tax", ["J888 extra"]),
            _fid_job("/job/Luxembourg/Off-Cycle_J999", "Off-cycle placement"),
            _fid_job("/job/Luxembourg/Dev_J1", "Senior Developer")]
    fake_session(monkeypatch, fid, on_post=_fid_post(jobs))
    assert sorted(o["id"] for o in fid.fetch_fidelity()) == ["J777", "J888", "J999"]


def test_fidelity_missing_facet_raises(monkeypatch):
    from sources import fidelity as fid
    fake_session(monkeypatch, fid, on_post=_fid_post([_fid_job("/job/x_J1", "Intern")], lu_facet=False))
    with pytest.raises(RuntimeError, match="facette"):
        fid.fetch_fidelity()


# --------------------------------------------------------------- deutschebank

def _db_post(postings, facet=True):
    facets = [{"facetParameter": "Country", "values": [{"descriptor": "Luxembourg", "id": "lu", "count": len(postings)}]}]

    def on_post(url, json=None, **k):
        return R({"total": len(postings), "jobPostings": postings if json["limit"] > 1 else postings[:1],
                  "facets": facets if facet else []})
    return on_post


def _db_job(path, title, loc="Luxembourg"):
    p = {"externalPath": path, "title": title, "bulletFields": []}
    if loc:
        p["locationsText"] = loc
    return p


def test_deutschebank_stage_and_id_fallback(monkeypatch):
    from sources import deutschebank as db
    jobs = [_db_job("/job/Lux/Summer-Analyst_R5001", "Summer Analyst Markets"),
            _db_job("/job/Lux/Off-Cycle_R5002-1", "Off-cycle Intern"),
            _db_job("/job/Lux/Mgr_R5003", "Manager")]
    fake_session(monkeypatch, db, on_post=_db_post(jobs))
    assert sorted(o["id"] for o in db.fetch_deutschebank()) == ["R5001", "R5002"]


def test_deutschebank_majority_malformed_raises(monkeypatch):
    from sources import deutschebank as db
    jobs = [_db_job("/job/Lux/A_R1", "Intern A"), _db_job("/job/Lux/B_R2", "Intern B", loc=None),
            _db_job("/job/Lux/C_R3", "Intern C", loc=None)]
    fake_session(monkeypatch, db, on_post=_db_post(jobs))
    with pytest.raises(db.DeutscheBankError, match="mal form"):
        db.fetch_deutschebank()
    fake_session(monkeypatch, db, on_post=_db_post(jobs[:1] + [_db_job("/job/Lux/D_R4", "Intern D"),
                                                               _db_job("/job/Lux/E_R5", "Intern E", loc=None)]))
    assert len(db.fetch_deutschebank()) == 2  # 1 mal formee sur 3 : toleree


def test_deutschebank_missing_facet_raises(monkeypatch):
    from sources import deutschebank as db
    fake_session(monkeypatch, db, on_post=_db_post([_db_job("/job/Lux/A_R1", "Intern A")], facet=False))
    with pytest.raises(db.DeutscheBankError):
        db.fetch_deutschebank()


# --------------------------------------------------------------- deutscheboerse

def _dbo(monkeypatch, hits, found=None, key=True, robots_exc=None):
    from sources import deutscheboerse as dbo

    def rget(url, **k):
        if robots_exc:
            raise robots_exc
        return R(status=404)

    monkeypatch.setattr(dbo.requests, "get", rget)
    docs = [{"document": h} for h in hits]

    def on_get(url, **k):
        return R({"key": "k"} if key else {})

    def on_post(url, **k):
        return R({"results": [{"hits": docs, "found": len(docs) if found is None else found}]})

    monkeypatch.setattr(dbo.requests, "Session", type("S", (FakeSession,), {
        "on_get": staticmethod(on_get), "on_post": staticmethod(on_post)}))
    return dbo


def _doc(i, title="Internship Risk"):
    return {"title": title, "location": ["Luxembourg"], "country": ["LU"], "external_id": str(i), "url": f"https://x/{i}"}


def test_deutscheboerse_lu_internship_kept(monkeypatch):
    dbo = _dbo(monkeypatch, [_doc(1), _doc(2, "Head of Sales")])
    assert [o["id"] for o in dbo.fetch_deutscheboerse()] == ["1"]


def test_deutscheboerse_broken_structure_raises(monkeypatch):
    dbo = _dbo(monkeypatch, [], key=False)
    with pytest.raises(RuntimeError, match="search key"):
        dbo.fetch_deutscheboerse()


def test_deutscheboerse_max_pages_with_missing_docs_raises(monkeypatch):
    dbo = _dbo(monkeypatch, [_doc(1), _doc(2)], found=50)
    monkeypatch.setattr(dbo, "MAX_PAGES", 2)
    with pytest.raises(RuntimeError, match="MAX_PAGES"):
        dbo.fetch_deutscheboerse()


def test_deutscheboerse_robots_network_error_raises_real_error(monkeypatch):
    dbo = _dbo(monkeypatch, [_doc(1)], robots_exc=requests.ConnectionError("dns"))
    with pytest.raises(RuntimeError, match="injoignable") as ei:
        dbo.fetch_deutscheboerse()
    assert "BLOQUE" not in str(ei.value)


def test_fidelity_no_luxembourg_country_facet_is_legit_zero(monkeypatch):
    """2026-12-07 : 58 offres dans 11 pays, aucune au Luxembourg => [] (et non une panne)."""
    from sources import fidelity as fid
    facets = [{"facetParameter": "locationMainGroup", "values": [{"facetParameter": "locationCountry", "values": [
        {"descriptor": c, "id": c.lower()} for c in ("China", "Germany", "India", "Japan")]}]}]
    fake_session(monkeypatch, fid, on_post=lambda url, json=None, **k: R({"total": 4, "jobPostings": [], "facets": facets}))
    assert fid.fetch_fidelity() == []
