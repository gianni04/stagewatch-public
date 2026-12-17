"""Tests hors reseau des sources Trustmoore, Mangopay, Swissquote :
stage LU retenu, hors LU / non-stage ecartes, structure cassee -> leve."""
import pytest

from sources import mangopay, swissquote, trustmoore


class R:
    def __init__(self, body="", status=200):
        self.text, self.content, self.status_code = body, body.encode("utf-8"), status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def _get(monkeypatch, mod, resp):
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: resp)


def _item(title, jid, city, country, desc=""):
    return (f"<item><title>{title}</title><description>{desc}</description>"
            f"<link>https://careers.example.com/jobs/{jid}-slug</link>"
            f"<tt:locations><tt:location><tt:name>x</tt:name><tt:city>{city}</tt:city>"
            f"<tt:country>{country}</tt:country></tt:location></tt:locations></item>")


def _rss(*items):
    return ('<?xml version="1.0"?><rss version="2.0" xmlns:tt="https://teamtailor.com/locations"><channel>'
            + "".join(items) + "</channel></rss>")


def _items():
    return [
        _item("Finance Intern", 111, "Luxembourg", "Luxembourg"),
        _item("Compliance Internship", 222, "Amsterdam", "Netherlands", "also Luxembourg office"),
        _item("Legal Account Manager", 333, "Luxembourg", "Luxembourg"),
        _item("Working Student Intern", 444, "Luxembourg", "Luxembourg"),
    ]


@pytest.mark.parametrize("mod,fn,prefix", [(trustmoore, "fetch_trustmoore", "trustmoore"), (mangopay, "fetch_mangopay", "mangopay")])
def test_teamtailor_kept_and_dropped(monkeypatch, mod, fn, prefix):
    _get(monkeypatch, mod, R(_rss(*_items())))
    out = getattr(mod, fn)()
    assert out == [{"id": f"{prefix}-111", "title": "Finance Intern", "location": "Luxembourg",
                    "url": "https://careers.example.com/jobs/111-slug"}]


@pytest.mark.parametrize("mod,fn", [(trustmoore, "fetch_trustmoore"), (mangopay, "fetch_mangopay")])
@pytest.mark.parametrize("body", ["<html>pas un flux</html>", _rss(), _rss("<item><title>x</title></item>"),
                                  _rss("<item><title>Intern</title><link>https://a.com/jobs/1-x</link></item>")])
def test_teamtailor_broken_raises(monkeypatch, mod, fn, body):
    _get(monkeypatch, mod, R(body))
    with pytest.raises(RuntimeError):
        getattr(mod, fn)()


def _card(title, loc, jid):
    return (f'<a class="link--block details js-job-ad-link" href="https://jobs.smartrecruiters.com/Swissquote/{jid}-slug">'
            f'<h4 class="details-title">{title}</h4><p class="details-desc"><span class="spl-me-1">{loc}</span></p></a>')


def _page(*cards):
    return '<html><section id="st-openings">' + "".join(cards) + "</section></html>"


def test_swissquote_kept_and_dropped(monkeypatch):
    _get(monkeypatch, swissquote, R(_page(
        _card("Finance Intern", "Luxembourg, Luxembourg", "744000000000001"),
        _card("Client Service Representative Intern", "Dübendorf, Switzerland", "744000000000002"),
        _card("Client Service Representative", "Luxembourg, Luxembourg", "744000000000003"))))
    out = swissquote.fetch_swissquote()
    assert [j["id"] for j in out] == ["swissquote-744000000000001"]
    assert out[0]["url"].startswith("https://jobs.smartrecruiters.com/Swissquote/")


def test_swissquote_broken_raises(monkeypatch):
    _get(monkeypatch, swissquote, R("<html><div>rien</div></html>"))
    with pytest.raises(RuntimeError):
        swissquote.fetch_swissquote()
    _get(monkeypatch, swissquote, R(_page('<a class="js-job-ad-link" href="/x"><h4>t</h4></a>')))
    with pytest.raises(RuntimeError):
        swissquote.fetch_swissquote()


def test_swissquote_empty_section_ok(monkeypatch):
    _get(monkeypatch, swissquote, R(_page()))
    assert swissquote.fetch_swissquote() == []
