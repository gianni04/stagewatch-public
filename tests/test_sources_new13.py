"""Tests hors reseau des sources Capgemini, Generali, LIH : stage LU retenu, non-stage ecarte, structure cassee -> leve.
(Credit Agricole « Stagiaire/Alternant » : point abandonne, le filtre global not_internship() l'ecarte de toute facon.)"""
import pytest

from sources import capgemini, generali, lih


class R:
    def __init__(self, text="", status=200, js=None):
        self.text, self.status_code, self.encoding, self._js = text, status, None, js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._js


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)


def _get(monkeypatch, mod, *resps):
    it = iter(resps)
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: next(it))


# ---------------------------------------------------------------- Capgemini

def _cg(i, title, loc="Bertrange", ct="Permanent", exp="Experienced Professionals"):
    return {"id": i, "title": title, "location": loc, "contract_type": ct, "experience_level": exp,
            "apply_job_url": f"https://apply/{i}", "wp_url": None}


def test_capgemini_internship_kept_others_dropped(monkeypatch):
    data = [_cg("1", "Data Consultant"), _cg("2", "Summer Internship Data", ct="Internship"),
            _cg("3", "Business Analyst", ct="Internship", exp="Students"), _cg("4", "Intern - Paris", loc="Paris"),
            _cg("5", "Consultant CDD", ct="Fixed-term")]
    _get(monkeypatch, capgemini, R(js={"count": 5, "data": data}))
    out = capgemini.fetch_capgemini()
    assert [j["id"] for j in out] == ["2", "3"]
    assert out[0]["title"] == "Summer Internship Data"
    assert out[1]["title"] == "Stage - Business Analyst"
    assert out[1]["url"] == "https://apply/3"


def test_capgemini_broken_raises(monkeypatch):
    _get(monkeypatch, capgemini, R(js={"results": []}))
    with pytest.raises(RuntimeError, match="count/data"):
        capgemini.fetch_capgemini()


def test_capgemini_incomplete_pagination_raises(monkeypatch):
    _get(monkeypatch, capgemini, R(js={"count": 3, "data": [_cg("1", "A")]}), R(js={"count": 3, "data": []}))
    with pytest.raises(RuntimeError, match="annoncées"):
        capgemini.fetch_capgemini()


# ---------------------------------------------------------------- Generali

def _gen(guid, title):
    return (f'<li><a class="download" href="/media/{guid}/x.pdf" target="_blank"><i></i>'
            f'<span>\n  {title}\n </span></a></li>')


G1, G2, G3 = ("aacda63f-175c-49ff-9fee-482b699f689e", "e9bbfef8-9176-48e6-8607-c13fc518d98e",
              "11111111-2222-3333-4444-555555555555")


def test_generali_internship_kept_others_dropped(monkeypatch):
    html = ('<ul class="list-unstyled download-files table">' + _gen(G1, "Legal Counsel Expert")
            + _gen(G2, "Stagiaire Finance") + _gen(G3, "Stage | CDD") + "</ul>")
    _get(monkeypatch, generali, R(html))
    out = generali.fetch_generali()
    assert [j["id"] for j in out] == [G2]
    assert out[0]["location"] == "Howald, Luxembourg"
    assert out[0]["url"] == f"https://www.generali.lu/media/{G2}/x.pdf"


def test_generali_broken_raises(monkeypatch):
    _get(monkeypatch, generali, R("<html><ul class='autre'></ul></html>"))
    with pytest.raises(RuntimeError, match="download-files"):
        generali.fetch_generali()


# ---------------------------------------------------------------- LIH

def _li(ref, title):
    return (f'<li class="ia-block-jobs__list-item"><a class="ia-block-jobs__title" '
            f'href="https://www.lih.lu/en/job/?value={ref}">{title}</a></li>')


def test_lih_internship_kept_across_pages(monkeypatch):
    p1 = ("<ul>" + _li("CT", "Master&#8217;s (M2) Research Internship in Immuno-Oncology (CT)")
          + _li("JA/X", "AI Data Engineer (JA/X)") + "</ul>"
          '<a class="page-numbers" href="https://www.lih.lu/en/jobs/?numpage=2&amp;action=searchJobs">2</a>')
    p2 = ("<ul>" + _li("IPSP", "2 Master&#8217;s Internships in Public Health (IPSP)")
          + _li("CDD", "Research Internship (fixed-term CDD)") + "</ul>"
          '<a class="page-numbers" href="https://www.lih.lu/en/jobs/?numpage=1&amp;action=searchJobs">1</a>')
    _get(monkeypatch, lih, R(p1), R(p2))
    out = lih.fetch_lih()
    assert [j["legacy_ids"] for j in out] == [["CT"], ["IPSP"]]  # id = ref|titre normalise (ref reutilise)
    assert [j["id"].split("|")[0] for j in out] == ["CT", "IPSP"]
    assert out[0]["title"].startswith("Master’s (M2) Research Internship")
    assert out[0]["location"] == "Luxembourg"


def test_lih_broken_raises(monkeypatch):
    _get(monkeypatch, lih, R("<html><div>rien</div></html>"))
    with pytest.raises(RuntimeError, match="LIH"):
        lih.fetch_lih()
