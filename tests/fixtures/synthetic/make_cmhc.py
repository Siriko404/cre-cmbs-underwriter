"""Build the synthetic CMHC-format workbook used by tests/test_cmhc.py.

    python3 tests/fixtures/synthetic/make_cmhc.py

Every printed figure and reliability letter here is invented; no CMHC file is
read or copied and the sheet title states that the book is not CMHC data.
"""

from __future__ import annotations

import html
import re
import zipfile
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
SAMPLE = HERE / "cmhc_sample.xlsx"

TITLE = "SYNTHETIC TEST FIXTURE - NOT CMHC DATA"
TABLES = ("Table 1.1.1", "Table 1.1.2")
ZONES = (
    "Zone 1 - Downtown",
    "Zone 2 - Sandy Hill",
    "Zone 3 - Riverside",
    "Ottawa CMA",
    "Total",
)
BEDROOMS = ("Bachelor", "1 Bedroom", "2 Bedroom", "3 Bedroom +", "Total")
PERIODS = ("Oct-24", "Oct-25")
GROUP_STARTS = (2, 6, 10, 14, 18)
SECOND_VALUE_OFFSET = 2
TITLE_ROW = 3
GROUP_ROW = 7
PERIOD_ROW = 6
DATA_FIRST_ROW = 8
RELIABILITY_OFFSET = 1
SUPPRESSED = frozenset({
    ("Table 1.1.1", "Zone 3 - Riverside", "3 Bedroom +", "Oct-25"),
    ("Table 1.1.2", "Zone 1 - Downtown", "Bachelor", "Oct-25"),
})

_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CONTENT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_REF = re.compile(r"([A-Z]+)(\d+)")


def col_number(letters: str) -> int:
    number = 0
    for char in letters:
        number = number * 26 + (ord(char) - ord("A") + 1)
    return number


def col_letter(number: int) -> str:
    letters = ""
    while number:
        number, rest = divmod(number - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters


def value_column(bedroom: str, period: str) -> int:
    start = GROUP_STARTS[BEDROOMS.index(bedroom)]
    return start + PERIODS.index(period) * SECOND_VALUE_OFFSET


def printed(table: str, zone: str, bedroom: str, period: str) -> str:
    key = (table, zone, bedroom, period)
    if key in SUPPRESSED:
        return "**"
    zi = ZONES.index(zone)
    bi = BEDROOMS.index(bedroom)
    pi = PERIODS.index(period)
    if table == TABLES[0]:
        value = (
            Decimal("0.7") + Decimal(zi) * Decimal("0.3")
            + Decimal(bi) * Decimal("0.4") + Decimal(pi) * Decimal("0.2")
        )
        return format(value, ".1f")
    value = 1000 + zi * 25 + bi * 120 + pi * 30
    return "{0:,}".format(value)


def reliability(table: str, zone: str, bedroom: str, period: str) -> str | None:
    if printed(table, zone, bedroom, period) == "**":
        return None
    zi = ZONES.index(zone)
    bi = BEDROOMS.index(bedroom)
    pi = PERIODS.index(period)
    return "abcd"[(zi + bi + pi) % 4]


def cell_ref(zone: str, bedroom: str, period: str) -> str:
    row = DATA_FIRST_ROW + ZONES.index(zone)
    return "{0}{1}".format(col_letter(value_column(bedroom, period)), row)


def sheet_cells(table: str) -> dict[str, str]:
    result = {
        "A{0}".format(TITLE_ROW): TITLE,
        "A{0}".format(PERIOD_ROW): "Zone",
    }
    for start, label in zip(GROUP_STARTS, BEDROOMS):
        result["{0}{1}".format(col_letter(start), GROUP_ROW)] = label
    for bedroom in BEDROOMS:
        for period in PERIODS:
            column = col_letter(value_column(bedroom, period))
            result["{0}{1}".format(column, PERIOD_ROW)] = period
    for row, zone in enumerate(ZONES, start=DATA_FIRST_ROW):
        result["A{0}".format(row)] = zone
        for bedroom in BEDROOMS:
            for period in PERIODS:
                column = value_column(bedroom, period)
                cell = "{0}{1}".format(col_letter(column), row)
                result[cell] = printed(table, zone, bedroom, period)
                letter = reliability(table, zone, bedroom, period)
                if letter is not None:
                    result[
                        "{0}{1}".format(
                            col_letter(column + RELIABILITY_OFFSET), row
                        )
                    ] = letter
    return result


def worksheet_xml(cells: dict[str, str], with_pane: bool) -> str:
    rows: dict[int, list[tuple[str, str, str]]] = {}
    for cell, text in cells.items():
        match = _REF.fullmatch(cell)
        rows.setdefault(int(match.group(2)), []).append(
            (match.group(1), cell, text)
        )
    body = "".join(
        '<row r="{0}">{1}</row>'.format(
            row,
            "".join(
                '<c r="{0}" t="inlineStr"><is><t xml:space="preserve">'
                "{1}</t></is></c>".format(cell, html.escape(text))
                for _, cell, text in sorted(row_cells)
            ),
        )
        for row, row_cells in sorted(rows.items())
    )
    pane = (
        '<pane ySplit="7" topLeftCell="A8" activePane="bottomLeft" '
        'state="frozen"/>'
        if with_pane
        else ""
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="{0}">'
        '<sheetViews><sheetView showGridLines="0" workbookViewId="0">'
        "{1}</sheetView></sheetViews>"
        "<sheetData>{2}</sheetData></worksheet>"
    ).format(_MAIN_NS, pane, body)


def _workbook_xml() -> str:
    sheets = "".join(
        '<sheet name="{0}" sheetId="{1}" r:id="rId{1}"/>'.format(
            table, index
        )
        for index, table in enumerate(TABLES, start=1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="{0}" xmlns:r="{1}"><sheets>{2}</sheets></workbook>'
    ).format(_MAIN_NS, _REL_NS, sheets)


def _relationships_xml() -> str:
    rels = "".join(
        '<Relationship Id="rId{0}" Type="{1}/worksheet" '
        'Target="/xl/worksheets/sheet{0}.xml"/>'.format(index, _REL_NS)
        for index in range(1, len(TABLES) + 1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="{0}">{1}</Relationships>'
    ).format(_PKG_REL_NS, rels)


def _content_types_xml() -> str:
    defaults = (
        '<Default Extension="rels" ContentType="application/vnd.'
        'openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
    )
    overrides = (
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.'
        'openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    )
    for index in range(1, len(TABLES) + 1):
        overrides += (
            '<Override PartName="/xl/worksheets/sheet{0}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.worksheet+xml"/>'.format(index)
        )
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="{0}">{1}{2}</Types>'
    ).format(_CONTENT_NS, defaults, overrides)


def _root_rels_xml() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="{0}">'
        '<Relationship Id="rId1" Type="{1}/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    ).format(_PKG_REL_NS, _REL_NS)


def write_workbook(path: Path, with_pane: bool = True) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _content_types_xml())
        archive.writestr("_rels/.rels", _root_rels_xml())
        archive.writestr("xl/workbook.xml", _workbook_xml())
        archive.writestr("xl/_rels/workbook.xml.rels", _relationships_xml())
        for index, table in enumerate(TABLES, start=1):
            archive.writestr(
                "xl/worksheets/sheet{0}.xml".format(index),
                worksheet_xml(sheet_cells(table), with_pane),
            )
    return path


def main() -> None:
    write_workbook(SAMPLE)


if __name__ == "__main__":
    main()
