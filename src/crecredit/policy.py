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


def data_rows(pol: dict, as_of: str) -> list[dict]:
    result: list[dict] = []

    def add(dotted: str, number: Decimal, label: str) -> None:
        result.append(rows.data_row(
            "policy_" + dotted.replace(".", "_"), number, "", "assumption",
            SOURCE, dotted, label, as_of,
        ))

    def walk(node: dict, prefix: str) -> None:
        for key, item in node.items():
            if key.startswith("_"):
                continue
            dotted = prefix + "." + key if prefix else key
            if isinstance(item, dict):
                if "value" in item:
                    number = _decimal(item["value"])
                    if number is not None:
                        add(dotted, number, item.get("label", ""))
                else:
                    walk(item, dotted)
            elif isinstance(item, str):
                number = _decimal(item)
                if number is not None:
                    add(dotted, number, "")

    walk(pol, "")
    return result
