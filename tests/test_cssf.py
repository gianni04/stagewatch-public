"""Recoupement CSSF/IFM (2026-12) : registre et message vide SuccessFactors portugais. Aucun réseau."""
import ast
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import bank_sources  # noqa: E402
from sources import ats_successfactors  # noqa: E402

NEW = ("Lloyds Bank Corporate Markets Luxembourg", "BHW Bausparkasse Luxembourg", "Novo Banco Luxembourg")


def test_registry_keys_unique_and_present():
    src = open(bank_sources.__file__, encoding="utf-8").read()
    keys = []
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Dict):
            keys += [k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
    assert len(keys) == len(set(keys))
    assert all(k in keys for k in NEW)


def test_novobanco_empty_message():
    pt = "Atualmente, não existem posições abertas correspondentes. As mais recentes oportunidades..."
    assert ats_successfactors.parse_successfactors(pt, "h", "N") == ([], None, 0)
