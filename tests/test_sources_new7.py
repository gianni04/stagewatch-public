"""Tests hors reseau : Neuberger Berman, Brookfield, Tarkett (Workday CXS), Loyens & Loeff (WordPress/sitemap).
Stage LU retenu, CDI et hors LU ecartes, structure cassee -> leve."""
import pytest

from sources import brookfield, loyensloeff, neubergerberman, tarkett


class R:
    def __init__(self, text="", body=None, status=200):
        self.text, self._body, self.status_code = text, body, status

    def json(self):
        if self._body is None:
            raise ValueError("pas de JSON")
        return self._body


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)


# ---------------------------------------------------------------- Workday

ROBOTS = "User-agent: *\nAllow: /\nDisallow: /refreshFacet/\n"


def _facets(param="locationCountry", count=3):
    return [{"facetParameter": "locationMainGroup", "values": [
        {"facetParameter": param, "values": [
            {"descriptor": "Luxembourg", "id": "LUID", "count": count},
            {"descriptor": "France", "id": "FRID", "count": 9}]}]}]


def _job(title, loc, req, path=None):
    return {"title": title, "locationsText": loc,
            "externalPath": path or f"/job/{loc}/{title.replace(' ', '-')}_{req}-1", "bulletFields": [req]}


def _install(monkeypatch, mod, postings, facets=None, total_probe=50, robots=None):
    posts = []

    class S:
        def __init__(self):
            self.headers = {}

        def get(self, url, **k):
            return R(ROBOTS if robots is None else robots)

        def post(self, url, json=None, **k):
            posts.append(json)
            if not json["appliedFacets"]:
                return R(body={"total": total_probe, "jobPostings": [], "facets": facets if facets is not None else _facets(count=len(postings))})
            return R(body={"total": len(postings), "jobPostings": postings})

        def close(self):
            pass

    monkeypatch.setattr(mod.requests, "Session", S)
    return posts


WORKDAY = [
    (neubergerberman, "fetch_neubergerberman", "locations"),
    (brookfield, "fetch_brookfield", "locationCountry"),
    (tarkett, "fetch_tarkett", "locationCountry"),
]


@pytest.mark.parametrize("mod,fn,param", WORKDAY)
def test_workday_lu_internship_kept_others_dropped(monkeypatch, mod, fn, param):
    jobs = [
        _job("Summer Intern - Investments", "Luxembourg", "R100"),
        _job("Senior Analyst CDI", "Luxembourg", "R101"),
        _job("Internship Hosingen", "Hosingen", "R102"),
        _job("Apprenti Comptable", "Luxembourg", "R103"),
    ]
    posts = _install(monkeypatch, mod, jobs, facets=_facets(param, 4))
    out = getattr(mod, fn)()
    assert [j["id"] for j in out] == ["R100", "R102"]
    assert out[0]["title"] == "Summer Intern - Investments"
    assert "luxembourg" in out[1]["location"].lower()  # commune inconnue de scope : LU via facette
    assert out[0]["url"].startswith(f"https://{mod.HOST}/{mod.SITE}/job/")
    assert posts[1]["appliedFacets"] == {param: ["LUID"]}  # filtre pays/lieu Luxembourg applique


@pytest.mark.parametrize("mod,fn,param", WORKDAY)
def test_workday_no_stage_is_empty_list(monkeypatch, mod, fn, param):
    _install(monkeypatch, mod, [_job("Manager", "Luxembourg", "R1")], facets=_facets(param, 1))
    assert getattr(mod, fn)() == []


@pytest.mark.parametrize("mod,fn,param", WORKDAY)
def test_workday_broken_raises(monkeypatch, mod, fn, param):
    _install(monkeypatch, mod, [], facets=[{"facetParameter": "x", "values": []}])
    with pytest.raises(RuntimeError, match="facette"):
        getattr(mod, fn)()


@pytest.mark.parametrize("mod,fn,param", WORKDAY)
def test_workday_inconsistent_total_raises(monkeypatch, mod, fn, param):
    _install(monkeypatch, mod, [_job("Intern", "Luxembourg", "R1")], facets=_facets(param, 5))
    with pytest.raises(RuntimeError, match="count de facette"):
        getattr(mod, fn)()


def test_workday_robots_disallow_raises(monkeypatch):
    _install(monkeypatch, brookfield, [], robots="User-agent: *\nDisallow: /brookfield/\n")
    with pytest.raises(RuntimeError, match="robots"):
        brookfield.fetch_brookfield()


def test_workday_req_id_from_path_when_no_bullet(monkeypatch):
    j = {"title": "Intern", "locationsText": "Luxembourg", "externalPath": "/job/Lux/Intern_R2053706-1"}
    _install(monkeypatch, brookfield, [j], facets=_facets("locationCountry", 1))
    assert brookfield.fetch_brookfield()[0]["id"] == "R2053706"


# ---------------------------------------------------------------- Loyens & Loeff

BASE = "https://loyensloeffcareers.com/vacancy-lux"


def _sitemap(*slugs):
    return ('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + "".join(f"<url><loc>{BASE}/{s}</loc></url>" for s in slugs) + "</urlset>")


def _page(title, pid):
    return (f'<html><head><title>{title} - Loyens &amp; Loeff Careers</title></head>'
            f'<body class="wp-singular single postid-{pid} x"><h1>{title}</h1></body></html>')


def _ll(monkeypatch, pages):
    class S:
        def __init__(self):
            self.headers = {}

        def get(self, url, **k):
            if url.endswith("robots.txt"):
                return R("User-agent: *\nDisallow:\n")
            return pages[url] if url in pages else R(status=404)

        def close(self):
            pass

    monkeypatch.setattr(loyensloeff.requests, "Session", S)


def test_ll_lu_internship_kept_others_dropped(monkeypatch):
    sm = _sitemap("", "legal-intern/", "experienced-tax-associate-cdi/", "stage-fiscal-cdi/", "senior-associate-corporate/")
    _ll(monkeypatch, {loyensloeff.SITEMAP: R(sm), f"{BASE}/legal-intern/": R(_page("Legal Intern", 783058))})
    out = loyensloeff.fetch_loyensloeff()
    assert out == [{"id": "legal-intern", "title": "Legal Intern", "location": "Luxembourg",
                    "url": f"{BASE}/legal-intern/", "legacy_ids": ["783058"]}]


def test_ll_id_is_slug_whatever_the_page_exposes(monkeypatch):
    """Le post id WordPress change quand l'offre est re-creee : l'id ne doit pas en dependre (regression : alerte en double)."""
    sm = _sitemap("legal-intern/")
    ids = set()
    for page in (_page("Legal Intern", 785040), _page("Legal Intern", 785081),
                 '<html><head><link rel="shortlink" href="https://x/?p=42"></head><body><h1>Legal Intern</h1></body></html>',
                 "<html><body><h1>Legal Intern</h1></body></html>"):
        _ll(monkeypatch, {loyensloeff.SITEMAP: R(sm), f"{BASE}/legal-intern/": R(page)})
        ids |= {j["id"] for j in loyensloeff.fetch_loyensloeff()}
    assert ids == {"legal-intern"}


def test_ll_broken_sitemap_raises(monkeypatch):
    _ll(monkeypatch, {loyensloeff.SITEMAP: R("<html>pas du xml</html>")})
    with pytest.raises(RuntimeError, match="sitemap"):
        loyensloeff.fetch_loyensloeff()
    _ll(monkeypatch, {loyensloeff.SITEMAP: R("<urlset></urlset>")})
    with pytest.raises(RuntimeError, match="<loc>"):
        loyensloeff.fetch_loyensloeff()


def test_ll_page_without_title_raises(monkeypatch):
    _ll(monkeypatch, {loyensloeff.SITEMAP: R(_sitemap("legal-intern/")), f"{BASE}/legal-intern/": R("<html><body></body></html>")})
    with pytest.raises(RuntimeError, match="titre"):
        loyensloeff.fetch_loyensloeff()
