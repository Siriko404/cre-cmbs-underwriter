"""Load the s.6 policy table, read thresholds, project assumption rows."""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import paths, rows

SOURCE = "data/cre_policy.json"


def load(path: Path | None = None) -> dict:
    if path is None:
        path = paths.skill_root() / "data" / "cre_policy.json"
    return json.loads(Path(path).read_text(encoding="utf-8"))


def value(pol: dict, dotted: str) -> Decimal:
    node = pol
    for part in dotted.split("."):
        node = node[part]
    if isinstance(node, dict):
        node = node["value"]
    return Decimal(str(node))


def _decimal(text) -> Decimal | None:
    try:
        number = Decimal(str(text))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _unit(dotted: str) -> str:
    if "_bp" in dotted:
        return "bp"
    if "months" in dotted:
        return "months"
    if "years" in dotted:
        return "years"
    if "dscr" in dotted or "debt_yield" in dotted:
        return "x"
    return "ratio"


def data_rows(pol: dict, as_of: str) -> list[dict]:
    result: list[dict] = []

    def add(dotted: str, number: Decimal, label: str) -> None:
        result.append(rows.data_row(
            "policy_" + dotted.replace(".", "_"), number, _unit(dotted),
            "assumption", SOURCE, dotted, label, as_of,
        ))

    def walk(node, prefix: str) -> None:
        if isinstance(node, dict):
            for key, item in node.items():
                if key.startswith("_"):
                    continue
                dotted = prefix + "." + key if prefix else key
                if (isinstance(item, dict) and "value" in item
                        and isinstance(item["value"], str)):
                    number = _decimal(item["value"])
                    if number is not None:
                        add(dotted, number, item.get("label", ""))
                elif isinstance(item, (dict, list)):
                    walk(item, dotted)
                elif isinstance(item, str):
                    number = _decimal(item)
                    if number is not None:
                        add(dotted, number, "")
        elif isinstance(node, list):
            for index, item in enumerate(node):
                child = "{0}_{1}".format(prefix, index)
                if isinstance(item, (dict, list)):
                    walk(item, child)
                elif isinstance(item, str):
                    number = _decimal(item)
                    if number is not None:
                        add(child, number, "")

    walk(pol, "")
    return result
