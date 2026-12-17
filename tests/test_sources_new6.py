"""Tests hors reseau des sources Workday Blackstone, SS&C, Capital Group, Apollo :
stage LU retenu, CDI / hors LU ecartes, structure cassee -> leve."""
import pytest

from sources import apollo, blackstone, capitalgroup, ssc

MODS = [
    (blackstone, "fetch_blackstone"),
    (ssc, "fetch_ssc"),
    (capitalgroup, "fetch_capitalgroup"),
    (apollo, "fetch_apollo"),
]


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


def _job(title, loc, ident, slug="x"):
    return {"title": title, "externalPath": f"/job/{loc.replace(' ', '-')}/{slug}_{ident}",
            "locationsText": loc, "bulletFields": [ident]}


def _patch(monkeypatch, mod, pages, robots=R("User-agent: *\nDisallow: /refreshFacet/\n")):
    """pages : liste de jobPostings renvoyes en un seul total (pagination geree par offset)."""
    monkeypatch.setattr(mod.requests.Session, "get", lambda self, *a, **k: robots)

    def post(self, url, json=None, **k):
        off, lim = json["offset"], json["limit"]
        total = len(pages) if json["searchText"] else 5
        return R(body={"total": total if off == 0 else 0, "jobPostings": pages[off:off + lim]})

    monkeypatch.setattr(mod.requests.Session, "post", post)


@pytest.mark.parametrize("mod,fn", MODS)
def test_lu_internship_kept_cdi_and_non_lu_dropped(monkeypatch, mod, fn):
    pages = [
        _job("Finance Intern", "Luxembourg", "R1001"),
        _job("Finance Intern", "London", "R1002"),
        _job("Senior Analyst", "Luxembourg", "R1003"),
        _job("Stage CDI Operations", "Luxembourg", "R1004"),
        _job("Summer Internship", "2 Locations", "R1005", slug="Summer-Internship-Luxembourg"),
    ]
    _patch(monkeypatch, mod, pages)
    out = getattr(mod, fn)()
    assert sorted(j["id"] for j in out) == ["R1001", "R1005"]
    assert all(j["url"].startswith("https://" + mod.HOST) and "/job/" in j["url"] for j in out)
    assert out[0]["title"] == "Finance Intern"


@pytest.mark.parametrize("mod,fn", MODS)
def test_pagination_collects_all_pages(monkeypatch, mod, fn):
    pages = [_job(f"Intern {i}", "Luxembourg", f"R{2000 + i}") for i in range(45)]
    _patch(monkeypatch, mod, pages)
    assert len(getattr(mod, fn)()) == 45  # ids dedupliques entre sites


@pytest.mark.parametrize("mod,fn", MODS)
def test_broken_structure_raises(monkeypatch, mod, fn):
    monkeypatch.setattr(mod.requests.Session, "get", lambda self, *a, **k: R("", status=404))
    monkeypatch.setattr(mod.requests.Session, "post", lambda self, *a, **k: R(body={"jobs": []}))
    with pytest.raises(RuntimeError, match="schema"):
        getattr(mod, fn)()


@pytest.mark.parametrize("mod,fn", MODS)
def test_inconsistent_total_raises(monkeypatch, mod, fn):
    monkeypatch.setattr(mod.requests.Session, "get", lambda self, *a, **k: R("", status=404))
    monkeypatch.setattr(mod.requests.Session, "post",
                        lambda self, url, json=None, **k: R(body={"total": 3, "jobPostings": [_job("Intern", "Luxembourg", "R3001")]})
                        if json["offset"] == 0 else R(body={"total": 0, "jobPostings": []}))
    with pytest.raises(RuntimeError, match="page vide"):
        getattr(mod, fn)()


@pytest.mark.parametrize("mod,fn", MODS)
def test_zero_without_lu_is_valid_but_empty_site_raises(monkeypatch, mod, fn):
    monkeypatch.setattr(mod.requests.Session, "get", lambda self, *a, **k: R("", status=404))
    # recherche LU vide mais site non vide -> [] legitime
    monkeypatch.setattr(mod.requests.Session, "post",
                        lambda self, url, json=None, **k: R(body={"total": 0 if json["searchText"] else 9, "jobPostings": []}))
    assert getattr(mod, fn)() == []
    # site entierement vide -> anomalie
    monkeypatch.setattr(mod.requests.Session, "post", lambda self, *a, **k: R(body={"total": 0, "jobPostings": []}))
    with pytest.raises(RuntimeError, match="0 offre"):
        getattr(mod, fn)()


@pytest.mark.parametrize("mod,fn", MODS)
def test_robots_disallow_raises(monkeypatch, mod, fn):
    _patch(monkeypatch, mod, [], robots=R("User-agent: *\nDisallow: /wday/\n"))
    with pytest.raises(RuntimeError, match="robots"):
        getattr(mod, fn)()


@pytest.mark.parametrize("mod,fn", MODS)
def test_multi_location_kept_and_in_scope(monkeypatch, mod, fn):
    import banks_scanner
    pages = [{"title": "Summer Internship", "externalPath": "/job/Luxembourg/Summer-Internship_R4001",
              "locationsText": "2 Locations", "bulletFields": ["R4001"]}]
    _patch(monkeypatch, mod, pages)
    out = getattr(mod, fn)()
    assert len(out) == 1 and "Luxembourg" in out[0]["location"]
    assert banks_scanner.job_in_scope(out[0])
