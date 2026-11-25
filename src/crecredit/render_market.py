"""Market-mode CMHC table rendering with an empty calculation set."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal, InvalidOperation

from . import cmhc, cite, errors, finish_steps, handoff, paths

_TABLES = ("Table 1.1.1", "Table 1.1.2")
_SYNTHETIC = "SYNTHETIC TEST FIXTURE - NOT CMHC DATA"


def compute(data_rows: list[dict], request: dict, pol: dict) -> list[dict]:
    return []


def _index(data_rows, calcs_rows):
    result = {}
    for row in list(data_rows) + list(calcs_rows):
        if isinstance(row.get("id"), str):
            result[row["id"]] = row
    return result


def _clean(text) -> str:
    return " ".join(str(text).replace("|", "/").splitlines())


def _number(row):
    if not isinstance(row, dict):
        return None
    value = row.get("value")
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _figure(index, row_id, style, currency=None):
    row = index.get(row_id)
    if row is None:
        return "not reported"
    number = _number(row)
    if number is None:
        printed = _clean(row.get("quote") or row.get("note") or "not reported")
    elif style == "money":
        printed = handoff.fmt(style, number, currency)
    else:
        printed = handoff.fmt(style, number)
    return handoff.cite(printed, row_id)


def _context(data_rows):
    market_rows = [row for row in data_rows if row.get("class") == "market"]
    if not market_rows:
        raise errors.StepFailed("finish", "CMHC cells missing")
    run_dir = paths.run_dir()
    try:
        workbook = cite.case_path(run_dir, market_rows[0].get("source"))
        cells = cmhc.cells(workbook, run_dir)
        summary = cmhc.summary(cells)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise errors.StepFailed("finish", str(exc)) from exc
    expected = {row["id"] for row in market_rows}
    extracted = {row["id"] for row in cells}
    if expected != extracted:
        raise errors.StepFailed("finish", "CMHC cells do not match data.csv")
    return cells, summary, workbook


def _synthetic(workbook) -> bool:
    try:
        with zipfile.ZipFile(workbook) as archive:
            for name in archive.namelist():
                if not name.startswith("xl/") or not name.endswith(".xml"):
                    continue
                root = ET.fromstring(archive.read(name))
                if any((node.text or "").strip() == _SYNTHETIC for node in root.iter()):
                    return True
    except (OSError, ValueError, zipfile.BadZipFile, ET.ParseError) as exc:
        raise errors.StepFailed("finish", str(exc)) from exc
    return False


def _register_labels(labels):
    existing = {pattern.pattern for pattern in handoff.NON_FIGURES}
    for label in labels:
        cleaned = _clean(label)
        if not any(char.isdigit() for char in cleaned):
            continue
        pattern = re.compile(
            r"(?<![A-Za-z0-9])" + re.escape(cleaned) + r"(?![A-Za-z0-9])"
        )
        if pattern.pattern not in existing:
            handoff.NON_FIGURES.append(pattern)
            existing.add(pattern.pattern)


def _cell(index, cell):
    row_id = cell["id"]
    row = index.get(row_id)
    if row is None:
        raise errors.StepFailed("finish", "CMHC cell missing: {0}".format(row_id))
    if cell.get("suppressed") or row.get("quote") == "**":
        shown = handoff.cite("**", row_id)
        reliability = None
    else:
        style = "pct" if row.get("unit") == "ratio" else "money"
        shown = _figure(index, row_id, style, "CAD")
        reliability = cell.get("reliability")
        if reliability not in ("a", "b", "c", "d"):
            raise errors.StepFailed(
                "finish", "CMHC reliability missing: {0}".format(row_id)
            )
    if reliability is not None:
        shown += " ({0})".format(reliability)
    return shown


def _table(headers, body):
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in body)
    return lines


def _market_table(index, cells, table):
    selected = [cell for cell in cells if cell.get("sheet") == table]
    labels = list(dict.fromkeys(cell["row_label"] for cell in selected))
    headers = list(dict.fromkeys(cell["column_header"] for cell in selected))
    by_cell = {}
    for cell in selected:
        key = (cell["row_label"], cell["column_header"])
        if key in by_cell:
            raise errors.StepFailed(
                "finish", "duplicate CMHC cell: {0}".format(cell["id"])
            )
        by_cell[key] = cell
    body = []
    for label in labels:
        row = [_clean(label)]
        for header in headers:
            cell = by_cell.get((label, header))
            row.append(_cell(index, cell) if cell is not None else "")
        body.append(row)
    shown_headers = [_clean(header) for header in headers]
    return _table(["Zone"] + shown_headers, body), labels


def render(data_rows: list[dict], calcs_rows: list[dict], request: dict) -> str:
    index = _index(data_rows, calcs_rows)
    cells, summary, workbook = _context(data_rows)
    city = _clean(request.get("city") or "not reported")
    synthetic = _synthetic(workbook)
    labels = [city]
    lines = [
        "# {0} CMA Rental Market Exhibit".format(city),
        "",
    ]
    if _synthetic(workbook):
        lines.extend([_SYNTHETIC, ""])
    lines.extend([
        "## Summary Highlights",
        "",
        "Latest period: {0}; total zone: {1}.".format(
            summary["latest_period"], summary["total_zone"]
        ),
    ])
    lines.extend(_table(
        ["Metric", "Value"],
        [
            ["1 Bedroom average rent", _figure(
                index, summary["one_bed_rent"]["id"], "money", "CAD"
            )],
            ["2 Bedroom average rent", _figure(
                index, summary["two_bed_rent"]["id"], "money", "CAD"
            )],
            ["Total vacancy", _figure(
                index, summary["total_vacancy"]["id"], "pct"
            )],
        ],
    ))
    for table in _TABLES:
        lines.extend(["", "## " + table])
        lines.append(
            "Vacancy rates; reliability letters follow each citation."
            if table == _TABLES[0]
            else "Average monthly rent in CAD; reliability letters follow each citation."
        )
        table_lines, row_labels = _market_table(index, cells, table)
        labels.extend(row_labels)
        lines.extend(table_lines)
    _register_labels(labels)
    lines.extend([
        "",
        "## Scope & Source Note",
        "",
        "CMHC Rental Market Survey covers privately initiated rental apartments "
        "and row houses with 3+ units in urban areas of 10,000+ population.",
        "",
        "CMHC licence note: reuse and redistribution terms are recorded in "
        "docs/DATA-RIGHTS-B.md.",
    ])
    if _synthetic(workbook):
        lines.extend(["", "This workbook is a synthetic test fixture, not CMHC data."])
    lines.append("")
    return "\n".join(lines)


finish_steps.register_compute("market", compute)
finish_steps.register("market", render)
