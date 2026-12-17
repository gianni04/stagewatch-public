"""Sources DZ Privatbank, Encevo et POST : hors reseau (sitemaps minimaux en ligne)."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
from sources import dzprivatbank, encevo, post  # noqa: E402


class Resp:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


def _sitemap(mod, monkeypatch, urls):
    xml = "<urlset>" + "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>"
    monkeypatch.setattr(mod.requests, "get", lambda *a, **k: Resp(xml))


# --- DZ Privatbank ----------------------------------------------------------

DZ = "https://jobs.dz-privatbank.com"


def test_dz_keeps_lu_praktikant(monkeypatch):
    _sitemap(dzprivatbank, monkeypatch, [f"{DZ}/job/Strassen-Praktikant-Risikomanagement-%28mwd%29/1452139333/"])
    assert dzprivatbank.fetch_dzprivatbank() == [{
        "id": "1452139333", "title": "Praktikant Risikomanagement (mwd)", "location": "Strassen",
        "url": f"{DZ}/job/Strassen-Praktikant-Risikomanagement-%28mwd%29/1452139333/"}]


def test_dz_broken_structure_raises(monkeypatch):
    _sitemap(dzprivatbank, monkeypatch, [f"{DZ}/search/?q=praktikant"])
    with pytest.raises(RuntimeError):
        dzprivatbank.fetch_dzprivatbank()


def test_dz_drops_werkstudent_trainee_and_non_lu(monkeypatch):
    _sitemap(dzprivatbank, monkeypatch, [
        f"{DZ}/job/Strassen-Werkstudent-Controlling-%28mwd%29/1/",
        f"{DZ}/job/Strassen-Trainee-Private-Banking-%28mwd%29/2/",
        f"{DZ}/job/Strassen-Duales-Studium-Praktikum-%28mwd%29/3/",
        f"{DZ}/job/Frankfurt-Praktikant-Kapitalmarkt-Compliance-%28mwd%29/4/",
        f"{DZ}/job/Strassen-PraktikantWerkstudent-VerwaltungServices-%28mwd%29/5/",
        f"{DZ}/job/Strassen-Pflichtpraktikum-Risikomanagement-%28mwd%29/6/"])
    # « Trainee » = programme chez DZ (local) ; « PraktikantWerkstudent » exclu par la règle centrale (Werkstudent) ; Pflichtpraktikum gagné
    assert [j["id"] for j in dzprivatbank.fetch_dzprivatbank()] == ["6"]


# --- Encevo -----------------------------------------------------------------

EN = "https://jobs.encevo.eu"


def test_encevo_keeps_lu_internship(monkeypatch):
    u = f"{EN}/Encevo/job/Esch-sur-Alzette-Internship-in-Compliance-%28mfn%29/1437565833/"
    _sitemap(encevo, monkeypatch, [u])
    assert encevo.fetch_encevo() == [{"id": "1437565833", "title": "Internship in Compliance (mfn)",
                                      "location": "Esch-sur-Alzette", "url": u}]


def test_encevo_broken_structure_raises(monkeypatch):
    _sitemap(encevo, monkeypatch, [f"{EN}/Encevo/search/?q=intern"])
    with pytest.raises(RuntimeError):
        encevo.fetch_encevo()


def test_encevo_dedups_variants_and_drops_non_internship(monkeypatch):
    _sitemap(encevo, monkeypatch, [
        f"{EN}/Encevo/job/Esch-sur-Alzette-Internship-in-Compliance-(mfn)/1437566033/",
        f"{EN}/Encevo/job/Esch-sur-Alzette-Internship-in-Compliance-(mfn)/1437565933/",
        f"{EN}/Encevo/job/Esch-sur-Alzette-Internship-in-Compliance-(mfn)-Appr/1437565000/",
        f"{EN}/Enovos/job/Schlindermanderscheid-Business-Analyst-Internship-(mfn)-CDD/826348001/",
        f"{EN}/Enovos/job/Schlindermanderscheid-Business-Analyst-Internship-(mfn)-Befr/826347901/",
        f"{EN}/Creos/job/Luxembourg-Project-Manager-(mfn)/5/",
        f"{EN}/Creos/job/Berlin-Internship-Energy-(mfn)/6/"])
    out = encevo.fetch_encevo()
    # variante sans suffixe d'abord (meme si son id est plus grand), puis plus petit id parmi les suffixees
    assert sorted(j["id"] for j in out) == ["1437565933", "826347901"]
    assert {j["title"] for j in out} == {"Internship in Compliance (mfn)", "Business Analyst Internship (mfn)"}


# --- POST -------------------------------------------------------------------

PO = "https://careers.postgroup.lu"


def test_post_keeps_lu_stagiaire(monkeypatch):
    u = f"{PO}/job/Luxembourg-Stagiaire-Droit-(7807)/1428587033/"
    _sitemap(post, monkeypatch, [u])
    assert post.fetch_post() == [{"id": "1428587033", "title": "Stagiaire Droit (7807)",
                                  "location": "Luxembourg", "url": u}]


def test_post_broken_structure_raises(monkeypatch):
    _sitemap(post, monkeypatch, [f"{PO}/go/Jobs/1/"])
    with pytest.raises(RuntimeError):
        post.fetch_post()


def test_post_international_is_not_internship(monkeypatch):
    _sitemap(post, monkeypatch, [
        f"{PO}/job/Luxembourg-DEEP-International-Account-Manager-M2MIOT-Connectivity/1/",
        f"{PO}/job/Luxembourg-Auditeur-IT/2/",
        f"{PO}/job/Luxembourg-Stagiaire-RH-(Recrutement-Formation)-(7768)/3/"])
    assert [j["id"] for j in post.fetch_post()] == ["3"]
