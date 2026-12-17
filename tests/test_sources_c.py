"""Lot 4 / sources C : pour chaque source modifiée, (a) une offre stage LU retenue, (b) structure cassée -> lève,
+ un test ciblé par correctif. HTTP monkeypatché, réponses minimales en ligne, aucun réseau."""
import logging
import urllib.robotparser

import pytest
from bs4 import BeautifulSoup


class Resp:
    def __init__(self, status=200, payload=None, text="", content=None):
        self.status_code, self._payload, self.text = status, payload, text
        self.content = content if content is not None else text.encode("utf-8")
        self.headers = {"Content-Type": "application/json"}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


# ------------------------------------------------------------------ KPMG

def _kpmg_feed(items):
    body = "".join(items)
    return ('<rss xmlns:g="http://base.google.com/ns/1.0"><channel>' + body + "</channel></rss>")


def _kpmg_item(title, jid="1", loc="Luxembourg", link="https://careers.kpmg.lu/job/1"):
    t = f"<title>{title}</title>" if title else ""
    l = f"<link>{link}</link>" if link else ""
    i = f"<g:id>{jid}</g:id>" if jid else ""
    return f"<item>{t}{l}{i}<g:location>{loc}</g:location></item>"


def _kpmg_patch(monkeypatch, feed):
    from sources import kpmg
    monkeypatch.setattr(kpmg.requests, "get", lambda url, **k: Resp(404) if url.endswith("robots.txt") else Resp(200, text=feed))
    return kpmg


def test_kpmg_keeps_lu_internship_plural_and_summer(monkeypatch):
    kpmg = _kpmg_patch(monkeypatch, _kpmg_feed([_kpmg_item("Audit Interns", "1"), _kpmg_item("Summer Analyst 2027", "2"),
                                                _kpmg_item("Tax Manager", "3")]))
    assert [j["id"] for j in kpmg.fetch_kpmg()] == ["1", "2"]


def test_kpmg_all_items_invalid_raises(monkeypatch):
    kpmg = _kpmg_patch(monkeypatch, _kpmg_feed([_kpmg_item("", "1"), _kpmg_item("Intern", "", ), _kpmg_item("Intern", "3", link="")]))
    with pytest.raises(RuntimeError, match="exploitables"):
        kpmg.fetch_kpmg()


# ------------------------------------------------------------------ Nordea

def _nordea_feed(*items):
    return ('<rss xmlns:g="http://base.google.com/ns/1.0"><channel>' + "".join(items) + "</channel></rss>").encode()


def _nordea_item(i, title, loc):
    return (f"<item><title>{title}</title><link>/job/{i}</link><g:id>{i}</g:id>"
            f"<g:location>{loc}</g:location></item>")


def _nordea_patch(monkeypatch, content):
    from sources import nordea
    monkeypatch.setattr(nordea, "_check_robots", lambda s: None)
    monkeypatch.setattr(nordea, "_get_feed", lambda s: content)
    return nordea


def test_nordea_keeps_lu_stage_even_with_other_location_format(monkeypatch):
    nordea = _nordea_patch(monkeypatch, _nordea_feed(
        _nordea_item(1, "Credit Intern", "1 Rue X, LU, L-2220"),
        _nordea_item(2, "Risk Intern", "Kirchberg"),  # format libre : reconnu via scope.is_luxembourg
        _nordea_item(3, "Risk Intern", "Helsinki, FI, 00500")))
    assert sorted(j["id"] for j in nordea.fetch_nordea()) == ["1", "2"]


def test_nordea_located_but_no_lu_fr_recognized_raises(monkeypatch):
    nordea = _nordea_patch(monkeypatch, _nordea_feed(_nordea_item(1, "Risk Intern", "???"), _nordea_item(2, "Analyst", "#42")))
    with pytest.raises(nordea.NordeaFeedError, match="reconnu"):
        nordea.fetch_nordea()


# ------------------------------------------------------------------ Indosuez

def _indo_html(cards, count=None, title="Offres - Pays : Luxembourg / Type de contrat : Stage", container=True):
    n = len(cards) if count is None else count
    inner = (f'<div class="ts-ol-pagination__title">Nombre de resultats : {n} offre(s)</div><ul>' + "".join(cards) + "</ul>")
    body = f'<div id="listing-resultat">{inner}</div>' if container else "<div>rien</div>"
    return BeautifulSoup(f"<html><head><title>{title}</title></head><body>{body}</body></html>", "html.parser")


def _indo_card(i, parts, title="Stage Risk"):
    lis = "".join(f"<li>{p}</li>" for p in parts)
    return (f'<li class="ts-offer-list-item"><a class="ts-offer-list-item__title-link" '
            f'href="/offre-de-emploi/emploi-x_{i}.aspx">{title}</a>'
            f'<ul class="ts-offer-list-item__description">{lis}</ul></li>')


def _indo_patch(monkeypatch, soup):
    from sources import indosuez
    rp = urllib.robotparser.RobotFileParser()
    rp.parse([])
    monkeypatch.setattr(indosuez, "_robots", lambda s: rp)
    monkeypatch.setattr(indosuez, "_get_page", lambda s, rp_, url, params: soup)
    return indosuez


def test_indosuez_keeps_card_even_if_contract_not_first(monkeypatch):
    indosuez = _indo_patch(monkeypatch, _indo_html([_indo_card(11, ["Luxembourg", "Stage"]),
                                                    _indo_card(12, ["Stage", "Luxembourg"])]))
    out = indosuez.fetch_indosuez()
    assert [o["id"] for o in out] == ["indosuez-11", "indosuez-12"]
    assert all(o["location"] == "Luxembourg" for o in out)


def test_indosuez_keeps_unrecognised_place_thanks_to_facets(monkeypatch):
    indosuez = _indo_patch(monkeypatch, _indo_html([_indo_card(13, ["Stage", "Zoneinconnue"])]))
    assert len(indosuez.fetch_indosuez()) == 1


def test_indosuez_missing_container_raises(monkeypatch):
    indosuez = _indo_patch(monkeypatch, _indo_html([], container=False))
    with pytest.raises(RuntimeError, match="container"):
        indosuez.fetch_indosuez()


# ------------------------------------------------------------------ Grant Thornton

def _gt_offer(title, ctype="student_contract", types=("full_time",), country="LU", city="Luxembourg"):
    return ("https://app.skeeled.com/o/" + title.replace(" ", "-"),
            {"information": {"title": {"en": title}, "address": {"country": country, "city": city},
                             "contract": {"type": ctype, "employmentTypes": list(types)}},
             "url": {"canonical": "https://app.skeeled.com/o/" + title.replace(" ", "-")}})


def _gt_patch(monkeypatch, offers):
    from sources import grantthornton as gt
    monkeypatch.setattr(gt, "_load_board_offers", lambda s: offers)
    return gt


def test_gt_internship_typed_full_time_is_kept_but_cdi_excluded(monkeypatch):
    gt = _gt_patch(monkeypatch, [_gt_offer("Audit Intern", ctype="fixed_term", types=("full_time",)),
                                 _gt_offer("Tax Student", ctype="student_contract", types=("full_time",)),
                                 _gt_offer("Senior Intern Lead", ctype="permanent_contract", types=("full_time",)),
                                 _gt_offer("Accountant", ctype="fixed_term", types=("full_time",))])
    assert sorted(r["title"] for r in gt.fetch_grantthornton()) == ["Audit Intern", "Tax Student"]


def test_gt_working_student_full_time_stays_excluded(monkeypatch):
    gt = _gt_patch(monkeypatch, [_gt_offer("Working Student Audit", ctype="fixed_term", types=("full_time",)),
                                 _gt_offer("Audit Intern", ctype="fixed_term", types=("full_time",))])
    assert [r["title"] for r in gt.fetch_grantthornton()] == ["Audit Intern"]


def test_gt_no_address_raises(monkeypatch):
    off = _gt_offer("Audit Intern")
    off[1]["information"]["address"] = None
    gt = _gt_patch(monkeypatch, [off])
    with pytest.raises(RuntimeError, match="aucune offre avec lieu"):
        gt.fetch_grantthornton()


# ------------------------------------------------------------------ Julius Baer

def _jb_patch(monkeypatch, facets_by_site, postings):
    from sources import juliusbaer as jb
    monkeypatch.setattr(jb, "_check_robots", lambda s, p: None)
    monkeypatch.setattr(jb.time, "sleep", lambda s: None)

    def post(session, site, applied, offset, limit):
        if not applied:  # sonde
            return {"jobPostings": [], "total": 3, "facets": facets_by_site[site]}
        return {"jobPostings": postings, "total": len(postings)}
    monkeypatch.setattr(jb, "_post", post)
    return jb


_LU_FACET = [{"facetParameter": "Location_Country", "values": [{"descriptor": "Luxembourg", "id": "abc"}]}]
_NO_LU = [{"facetParameter": "Location_Country", "values": [{"descriptor": "Switzerland", "id": "x"}]}]


def test_juliusbaer_keeps_lu_intern(monkeypatch):
    jb = _jb_patch(monkeypatch, {"External": _LU_FACET, "Internships": _NO_LU},
                   [{"externalPath": "/job/lux/Intern_R1", "title": "Intern Risk", "locationsText": "Luxembourg",
                     "bulletFields": ["R1"]}])
    assert [j["id"] for j in jb.fetch_juliusbaer()] == ["R1"]


def test_juliusbaer_external_without_lu_facet_raises(monkeypatch):
    jb = _jb_patch(monkeypatch, {"External": _NO_LU, "Internships": _NO_LU}, [])
    with pytest.raises(RuntimeError, match="facette Luxembourg absente"):
        jb.fetch_juliusbaer()


# ------------------------------------------------------------------ Langham Hall

def test_langhamhall_skips_posting_without_location_and_duplicates(monkeypatch, caplog):
    from sources import langhamhall as lh
    ok = {"id": 1, "title": "Fund Intern", "url": lh.PUBLIC_PREFIX + "1", "location": {"name": "Luxembourg"}}
    nolocation = {"id": 2, "title": "Intern", "url": lh.PUBLIC_PREFIX + "2"}
    dup = dict(ok)
    monkeypatch.setattr(lh, "_get_postings", lambda: [ok, nolocation, dup])
    with caplog.at_level(logging.WARNING, logger="langhamhall"):
        out = lh.fetch_langhamhall()
    assert [s["id"] for s in out] == ["langhamhall-1"]
    assert "sans location" in caplog.text and "doublon" in caplog.text


def test_langhamhall_no_readable_location_raises(monkeypatch):
    from sources import langhamhall as lh
    monkeypatch.setattr(lh, "_get_postings", lambda: [{"id": 1, "title": "Intern", "url": lh.PUBLIC_PREFIX + "1"}])
    with pytest.raises(RuntimeError, match="aucun lieu"):
        lh.fetch_langhamhall()


# ------------------------------------------------------------------ Natixis

class _NatSession:
    def __init__(self, lu, fr_pages):
        self.headers, self._lu, self._fr = {}, lu, list(fr_pages)

    def post(self, url, params=None, **k):
        if "tax_place" in params:
            return Resp(200, self._lu)
        return Resp(200, self._fr.pop(0) if self._fr else {"data": {"items": [], "total": 99}})

    def close(self):
        pass


def _nat_item(jid, title="Stage Risk", contract=("Stage",)):
    return {"title": title, "job_number": jid, "link": {"url": "/x/" + jid}, "contract": list(contract), "localisation": "Paris"}


def _nat_lu(items):
    return {"data": {"items": items, "total": len(items),
                     "filters": {"list": [{"id": "tax_place", "choices": [{"value": "luxembourg"}]}]}}}


def _nat_patch(monkeypatch, lu, fr_pages):
    from sources import natixis
    monkeypatch.setattr(natixis, "_check_robots", lambda s: None)
    monkeypatch.setattr(natixis.requests, "Session", lambda: _NatSession(lu, fr_pages))
    return natixis


def test_natixis_keeps_lu_stage(monkeypatch):
    natixis = _nat_patch(monkeypatch, _nat_lu([_nat_item("L1")]), [{"data": {"items": [], "total": 0}}])
    assert [s["id"] for s in natixis.fetch_natixis()] == ["L1"]


def test_natixis_france_truncated_raises(monkeypatch):
    # total annoncé 5 mais 1re page n'en livre que 1 puis page vide : pagination tronquée
    natixis = _nat_patch(monkeypatch, _nat_lu([_nat_item("L1")]),
                         [{"data": {"items": [_nat_item("F1")], "total": 5}}, {"data": {"items": [], "total": 5}}])
    with pytest.raises(RuntimeError, match="tronquee"):
        natixis.fetch_natixis()


# ------------------------------------------------------------------ Intesa

def _intesa_patch(monkeypatch, lu_rows, fr_rows=()):
    from sources import intesa
    monkeypatch.setattr(intesa.time, "sleep", lambda s: None)

    def page(session, start, where="Luxembourg"):
        rows = lu_rows if where == "Luxembourg" else list(fr_rows)
        return rows, len(rows)
    monkeypatch.setattr(intesa, "_page", page)
    return intesa


def test_intesa_empty_location_in_lu_list_is_kept_and_plural_stagiaires(monkeypatch):
    intesa = _intesa_patch(monkeypatch, [("1", "Stage Risk", "", "/job/a/1/"),
                                         ("2", "Summer Analyst", "Luxembourg", "/job/b/2/"),
                                         ("3", "Stagiaires Marchés", "Luxembourg", "/job/c/3/"),
                                         ("4", "Analyst", "Luxembourg", "/job/d/4/")])
    out = intesa.fetch_intesa()
    assert sorted(j["id"] for j in out) == ["1", "2", "3"]
    assert next(j for j in out if j["id"] == "1")["location"] == "Luxembourg"


def test_intesa_empty_luxembourg_list_raises(monkeypatch):
    intesa = _intesa_patch(monkeypatch, [])
    with pytest.raises(RuntimeError, match="0 offre"):
        intesa.fetch_intesa()


# ------------------------------------------------------------------ IQ-EQ

def _iq_card(slug, title="Risk Intern", loc="Luxembourg", cls="vacancy-card", with_title=True):
    t = f'<p class="vacancy-card__title">{title}</p>' if with_title else ""
    return (f'<div class="{cls}">{t}<div class="vacancy-card__location"><svg></svg> {loc}</div>'
            f'<a href="https://iqeq.com/careers/vacancies/{slug}/" class="vacancy-card__link">x</a></div>')


def _iq_patch(monkeypatch, html_page):
    from sources import iqeq
    monkeypatch.setattr(iqeq.time, "sleep", lambda s: None)
    monkeypatch.setattr(iqeq.requests, "get", lambda url, **k: Resp(200, text=html_page) if url == iqeq.LIST else Resp(404))
    return iqeq


def test_iqeq_card_with_extra_class_and_plural_summer(monkeypatch):
    iqeq = _iq_patch(monkeypatch, _iq_card("a", "Summer Analyst") + _iq_card("b", "Interns Tax", cls="vacancy-card featured")
                     + _iq_card("c", "Director"))
    assert sorted(j["id"] for j in iqeq.fetch_iqeq()) == ["a", "b"]


def test_iqeq_incomplete_card_raises(monkeypatch):
    iqeq = _iq_patch(monkeypatch, _iq_card("a", with_title=False))
    with pytest.raises(RuntimeError, match="incomplete"):
        iqeq.fetch_iqeq()


# ------------------------------------------------------------------ M&G

def _mg_patch(monkeypatch, postings, detail_status=200):
    from sources import mandg
    monkeypatch.setattr(mandg.time, "sleep", lambda s: None)
    monkeypatch.setattr(mandg.requests, "post", lambda url, **k: Resp(200, {"total": len(postings), "jobPostings": postings}))
    monkeypatch.setattr(mandg.requests, "get", lambda url, **k: Resp(detail_status, {"jobPostingInfo": {}}))
    return mandg


def test_mandg_keeps_lu_summer_intern(monkeypatch):
    mandg = _mg_patch(monkeypatch, [{"externalPath": "/job/lux/Summer-Intern_R123", "title": "Summer Interns", "locationsText": "Luxembourg"}])
    assert [j["id"] for j in mandg.fetch_mandg()] == ["R123"]


def test_mandg_detail_failure_logged_and_all_failed_raises(monkeypatch, caplog):
    mandg = _mg_patch(monkeypatch, [{"externalPath": "/job/x/Intern_R9", "title": "Intern Finance", "locationsText": "2 Locations"}],
                      detail_status=500)
    with caplog.at_level(logging.WARNING, logger="mandg"):
        with pytest.raises(RuntimeError, match="fiches détail ont échoué"):
            mandg.fetch_mandg()
    assert "fiche détail" in caplog.text


def test_mandg_broken_structure_raises(monkeypatch):
    from sources import mandg
    monkeypatch.setattr(mandg.requests, "post", lambda url, **k: Resp(200, {"oops": 1}))
    with pytest.raises(RuntimeError, match="inattendue"):
        mandg.fetch_mandg()


# ------------------------------------------------------------------ Lazard

class _LzSession:
    def __init__(self, item):
        self.headers, self._item = {}, item

    def get(self, url, **k):
        if url.endswith("robots.txt"):
            return Resp(404)
        return Resp(200, {"items": [self._item]})


def _lz_patch(monkeypatch, item):
    from sources import lazard
    monkeypatch.setattr(lazard.requests, "Session", lambda: _LzSession(item))
    return lazard


def _lz_req(i, title, country="LU", loc="Luxembourg"):
    return {"Id": i, "Title": title, "PrimaryLocation": loc, "PrimaryLocationCountry": country}


def test_lazard_keeps_lu_trainee(monkeypatch):
    lazard = _lz_patch(monkeypatch, {"SiteNumber": "LazardStudentCareers", "TotalJobsCount": 2,
                                     "requisitionList": [_lz_req(1, "Trainees Asset Management"), _lz_req(2, "Director", )]})
    assert [j["id"] for j in lazard.fetch_lazard()] == ["1"]


def test_lazard_missing_sitenumber_raises_explicitly(monkeypatch):
    lazard = _lz_patch(monkeypatch, {"TotalJobsCount": 1, "requisitionList": [_lz_req(1, "Intern")]})
    with pytest.raises(RuntimeError, match="SiteNumber absent"):
        lazard.fetch_lazard()


# ------------------------------------------------------------------ Franklin Templeton

def _ft_patch(monkeypatch, jobs, total=None):
    from sources import franklintempleton as ft
    payload = {"refineSearch": {"totalHits": len(jobs) if total is None else total, "data": {"jobs": jobs}}}
    monkeypatch.setattr(ft.requests, "post", lambda url, **k: Resp(200, payload))
    return ft


def _ft_job(seq="S1", jid="J1", title="Investment Intern", country="Luxembourg"):
    d = {"title": title, "country": country, "city": "Luxembourg", "category": "Investments"}
    if seq is not None:
        d["jobSeqNo"] = seq
    if jid is not None:
        d["jobId"] = jid
    return d


def test_ft_keeps_lu_intern_and_skips_job_without_seqno(monkeypatch):
    ft = _ft_patch(monkeypatch, [_ft_job(), _ft_job(seq=None, jid="J2"), _ft_job(seq="S3", jid=None)])
    out = ft.fetch_franklintempleton()
    assert [j["id"] for j in out] == ["J1"] and out[0]["url"].endswith("/job/S1")


def test_ft_zero_total_raises(monkeypatch):
    ft = _ft_patch(monkeypatch, [])
    with pytest.raises(RuntimeError, match="0 offre"):
        ft.fetch_franklintempleton()


def test_ft_all_jobs_unusable_raises(monkeypatch):
    ft = _ft_patch(monkeypatch, [_ft_job(seq=None), _ft_job(seq=None, jid="J2")])
    with pytest.raises(RuntimeError, match="exploitables"):
        ft.fetch_franklintempleton()


def test_nordea_no_lu_fr_in_feed_is_legit_zero(monkeypatch):
    """2026-12-07 : flux « ville, PAYS, cp » sans aucune offre LU/FR (PL, FI, DK...) => [] ; format intact."""
    nordea = _nordea_patch(monkeypatch, _nordea_feed(
        _nordea_item(1, "Risk Intern", "Helsinki, FI, 00500"), _nordea_item(2, "Analyst", "Łódź, PL, 93-281")))
    assert nordea.fetch_nordea() == []


def _ft_two_step(monkeypatch, countries):
    """1er appel (filtre Luxembourg) : 0 offre ; 2e appel (sans filtre) : facette pays du site."""
    from sources import franklintempleton as ft
    calls = []

    def post(url, json=None, **k):
        calls.append(json["selected_fields"])
        if json["selected_fields"]:
            return Resp(200, {"refineSearch": {"totalHits": 0, "data": {"jobs": []}}})
        return Resp(200, {"refineSearch": {"totalHits": 264, "data": {"jobs": [], "aggregations": [
            {"field": "country", "value": countries}]}}})
    monkeypatch.setattr(ft.requests, "post", post)
    return ft


def test_ft_no_luxembourg_on_whole_site_is_legit_zero(monkeypatch):
    ft = _ft_two_step(monkeypatch, {"India": 107, "United States of America": 92, "Poland": 15})
    assert ft.fetch_franklintempleton() == []


def test_ft_zero_filtered_but_luxembourg_in_site_facet_raises(monkeypatch):
    ft = _ft_two_step(monkeypatch, {"India": 107, "Luxembourg": 4, "Poland": 15})
    with pytest.raises(RuntimeError, match="filtre cassé"):
        ft.fetch_franklintempleton()
