"""Personio : flux XML public <compte>.jobs.personio.com/xml (robots.txt de l'hôte : aucune interdiction ; un seul appel).

Une offre porte un bureau principal (<office>) et des bureaux additionnels (<additionalOffices>) : elle est gardée si l'un d'eux est
luxembourgeois (« Luxemburg » en allemand). Lève si la racine n'est pas <workzag-jobs>. Lien public : <compte>.jobs.personio.com/job/<id>."""
from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ats_util import clean, get, stages  # noqa: E402
from scope import is_luxembourg  # noqa: E402


def parse_personio(xml_text: str, account: str, entity: str) -> list[dict]:
    try:
        root = ET.fromstring(xml_text.lstrip())
    except ET.ParseError as exc:
        raise RuntimeError(f"Personio {account}: XML invalide") from exc
    if root.tag != "workzag-jobs":
        raise RuntimeError(f"Personio {account}: racine inattendue {root.tag!r} (structure changée ?)")
    out = []
    for p in root.findall("position"):
        jid, name = (p.findtext("id") or "").strip(), clean(p.findtext("name") or "")
        if not jid or not name:
            raise RuntimeError(f"Personio {account}: position sans id/name")
        offices = [(p.findtext("office") or "").strip()] + [(o.text or "").strip() for o in p.findall("additionalOffices/office")]
        lu = next((o for o in offices if o and is_luxembourg(o)), None)
        if lu:
            out.append({"id": jid, "title": name, "location": lu, "url": f"https://{account}.jobs.personio.com/job/{jid}", "entity": entity})
    return out


def list_personio(account: str, entity: str) -> list[dict]:
    return parse_personio(get(f"https://{account}.jobs.personio.com/xml", f"Personio {account}").text, account, entity)


def fetch_personio(account: str, entity: str) -> list[dict]:
    return stages(list_personio(account, entity))


def fetch_mooretk() -> list[dict]:
    return fetch_personio("moore-tk", "Moore TK Luxembourg")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print(fetch_mooretk())
