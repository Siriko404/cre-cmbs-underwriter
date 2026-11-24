"""Tiny stdlib-zip ``.xlsx`` writer for synthetic test workbooks."""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_CONTENT = "http://schemas.openxmlformats.org/package/2006/content-types"
_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_SHEET_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"
)
_WORKBOOK_TYPE = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
)


def _split_ref(ref: str) -> tuple[str, int]:
    letters = ""
    index = 0
    while index < len(ref) and ref[index].isalpha():
        letters += ref[index]
        index += 1
    return letters, int(ref[index:])


def _sheet_xml(cells: dict[str, str], top_left: str | None) -> str:
    by_row: dict[int, list[str]] = {}
    for ref in cells:
        row = _split_ref(ref)[1]
        by_row.setdefault(row, []).append(ref)
    parts = [_DECL, '<worksheet xmlns="%s">' % _NS_MAIN]
    if top_left:
        parts.append(
            '<sheetViews><sheetView workbookViewId="0">'
            '<pane ySplit="1" topLeftCell="%s" activePane="bottomLeft" '
            'state="frozen"/></sheetView></sheetViews>' % escape(top_left)
        )
    parts.append("<sheetData>")
    for row in sorted(by_row):
        parts.append('<row r="%d">' % row)
        for ref in sorted(by_row[row], key=_split_ref):
            parts.append(
                '<c r="%s" t="inlineStr"><is><t>%s</t></is></c>'
                % (escape(ref), escape(cells[ref]))
            )
        parts.append("</row>")
    parts.append("</sheetData></worksheet>")
    return "".join(parts)


def write_xlsx(
    path,
    sheets: dict[str, dict[str, str]],
    frozen: dict[str, str] = {},
):
    """Write ``path`` as a minimal valid workbook of inline-string cells.

    ``sheets`` maps a sheet name to a ``{cellref: text}`` mapping; ``frozen``
    maps a sheet name to the frozen pane's ``topLeftCell``.
    """
    path = Path(path)
    names = list(sheets)
    overrides = "".join(
        '<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="%s"/>'
        % (index + 1, _SHEET_TYPE)
        for index in range(len(names))
    )
    content_types = (
        _DECL
        + '<Types xmlns="%s">' % _NS_CONTENT
        + '<Default Extension="rels" ContentType="application/vnd.'
        + 'openxmlformats-package.relationships+xml"/>'
        + '<Default Extension="xml" ContentType="application/xml"/>'
        + '<Override PartName="/xl/workbook.xml" ContentType="%s"/>'
        % _WORKBOOK_TYPE
        + overrides
        + "</Types>"
    )
    root_rels = (
        _DECL
        + '<Relationships xmlns="%s">' % _NS_PKG_REL
        + '<Relationship Id="rId1" Type="%s/officeDocument" '
        % _NS_REL
        + 'Target="xl/workbook.xml"/></Relationships>'
    )
    sheet_tags = "".join(
        '<sheet name="%s" sheetId="%d" r:id="rId%d"/>'
        % (escape(name), index + 1, index + 1)
        for index, name in enumerate(names)
    )
    workbook = (
        _DECL
        + '<workbook xmlns="%s" xmlns:r="%s"><sheets>' % (_NS_MAIN, _NS_REL)
        + sheet_tags
        + "</sheets></workbook>"
    )
    workbook_rels = (
        _DECL
        + '<Relationships xmlns="%s">' % _NS_PKG_REL
        + "".join(
            '<Relationship Id="rId%d" Type="%s/worksheet" '
            'Target="worksheets/sheet%d.xml"/>' % (index + 1, _NS_REL, index + 1)
            for index in range(len(names))
        )
        + "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        for index, name in enumerate(names):
            archive.writestr(
                "xl/worksheets/sheet%d.xml" % (index + 1),
                _sheet_xml(sheets[name], frozen.get(name)),
            )
    return path
