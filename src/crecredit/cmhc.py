"""CMHC workbook table extraction, ported from the legacy ``ottawa.cells``.

Tables 1.1.1 and 1.1.2 are read with ``zipfile`` and ``ElementTree`` only; no
third-party packages, assumptions, pro forma or city-specific facts are used.
Suppressed cells carry ``value=None`` and never a numeric stand-in.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal, DecimalException
from pathlib import Path

_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"

_TABLES = ("Table 1.1.1", "Table 1.1.2")
_PERIODS = ("Oct-24", "Oct-25")
_TOTAL_ZONE = "Total"
_REF = re.compile(r"([A-Z]+)(\d+)$")


def _parse_printed(printed: str) -> Decimal:
    text = printed.strip()
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    text = text.replace(",", "").replace("$", "")
    text = re.sub(r"\s+", "", text)
    if not text:
        raise ValueError("cannot parse printed value: {0!r}".format(printed))
    try:
        value = Decimal(text)
    except DecimalException as exc:
        raise ValueError(
            "cannot parse printed value: {0!r}".format(printed)
        ) from exc
    if not value.is_finite():
        raise ValueError("cannot parse printed value: {0!r}".format(printed))
    return -value if negative else value


def _is_data_value(text: str | None) -> bool:
    if not isinstance(text, str):
        return False
    stripped = text.strip()
    if stripped == "**":
        return True
    try:
        _parse_printed(stripped)
    except ValueError:
        return False
    return True


def _col_index(letters: str) -> int:
    index = 0
    for char in letters:
        index = index * 26 + (ord(char.upper()) - ord("A") + 1)
    return index


def _col_name(index: int) -> str:
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(ord("A") + remainder) + name
    return name


def _split_ref(ref: str) -> tuple[int, int]:
    match = _REF.match(ref)
    if match is None:
        raise ValueError("bad cell reference {0!r}".format(ref))
    return _col_index(match.group(1)), int(match.group(2))


def _sheet_targets(archive: zipfile.ZipFile) -> dict[str, str]:
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    targets = {}
    for node in rels.iter(_PKG_REL + "Relationship"):
        targets[node.get("Id")] = node.get("Target")
    result = {}
    for node in workbook.iter(_MAIN + "sheet"):
        target = targets[node.get(_REL + "id")]
        if target.startswith("/"):
            path = target.lstrip("/")
        elif target.startswith("xl/"):
            path = target
        else:
            path = "xl/" + target
        result[node.get("name")] = path
    return result


def _cell_text(cell: ET.Element) -> str | None:
    inline = cell.find(_MAIN + "is")
    if inline is not None:
        return "".join(node.text or "" for node in inline.iter(_MAIN + "t"))
    value = cell.find(_MAIN + "v")
    if value is None or value.text is None:
        return None
    return value.text


def _read_sheet(
    archive: zipfile.ZipFile, path: str
) -> tuple[dict[str, str], int | None]:
    root = ET.fromstring(archive.read(path))
    first_data_row = None
    for pane in root.iter(_MAIN + "pane"):
        top = pane.get("topLeftCell")
        if top:
            _, first_data_row = _split_ref(top)
    cells = {}
    for cell in root.iter(_MAIN + "c"):
        ref = cell.get("r")
        if ref is None:
            continue
        cells[ref] = _cell_text(cell)
    return cells, first_data_row


def _header_rows(
    cells: dict[str, str], first_data_row: int | None,
    column: int, target_row: int,
) -> range:
    if first_data_row is not None and first_data_row <= target_row:
        return range(1, first_data_row)
    for row in range(1, target_row + 1):
        label = cells.get("A{0}".format(row))
        value = cells.get("{0}{1}".format(_col_name(column), row))
        if label and label.strip() and _is_data_value(value):
            return range(1, row)
    return range(1, target_row)


def _column_header(
    cells: dict[str, str], first_data_row: int | None,
    column: int, target_row: int,
) -> str:
    parts = []
    for row in reversed(list(_header_rows(
        cells, first_data_row, column, target_row
    ))):
        for index in range(column, 1, -1):
            text = cells.get("{0}{1}".format(_col_name(index), row))
            if text and text.strip():
                parts.append(text.strip())
                break
    return " | ".join(parts)


def _table_rows(
    cells: dict[str, str], first_data_row: int | None,
    table: str, file_name: str,
) -> list[dict]:
    counts = {}
    for ref, text in cells.items():
        if text is None or text.strip() not in _PERIODS:
            continue
        _, row = _split_ref(ref)
        counts[row] = counts.get(row, 0) + 1
    if not counts:
        raise KeyError("{0}: period header row missing".format(table))
    period_row = max(counts, key=counts.get)

    period_columns = []
    for ref, text in cells.items():
        if text is None or text.strip() not in _PERIODS:
            continue
        column, row = _split_ref(ref)
        if row == period_row:
            period_columns.append(column)
    period_columns.sort()

    data_rows = []
    for ref in cells:
        column, row = _split_ref(ref)
        if column != 1 or row <= period_row:
            continue
        label = cells.get("A{0}".format(row))
        if label is None or not label.strip():
            continue
        if any(
            cells.get("{0}{1}".format(_col_name(col), row)) is not None
            for col in period_columns
        ):
            data_rows.append(row)
    data_rows.sort()

    digits = table.replace("Table ", "", 1).replace(".", "")
    rows = []
    for column in period_columns:
        period = cells.get(
            "{0}{1}".format(_col_name(column), period_row)
        ).strip()
        for row in data_rows:
            ref = "{0}{1}".format(_col_name(column), row)
            raw = cells.get(ref)
            if raw is None:
                continue
            printed = raw.strip()
            suppressed = printed == "**"
            if suppressed:
                value = None
                reliability = None
                reliability_cell = None
            else:
                try:
                    value = _parse_printed(printed)
                except ValueError as exc:
                    raise ValueError(
                        "{0}: value cell {1} is not numeric: {2!r}".format(
                            table, ref, printed
                        )
                    ) from exc
                reliability_cell = "{0}{1}".format(
                    _col_name(column + 1), row
                )
                showed = cells.get(reliability_cell)
                reliability = (
                    showed.strip() if showed is not None and showed.strip()
                    else None
                )
            rows.append({
                "id": "M_{0}_{1}".format(digits, ref),
                "kind": "cell",
                "file": file_name,
                "sheet": table,
                "cell": ref,
                "printed": printed,
                "value": value,
                "scale": 1,
                "reliability_cell": reliability_cell,
                "reliability": reliability,
                "suppressed": suppressed,
                "header": _column_header(
                    cells, first_data_row, column, row
                ),
                "zone": cells.get("A{0}".format(row)).strip(),
                "period": period,
            })
    return rows


def _shown_file(xlsx_path: Path, run_dir: Path) -> str:
    try:
        return xlsx_path.resolve().relative_to(run_dir.resolve()).as_posix()
    except ValueError:
        candidate = run_dir / xlsx_path.name
        try:
            same = (
                candidate.is_file()
                and candidate.resolve().read_bytes()
                == xlsx_path.resolve().read_bytes()
            )
        except OSError:
            same = False
        return xlsx_path.name if same else xlsx_path.as_posix()


def cells(xlsx_path: Path, run_dir: Path) -> list[dict]:
    """Return one ``cell`` row per value in Tables 1.1.1/1.1.2.

    Both October periods, every zone, aggregate and Total column are covered.
    A suppressed cell has ``value=None`` and ``suppressed=True``.
    """
    xlsx_path = Path(xlsx_path)
    run_dir = Path(run_dir)
    shown_file = _shown_file(xlsx_path, run_dir)

    rows = []
    seen = set()
    with zipfile.ZipFile(str(xlsx_path)) as archive:
        targets = _sheet_targets(archive)
        for table in _TABLES:
            if table not in targets:
                raise KeyError("workbook sheet missing: {0}".format(table))
            sheet, first_data_row = _read_sheet(archive, targets[table])
            for row in _table_rows(
                sheet, first_data_row, table, shown_file
            ):
                if row["id"] in seen:
                    raise ValueError("duplicate row id {0}".format(row["id"]))
                seen.add(row["id"])
                rows.append(row)
    return rows


def summary(cells: list[dict]) -> dict:
    """Latest-period Total-zone rents and total vacancy from the cell rows."""
    periods = sorted({
        row.get("period") for row in cells if row.get("kind") == "cell"
    })
    if not periods:
        raise ValueError("no CMHC periods to summarise")
    latest = periods[-1]

    def find(sheet: str, bedroom: str) -> Decimal:
        found = [
            row for row in cells
            if row.get("kind") == "cell"
            and row.get("sheet") == sheet
            and row.get("zone") == _TOTAL_ZONE
            and row.get("period") == latest
            and row.get("header", "").split(" | ")[-1] == bedroom
            and not row.get("suppressed")
            and row.get("value") is not None
        ]
        if len(found) != 1:
            raise KeyError(
                "CMHC cell not found exactly once: {0} / {1} / {2} / {3}"
                .format(sheet, _TOTAL_ZONE, latest, bedroom)
            )
        return found[0]["value"]

    return {
        "one_bed_rent": find(_TABLES[1], "1 Bedroom"),
        "two_bed_rent": find(_TABLES[1], "2 Bedroom"),
        "total_vacancy": find(_TABLES[0], _TOTAL_ZONE),
        "latest_period": latest,
        "total_zone": _TOTAL_ZONE,
    }
