"""Offres signalées AVANT publication (scan par numéro, sondage Oracle) : {source: [ids]} dans config/prepub_alerted.json.

Ces ids ne sont PAS dans banks_known.json : quand l'offre arrive dans la liste publique, banks_scanner envoie UNE
carte « maintenant publiée » (au lieu d'une carte « nouvelle offre » banale), puis retire l'id d'ici.
La source est la clé de banks_known.json (« Edmond de Rothschild »...) ou, sans entrée dans banks_known, le nom de la cible."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from notify_telegram import atomic_write, load_state
import json

PREPUB_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "prepub_alerted.json")


def _load() -> dict:
    return load_state(PREPUB_FILE, {}, lambda d: isinstance(d, dict) and all(isinstance(v, list) for v in d.values()))


def has(source: str, jid) -> bool:
    return str(jid) in {str(x) for x in _load().get(source, [])}


def ids(source: str) -> set:
    return {str(x) for x in _load().get(source, [])}


def add(source: str, ids) -> None:
    d = _load()
    d[source] = sorted({str(x) for x in d.get(source, [])} | {str(x) for x in ids})
    atomic_write(PREPUB_FILE, json.dumps(d, indent=1, ensure_ascii=False))


def discard(source: str, ids) -> None:
    d = _load()
    left = sorted({str(x) for x in d.get(source, [])} - {str(x) for x in ids})
    if left == sorted(str(x) for x in d.get(source, [])):
        return
    d[source] = left
    if not left:
        del d[source]
    atomic_write(PREPUB_FILE, json.dumps(d, indent=1, ensure_ascii=False))
