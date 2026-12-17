"""Tests hors reseau des sources UBP, Vodafone, Zurich :
stage LU retenu, CDI / hors LU ecartes, structure cassee -> leve."""
import pytest

from sources import ubp, vodafone, zurich


class R:
    def __init__(self, text="", body=None, status=200):
        self.text, self._body, self.status_code = text, body, status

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


# ---------------------------------------------------------------- UBP

def _req(i, title, loc="Luxembourg", country="LU"):
    return {"Id": str(i), "Title": title, "PrimaryLocation": loc, "PrimaryLocationCountry": country}


def _ubp(monkeypatch, reqs, total=None):
    body = {"items": [{"TotalJobsCount": len(reqs) if total is None else total, "requisitionList": reqs}]}

    def fake_get(self, url, **kw):
        return R("", status=404) if url.endswith("robots.txt") else R(body=body)
    monkeypatch.setattr(ubp.requests.Session, "get", fake_get)


def test_ubp_lu_intern_kept_others_dropped(monkeypatch):
    _ubp(monkeypatch, [
        _req(1, "Internship (6 months) - Risk"),
        _req(2, "Internal Auditor (M/F/X)"),
        _req(3, "Credit Officer, CDI"),
        _req(4, "Internship (6 months) - Compliance", "Geneva, Switzerland", "CH"),
    ])
    out = ubp.fetch_ubp()
    assert [j["id"] for j in out] == ["1"]
    assert out[0]["url"].endswith("/sites/CX_1/job/1")


def test_ubp_internal_only_returns_empty(monkeypatch):
    _ubp(monkeypatch, [_req(2, "Internal Auditor (M/F/X)")])
    assert ubp.fetch_ubp() == []


def test_ubp_broken_raises(monkeypatch):
    def fake_get(self, url, **kw):
        return R("", status=404) if url.endswith("robots.txt") else R(body={"items": [{"foo": 1}]})
    monkeypatch.setattr(ubp.requests.Session, "get", fake_get)
    with pytest.raises(RuntimeError, match="schema"):
        ubp.fetch_ubp()


def test_ubp_zero_offers_raises(monkeypatch):
    _ubp(monkeypatch, [], total=0)
    with pytest.raises(RuntimeError, match="0 offre"):
        ubp.fetch_ubp()


# ---------------------------------------------------------------- Vodafone

def _pos(i, name, loc="Luxembourg, Luxembourg", std="Luxembourg City, Luxembourg District, LU"):
    return {"id": i, "displayJobId": str(1000 + i), "name": name, "location": loc, "locations": [loc],
            "standardizedLocations": [std], "positionUrl": f"/careers/job/{i}"}


def _vf(monkeypatch, positions, count=None):
    body = {"data": {"positions": positions, "count": len(positions) if count is None else count}}
    monkeypatch.setattr(vodafone.requests, "get", lambda *a, **k: R(body=body))


def test_vodafone_lu_internship_kept_others_dropped(monkeypatch):
    _vf(monkeypatch, [
        _pos(1, "Procurement Internship"),
        _pos(2, "Category Manager"),
        _pos(3, "Internship Sales", "Trier, Germany", "TR, RP, DE"),
        _pos(4, "Ausbildung zum IT-Systemelektroniker", "Luxembourg, Luxembourg"),
    ])
    out = vodafone.fetch_vodafone()
    assert [j["id"] for j in out] == ["1001"]
    assert out[0]["url"] == "https://jobs.vodafone.com/careers/job/1"


def test_vodafone_broken_raises(monkeypatch):
    monkeypatch.setattr(vodafone.requests, "get", lambda *a, **k: R(body={"data": {"items": []}}))
    with pytest.raises(RuntimeError, match="positions"):
        vodafone.fetch_vodafone()


# ---------------------------------------------------------------- Zurich

def _row(jid, title, loc="Luxembourg, LU"):
    return (f'<tr class="data-row"><td><span class="jobTitle hidden-phone">'
            f'<a href="/job/Luxembourg-X/{jid}/" class="jobTitle-link">{title}</a></span></td>'
            f'<td><span class="jobLocation">\n   {loc}\n </span></td></tr>')


def _page(*rows):
    return ('<html><span class="paginationLabel">Results <b>1 - %d</b> of <b>%d</b></span><table>%s</table></html>'
            % (len(rows), len(rows), "".join(rows)))


def _z(monkeypatch, text, status=200):
    monkeypatch.setattr(zurich.requests.Session, "get", lambda self, *a, **k: R(text, status=status))


def test_zurich_lu_internship_kept_others_dropped(monkeypatch):
    _z(monkeypatch, _page(
        _row(11, "Actuarial Internship (m/f/d)"),
        _row(12, "Chief Risk Officer"),
        _row(13, "Internship Finance", "Zurich, CH"),
        _row(14, "Stage CDD Finance")))
    out = zurich.fetch_zurich()
    assert [j["id"] for j in out] == ["11"]
    assert out[0]["url"] == "https://www.careers.zurich.com/job/Luxembourg-X/11/"


def test_zurich_noresults_returns_empty(monkeypatch):
    _z(monkeypatch, '<html><div id="noresults" class="alert">There are currently no open positions</div></html>')
    assert zurich.fetch_zurich() == []


def test_zurich_broken_raises(monkeypatch):
    _z(monkeypatch, "<html><div class='x'>rien</div></html>")
    with pytest.raises(RuntimeError, match="noresults"):
        zurich.fetch_zurich()
