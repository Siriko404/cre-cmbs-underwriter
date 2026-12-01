"""RFC 4180 data/calcs CSV reader/writer (UTF-8, LF, header, given row order)."""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

from .rows import fmt_decimal

DATA_COLUMNS = ["id", "value", "unit", "class", "source", "locator", "quote", "as_of"]
CALCS_COLUMNS = ["id", "value", "unit", "formula", "inputs", "policy_line", "note"]


def write_data(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(DATA_COLUMNS)
        for row in rows:
            value = row.get("value")
            if value is None or isinstance(value, Decimal):
                value = fmt_decimal(value)
            writer.writerow([
                row.get("id", ""), value, row.get("unit", ""),
                row.get("class", ""), row.get("source", ""),
                row.get("locator", ""), row.get("quote", ""),
                row.get("as_of", ""),
            ])


def write_calcs(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(CALCS_COLUMNS)
        for row in rows:
            if row.get("kind") == "note":
                value, formula, inputs, note_text = (
                    "", "", ";".join(row.get("refs", [])), row.get("text", "")
                )
            else:
                value = fmt_decimal(row.get("value"))
                formula = row.get("formula", "")
                inputs = ";".join(row.get("inputs", []))
                note_text = str(row.get("note") or row.get("text") or "")
            writer.writerow([
                row.get("id", ""), value, row.get("unit", ""), formula,
                inputs, row.get("policy_line", ""), note_text,
            ])


def read_data(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def read_calcs(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))
