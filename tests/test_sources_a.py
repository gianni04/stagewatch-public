"""Tests hors réseau des sources A (arcelormittal ... csc) : offre LU retenue, structure cassée -> lève, constats d'audit."""
import json

import pytest
from bs4 import BeautifulSoup

from sources import (advanzia, alterdomus, amazon, apex, arcelormittal, arendt, axa, aztec, bcl, bdo,
                     bearingpoint, bil, blackrock, csc)


class R:
    """Réponse HTTP minimale."""
    def __init__(self, text="", status=200, url="", headers=None, body=None):
        self.status_code, self.text, self.url = status, text, url
        self.content = text.encode() if isinstance(text, str) else text
        self.headers = headers or {}
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError("pas de JSON")
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)

# ---------------------------------------------------------------- arcelormittal

def _am(rid, title, loc="Luxembourg, Luxembourg", cc="LU", sec=None):
    return {"Id": rid, "Title": title, "PrimaryLocation": loc, "PrimaryLocationCountry": cc,
            "secondaryLocations": sec or []}


def test_arcelormittal_trainee_kept_and_stage_kept(monkeypatch):
    page = [_am("1", "Finance Trainee"), _am("2", "Stage Controlling"), _am("3", "Process Engineer Intern"),
            _am("4", "Audit Trainees", "London", "GB")]
    monkeypatch.setattr(arcelormittal, "_search", lambda kw, off: (len(page), page))
    assert sorted(j["id"] for j in arcelormittal.fetch_arcelormittal()) == ["1", "2"]


def test_arcelormittal_broken_raises(monkeypatch):
    monkeypatch.setattr(arcelormittal, "_search", lambda kw, off: (0, []))
    with pytest.raises(RuntimeError, match="0 offre"):
        arcelormittal.fetch_arcelormittal()
    page = [_am("1", "Finance Intern", "London", "GB")]
    monkeypatch.setattr(arcelormittal, "_search", lambda kw, off: (1, page))
    with pytest.raises(RuntimeError, match="aucune offre reconnue"):
        arcelormittal.fetch_arcelormittal()


def test_arcelormittal_secondary_locations():
    sec = [{"Name": "Luxembourg", "CountryCode": "LU"}]
    assert arcelormittal._is_lu(_am("1", "x", "Paris, France", "FR", sec))
    assert not arcelormittal._is_lu(_am("1", "x", "Paris, France", "FR", [{"Name": "Lyon", "CountryCode": "FR"}]))

# ---------------------------------------------------------------- alterdomus

def _ad_patch(monkeypatch, entries, detail):
    monkeypatch.setattr(alterdomus, "_sitemap_entries", lambda s, r, u: entries)
    monkeypatch.setattr(alterdomus, "_job_detail", lambda s, r, u: detail)


def test_alterdomus_lu_fallback_on_slug_and_trainee(monkeypatch):
    e = [{"id": "1", "url": "https://careers.alterdomus.com/en/job/luxembourg/fund-trainee/1/1", "loc": "luxembourg",
          "slug": "fund-trainee"}]
    _ad_patch(monkeypatch, e, {"title": "Fund Trainee", "location": ""})  # lieu JSON-LD vide : repli sur le segment URL
    out = alterdomus._collect(None, None)[1]
    assert [(s["id"], s["location"]) for s in out] == [("1", "Luxembourg")]


def test_alterdomus_broken_sitemap_raises(monkeypatch):
    _ad_patch(monkeypatch, [], {})
    with pytest.raises(RuntimeError, match="aucune offre"):
        alterdomus._collect(None, None)
    e = [{"id": "1", "url": "u", "loc": "london", "slug": "intern"}]
    _ad_patch(monkeypatch, e, {})
    with pytest.raises(RuntimeError, match="aucune offre Luxembourg"):
        alterdomus._collect(None, None)


def test_alterdomus_joblocation_dict(monkeypatch):
    ld = {"@type": "JobPosting", "title": "Intern", "jobLocation": {"address": {"addressLocality": "Luxembourg"}}}
    html = f'<script type="application/ld+json">{json.dumps(ld)}</script>'
    monkeypatch.setattr(alterdomus, "_get", lambda s, r, u: R(html))
    assert alterdomus._job_detail(None, None, "u") == {"title": "Intern", "location": "Luxembourg"}

# ---------------------------------------------------------------- advanzia

def _adv_html(slug="finance-intern", title="Finance Intern", active=True):
    doc = json.dumps({"_id": "a1", "_type": "career", "slug": slug, "title": title, "isActive": active},
                     separators=(",", ":"))
    return "self.__next_f.push([1," + json.dumps(doc) + "])"


def _adv_detail(desc="", country="LU"):
    ld = {"@type": "JobPosting", "title": "Finance Intern", "description": desc, "identifier": {"value": "finance-intern"},
          "jobLocation": {"address": {"addressLocality": "Munsbach", "addressCountry": country}}}
    return f'<script type="application/ld+json">{json.dumps(ld)}</script>'


def test_advanzia_keeps_lu_intern_and_ignores_description(monkeypatch):
    # « alternance » / « CDI » dans la description seule ne doit plus exclure l'offre
    monkeypatch.setattr(advanzia, "_get", lambda u: _adv_html() if u == advanzia.CAREERS_URL
                        else _adv_detail("on ne fait pas d'alternance ni de CDI"))
    out = advanzia.fetch_advanzia()
    assert [s["id"] for s in out] == ["a1"] and out[0]["location"].endswith("Luxembourg")


def test_advanzia_broken_raises(monkeypatch):
    monkeypatch.setattr(advanzia, "_get", lambda u: "<html>rien</html>")
    with pytest.raises(advanzia.AdvanziaError):
        advanzia.fetch_advanzia()

# ---------------------------------------------------------------- amazon

def _amz_job(i, title="Finance Intern", cc="LUX"):
    return {"id_icims": str(i), "title": title, "country_code": cc, "location": "Luxembourg",
            "job_category": "Finance", "job_path": f"/en/jobs/{i}"}


def test_amazon_lu_intern_kept_and_fra_paginated(monkeypatch):
    calls = []

    def page(offset, country="LUX", query=""):
        calls.append((country, query, offset))
        if country == "LUX":
            return 1, [_amz_job(1)]
        return 150, [_amz_job(f"{query}{offset + k}", "Tax Intern", "FRA") for k in range(3)]
    monkeypatch.setattr(amazon, "_page", page)
    out = amazon.fetch_amazon()
    assert any(j["id"] == "1" for j in out) and len(out) == 13
    assert ("FRA", "intern", 100) in calls and ("FRA", "stage", 100) in calls  # 2e page demandée (hits > taille de page)


def test_amazon_broken_raises(monkeypatch):
    monkeypatch.setattr(amazon, "_page", lambda o, c="LUX", q="": (0, []))
    with pytest.raises(RuntimeError, match="0 offre"):
        amazon.fetch_amazon()
    # FRA : liste sans fin (hits énorme, toujours des résultats) -> lève plutôt que tronquer
    monkeypatch.setattr(amazon, "_page",
                        lambda o, c="LUX", q="": (1, [_amz_job(1)]) if c == "LUX" else (10_000, [_amz_job(o)]))
    with pytest.raises(RuntimeError, match="MAX_PAGES"):
        amazon.fetch_amazon()


# ---------------------------------------------------------------- axa

def _nuxt(offers):
    flat = []

    def ref(o):
        idx = len(flat)
        flat.append(None)
        if isinstance(o, dict):
            flat[idx] = {k: ref(v) for k, v in o.items()}
        elif isinstance(o, list):
            flat[idx] = [ref(v) for v in o]
        else:
            flat[idx] = o
        return idx
    ref({"pinia": {"board": {"offers": offers}}})
    return f'<script id="__NUXT_DATA__" type="application/json">{json.dumps(flat)}</script>'


def _axa_offer(i, title="Finance Intern", country="LU"):
    d = {"information": {"title": {"en": title}, "address": {"country": country, "city": "Luxembourg"},
                         "contract": {"employmentTypes": ["internship"]}}, "url": {"canonical": f"https://x/{i}"}}
    if i is not None:
        d["_id"] = i
    return d


def test_axa_stage_kept_and_idless_ignored(monkeypatch):
    html = _nuxt([_axa_offer("o1"), _axa_offer(None), _axa_offer("o3", None)])  # sans _id ignoré ; titre non-str toléré
    monkeypatch.setattr(axa.requests, "get", lambda *a, **k: R(html))
    assert [j["id"] for j in axa.fetch_axa()] == ["o1"]


def test_axa_broken_raises(monkeypatch):
    monkeypatch.setattr(axa.requests, "get", lambda *a, **k: R("<html></html>"))
    with pytest.raises(RuntimeError, match="NUXT_DATA"):
        axa.fetch_axa()
    monkeypatch.setattr(axa.requests, "get", lambda *a, **k: R('<script id="__NUXT_DATA__">{pas du json</script>'))
    with pytest.raises(RuntimeError, match="invalide"):
        axa.fetch_axa()
    monkeypatch.setattr(axa.requests, "get", lambda *a, **k: R(_nuxt([_axa_offer(None), _axa_offer(None)])))
    with pytest.raises(RuntimeError, match="_id"):
        axa.fetch_axa()


# ---------------------------------------------------------------- arendt

def _ar_posting(i, title="Finance Intern", loc="Luxembourg"):
    p = {"externalPath": f"/job/Luxembourg/X_JR{i}", "bulletFields": [f"JR{i}"]}
    if title is not None:
        p["title"] = title
    if loc is not None:
        p["locationsText"] = loc
    return p


def _ar_patch(monkeypatch, postings, facet=True):
    data = {"total": len(postings), "jobPostings": postings,
            "facets": [{"descriptor": "Location", "values": [{"id": arendt.LUX_FACET_ID}]}] if facet else []}
    monkeypatch.setattr(arendt, "_check_robots", lambda s: None)
    monkeypatch.setattr(arendt, "_post_page", lambda s, o: data)


def test_arendt_lu_intern_kept(monkeypatch):
    _ar_patch(monkeypatch, [_ar_posting(1, "Stages Audit"), _ar_posting(2, "Senior Manager")])
    assert [i["id"] for i in arendt.fetch_arendt()] == ["JR1"]


def test_arendt_broken_raises(monkeypatch):
    _ar_patch(monkeypatch, [_ar_posting(1)], facet=False)
    with pytest.raises(arendt.ArendtFeedError, match="facette"):
        arendt.fetch_arendt()


def test_arendt_majority_malformed_raises_minority_tolerated(monkeypatch):
    _ar_patch(monkeypatch, [_ar_posting(1), _ar_posting(2), _ar_posting(3, None)])
    assert [i["id"] for i in arendt.fetch_arendt()] == ["JR1", "JR2"]
    _ar_patch(monkeypatch, [_ar_posting(1), _ar_posting(2, None), _ar_posting(3, None)])
    with pytest.raises(arendt.ArendtFeedError, match="mal formees"):
        arendt.fetch_arendt()
    _ar_patch(monkeypatch, [_ar_posting(1, loc=None), _ar_posting(2, loc=None), _ar_posting(3)])
    with pytest.raises(arendt.ArendtFeedError, match="sans lieu"):
        arendt.fetch_arendt()
    _ar_patch(monkeypatch, [_ar_posting(1, loc=None), _ar_posting(2), _ar_posting(3)])
    assert len(arendt.fetch_arendt()) == 3  # lieu manquant isolé : facette LU côté serveur, offre gardée


# ---------------------------------------------------------------- bil

_BIL_ROBOTS = "User-agent: *\nDisallow: /wp-admin/\nSitemap: https://stayforacareer.com/sitemap_index.xml\n"
_NS = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'


def _bil_offer(title="Stagiaires Finance", classes="post-77 contract_type-fulltime career_location-luxembourg"):
    return f'<html><article class="{classes}"><h1>{title}</h1></article></html>'


class _BilSession:
    def __init__(self, pages):
        self.pages = pages

    def robots_text(self, base):
        return _BIL_ROBOTS

    def get(self, url, allow_redirects=True):
        if url == bil.ENTRY_URL:
            return R(status=302, headers={"Location": "https://stayforacareer.com/careers/"})
        if url in self.pages:
            return R(self.pages[url], url=url)
        return R("", status=404, url=url)


def _bil_patch(monkeypatch, offer_html):
    child = "https://stayforacareer.com/bil_careers-sitemap.xml"
    job = "https://stayforacareer.com/careers/fin-1/"
    pages = {"https://stayforacareer.com/sitemap_index.xml":
             f"<sitemapindex {_NS}><sitemap><loc>{child}</loc></sitemap></sitemapindex>",
             child: f"<urlset {_NS}><url><loc>{job}</loc></url></urlset>", job: offer_html}
    monkeypatch.setattr(bil, "_Session", lambda: _BilSession(pages))
    monkeypatch.setattr(bil, "detail_cache", lambda s, k: {})
    monkeypatch.setattr(bil, "save_detail_cache", lambda s, c: None)


def test_bil_lu_stage_kept_plural_title(monkeypatch):
    _bil_patch(monkeypatch, _bil_offer())
    assert [o["id"] for o in bil.fetch_bil()] == ["bil-77"]  # « Stagiaires » (pluriel) reconnu


def test_bil_broken_page_raises(monkeypatch):
    _bil_patch(monkeypatch, "<html><p>nouveau gabarit</p></html>")
    with pytest.raises(bil.FetchError, match="aucune fiche lisible"):
        bil.fetch_bil()


# ---------------------------------------------------------------- bcl

def _bcl_li(pid, title, code="ST-1/2026", good=True):
    href = f"?fn=bm.jobs.details&projectID={pid}" if good else "?autre=1"
    return f'<li class="list-group-item"><div class="lead">{title}</div><a href="{href}">x</a> Code : {code}</li>'


def _bcl_patch(monkeypatch, lis):
    soup = BeautifulSoup("<ul>" + "".join(lis) + "</ul>", "html.parser")
    detail = BeautifulSoup("<p>Standort : Luxembourg Aufgabengebiet</p>", "html.parser")
    monkeypatch.setattr(bcl, "_get", lambda url: soup if url == bcl.LIST_URL else detail)


def test_bcl_stage_kept(monkeypatch):
    _bcl_patch(monkeypatch, [_bcl_li(1, "STAGIAIRE Risques"), _bcl_li(2, "Economiste", "CDI-9")])
    out = bcl.fetch_bcl()
    assert [o["id"] for o in out] == ["bcl-1"] and out[0]["location"] == "Luxembourg"


def test_bcl_broken_raises_and_majority_unreadable(monkeypatch):
    _bcl_patch(monkeypatch, [])
    with pytest.raises(RuntimeError, match="aucun poste"):
        bcl.fetch_bcl()
    _bcl_patch(monkeypatch, [_bcl_li(1, "STAGIAIRE X"), _bcl_li(2, "a", good=False), _bcl_li(3, "b", good=False)])
    with pytest.raises(RuntimeError, match="cartes illisibles"):
        bcl.fetch_bcl()
    _bcl_patch(monkeypatch, [_bcl_li(1, "STAGIAIRE X"), _bcl_li(2, "STAGIAIRE Y"), _bcl_li(3, "b", good=False)])
    assert len(bcl.fetch_bcl()) == 2  # une carte illisible sur 3 : tolérée


# ---------------------------------------------------------------- blackrock

def _br_sitemap(*paths):
    return "".join(f"<loc>https://careers.blackrock.com/job/{p}</loc>" for p in paths)


def test_blackrock_hyphenated_summer_and_trainee(monkeypatch):
    txt = _br_sitemap("luxembourg/summer-analyst-risk/45831/1", "luxembourg/graduate-trainee-risk/45831/2",
                      "luxembourg/senior-manager/45831/3", "london/summer-analyst-x/45831/4")
    monkeypatch.setattr(blackrock.requests, "get", lambda *a, **k: R(txt))
    assert sorted(j["id"] for j in blackrock.fetch_blackrock()) == ["1", "2"]


def test_blackrock_broken_raises(monkeypatch):
    monkeypatch.setattr(blackrock.requests, "get", lambda *a, **k: R("<html>rien</html>"))
    with pytest.raises(RuntimeError, match="aucune offre"):
        blackrock.fetch_blackrock()


# ---------------------------------------------------------------- bdo

def _bdo_offer(i, title, ctype="student_contract", types=("full_time",), city="Luxembourg", country="LU"):
    return (f"https://app.skeeled.com/offer/{i}",
            {"information": {"title": {"en": title}, "address": {"city": city, "country": country},
                             "contract": {"type": ctype, "employmentTypes": list(types)}},
             "url": {"canonical": f"https://app.skeeled.com/offer/{i}"}})


def test_bdo_fulltime_internship_kept_but_cdi_dropped(monkeypatch):
    offers = [_bdo_offer("a", "Audit Intern", "student_contract", ["full_time"]),
              _bdo_offer("b", "Stagiaire Tax", "other", ["full_time"]),       # signal stage dans le titre
              _bdo_offer("c", "Accountant", "other", ["full_time"]),          # aucun signal stage : CDI
              _bdo_offer("d", "Audit Intern", "permanent_contract", ["full_time"]),
              _bdo_offer("e", "Working student tax", "other", ["full_time"])]  # traitement inchangé : exclu
    monkeypatch.setattr(bdo, "_load_board_offers", lambda s: offers)
    assert sorted(r["id"] for r in bdo.fetch_bdo()) == ["a", "b"]


def test_bdo_broken_raises(monkeypatch):
    class S:
        headers = {}

        def get(self, url, **kw):
            return R("", status=404) if url.endswith("robots.txt") else R("<html>sans nuxt</html>")
    with pytest.raises(RuntimeError, match="NUXT_DATA"):
        bdo._load_board_offers(S())
    monkeypatch.setattr(bdo, "_load_board_offers", lambda s: [_bdo_offer("a", "Intern", city="", country="")])
    with pytest.raises(RuntimeError, match="address"):
        bdo.fetch_bdo()


# ---------------------------------------------------------------- apex

def _apex_posting(i, ok=True):
    p = {"title": "Finance Intern", "externalPath": f"/job/Lux/X_JR-{1000 + i}", "locationsText": "Luxembourg",
         "bulletFields": [f"JR-{1000 + i}"]}
    if not ok:
        del p["locationsText"]
    return p


def _apex_patch(monkeypatch, postings, facets=True):
    class S:
        def close(self):
            pass
    fac = [{"facetParameter": "locationCountry",
            "values": [{"descriptor": "Luxembourg", "id": "lu1", "count": len(postings)}]}]

    def post(session, applied, offset, limit):
        return {"total": len(postings) if applied else 0, "jobPostings": postings if applied else [],
                "facets": fac if facets else []}
    monkeypatch.setattr(apex, "_session", lambda: S())
    monkeypatch.setattr(apex, "_check_robots", lambda s, p: None)
    monkeypatch.setattr(apex, "_post_jobs", post)


def test_apex_lu_intern_kept(monkeypatch):
    _apex_patch(monkeypatch, [_apex_posting(1)])
    assert [s["id"] for s in apex.fetch_apex()] == ["JR-1001"]


def test_apex_broken_and_majority_malformed_raise(monkeypatch):
    _apex_patch(monkeypatch, [_apex_posting(1)], facets=False)
    with pytest.raises(RuntimeError, match="facette"):
        apex.fetch_apex()
    _apex_patch(monkeypatch, [_apex_posting(1), _apex_posting(2), _apex_posting(3, ok=False)])
    assert len(apex.fetch_apex()) == 2  # 1/3 mal formée : tolérée
    _apex_patch(monkeypatch, [_apex_posting(1), _apex_posting(2, ok=False), _apex_posting(3, ok=False)])
    with pytest.raises(RuntimeError, match="mal formees"):
        apex.fetch_apex()


# ---------------------------------------------------------------- aztec

def _az_xml(*slugs):
    base = f"https://{aztec.HOST}/External/job/"
    return (f"<urlset {_NS}>" + "".join(f"<url><loc>{base}{s}</loc></url>" for s in slugs) + "</urlset>").encode()


def _az_patch(monkeypatch, xml):
    monkeypatch.setattr(aztec, "_load_robots", lambda h: [])
    monkeypatch.setattr(aztec, "_get_allowed", lambda u, r: xml)


def test_aztec_lu_intern_kept(monkeypatch):
    _az_patch(monkeypatch, _az_xml("Luxembourg/Finance-Intern_R1", "Luxembourg/Manager_R2", "London/Intern_R3"))
    assert [j["id"] for j in aztec.fetch_aztec()] == ["aztec-R1"]


def test_aztec_broken_raises_odd_url_tolerated(monkeypatch):
    _az_patch(monkeypatch, b"<html>pas du xml")
    with pytest.raises(aztec.AztecError, match="XML invalide"):
        aztec.fetch_aztec()
    odd = f"<urlset {_NS}><url><loc>https://{aztec.HOST}/External/autre</loc></url></urlset>".encode()
    _az_patch(monkeypatch, odd)
    with pytest.raises(aztec.AztecError, match="inattendues"):
        aztec.fetch_aztec()
    good = _az_xml("Luxembourg/Finance-Intern_R1", "Luxembourg/Audit-Intern_R4")
    _az_patch(monkeypatch, good.replace(
        b"</urlset>", f"<url><loc>https://{aztec.HOST}/External/autre</loc></url></urlset>".encode()))
    assert len(aztec.fetch_aztec()) == 2


# ---------------------------------------------------------------- bearingpoint

def _bp_item(i, country="LU", title="Finance Intern"):
    return {"title": title, "url": f"{bearingpoint.BASE}/jobs/{i}-x",
            "_jobposting": {"jobLocation": {"address": {"addressCountry": country}}, "description": "<p>texte</p>"}}


def _bp_patch(monkeypatch, items):
    monkeypatch.setattr(bearingpoint, "_get_feed", lambda s: items)


def test_bearingpoint_lu_intern_kept_and_odd_item_tolerated(monkeypatch):
    _bp_patch(monkeypatch, [_bp_item(1), _bp_item(2, "FR"), _bp_item(3), {"title": "", "url": "", "_jobposting": {}}])
    assert [s["id"] for s in bearingpoint.fetch_bearingpoint()] == ["bearingpoint-lu-1", "bearingpoint-lu-3"]


def test_bearingpoint_broken_raises(monkeypatch):
    _bp_patch(monkeypatch, [_bp_item(1), {"x": 1}, {"y": 2}])
    with pytest.raises(bearingpoint.BearingPointError, match="illisibles"):
        bearingpoint.fetch_bearingpoint()
    _bp_patch(monkeypatch, [_bp_item(1, "FR")])
    with pytest.raises(bearingpoint.BearingPointError, match="0 offre LU"):
        bearingpoint.fetch_bearingpoint()


# ---------------------------------------------------------------- csc

class _CscSession:
    def __init__(self, rows):
        self.rows, self.headers = rows, {}

    def get(self, url, **kw):
        if url.endswith("robots.txt"):
            return R("", status=404)
        return R(body={"items": [{"TotalJobsCount": len(self.rows), "requisitionList": self.rows}]})


def _csc_row(i, title="Finance Intern", loc="Luxembourg", cc="LU"):
    return {"Id": i, "Title": title, "PrimaryLocation": loc, "PrimaryLocationCountry": cc}


def test_csc_lu_kept_plural_and_country_missing_fallback(monkeypatch):
    rows = [_csc_row(1, "Stages Corporate Services"), _csc_row(2, "Trainees Fund Admin", "Munsbach", ""),
            _csc_row(3, "Manager", "Luxembourg"), _csc_row(4, "Intern", "Amsterdam", "NL")]
    monkeypatch.setattr(csc.requests, "Session", lambda: _CscSession(rows))
    assert sorted(j["id"] for j in csc.fetch_csc()) == ["1", "2"]


def test_csc_broken_raises(monkeypatch):
    monkeypatch.setattr(csc.requests, "Session", lambda: _CscSession([]))
    with pytest.raises(RuntimeError, match="0 offre"):
        csc.fetch_csc()
    monkeypatch.setattr(csc.requests, "Session", lambda: _CscSession([{"Id": 1, "Title": "Intern"}]))
    with pytest.raises(RuntimeError, match="aucun pays"):
        csc.fetch_csc()


def test_bil_entry_is_careers_site_not_dead_bil_com_page():
    """2026-12-07 : bil.com/en/BIL-group/careers redirige vers /en/404 (interdit par robots) apres la refonte du site."""
    from urllib.parse import urlsplit
    assert urlsplit(bil.ENTRY_URL).netloc in bil.ALLOWED_HOSTS


def test_bcl_code_label_kennziffer(monkeypatch):
    """2026-12-07 : la liste PERSIS affiche « Kennziffer : ST-3/2026 » au lieu de « Code : ... »."""
    li = ('<li class="list-group-item"><div class="lead">Economiste</div>'
          '<a href="?fn=bm.jobs.details&projectID=9">x</a> Kennziffer : ST-3/2026 Stellenangebot vom : 13.10.2026</li>')
    _bcl_patch(monkeypatch, [li])
    assert [o["id"] for o in bcl.fetch_bcl()] == ["bcl-9"]  # retenu via le code ST-, titre sans mot « stage »
