"""Citation checks with path confinement (SEC-01).

Every check that opens a file resolves it through :func:`case_path`, so a
``..`` segment, an absolute path or a symlink leaving ``run_dir`` is rejected
before the file is touched.
"""

from __future__ import annotations

import ast
import html
import re
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal, DecimalException
from pathlib import Path

from . import prospectus
from . import rows
from .mathx import constant

_ID = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*")
_TAG = re.compile(r"<[^>\n]*>")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_CELL_REF = re.compile(r"^([A-Za-z]+)(\d+)$")
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_SCALES = (1, 1000, 1000000, 1000000000)
_OPS = {
    ast.Add: lambda left, right: left + right,
    ast.Sub: lambda left, right: left - right,
    ast.Mult: lambda left, right: left * right,
    ast.Div: lambda left, right: left / right,
}


def norm(text):
    text = html.unescape(text)
    text = _TAG.sub(" ", text)
    text = text.lower()
    return _NON_ALNUM.sub(" ", text).strip()


def strict(text):
    text = html.unescape(text)
    text = _TAG.sub(" ", text)
    text = text.lower()
    return re.sub(r"\s+", "", text)


def _first_whole_token(text, token):
    start = 0
    while True:
        index = text.find(token, start)
        if index < 0:
            return None
        before = True
        if index:
            char = text[index - 1]
            if char.isdigit():
                before = False
            elif char in ".," and index >= 2 and text[index - 2].isdigit():
                before = False
        after_index = index + len(token)
        after = True
        if after_index < len(text):
            char = text[after_index]
            if char.isdigit():
                after = False
            elif (
                char in ".,"
                and after_index + 1 < len(text)
                and text[after_index + 1].isdigit()
            ):
                after = False
        if before and after:
            return index
        start = index + 1


def parse_printed(printed: str) -> Decimal:
    """Parse a printed figure into a finite Decimal (parentheses = negative)."""
    text = printed.strip()
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    text = text.replace(",", "").replace("$", "")
    text = re.sub(r"\s+", "", text)
    if text[-1:] in ("x", "X"):
        text = text[:-1]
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


def _decimal(value):
    return value if isinstance(value, Decimal) else Decimal(rows.fmt_decimal(value))


def case_path(run_dir: Path, file: str) -> Path:
    """Resolve ``file`` strictly inside ``run_dir``.

    Raises ``ValueError("path outside run")`` for empty, absolute or ``..``
    paths and for symlinks that resolve outside ``run_dir``.
    """
    if not isinstance(file, str) or not file:
        raise ValueError("path outside run")
    candidate = Path(file)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("path outside run")
    base = Path(run_dir).resolve()
    resolved = (base / candidate).resolve()
    if not resolved.is_relative_to(base):
        raise ValueError("path outside run")
    return resolved


def _local(tag):
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def _direct_children(scope, name):
    return [child for child in scope if _local(child.tag) == name]


def _child_text(scope, name):
    child = _direct_children(scope, name)
    if len(child) != 1:
        return None
    return child[0].text if child[0].text is not None else ""


def _index_xml_root(root) -> dict:
    """Index an ABS-EE XML root once by assetNumber -> list of indexed scopes."""
    by_asset: dict[str, list[dict]] = {}
    for node in root.iter():
        asset_children = _direct_children(node, "assetNumber")
        if not asset_children:
            continue
        key = (asset_children[0].text or "").strip()
        loan_children: dict[str, list[str]] = {}
        properties: list[dict[str, list[str]]] = []
        for child in list(node):
            name = _local(child.tag)
            loan_children.setdefault(name, []).append(
                child.text if child.text is not None else ""
            )
            if name == "property":
                prop_children: dict[str, list[str]] = {}
                for part in list(child):
                    pname = _local(part.tag)
                    prop_children.setdefault(pname, []).append(
                        part.text if part.text is not None else ""
                    )
                properties.append(prop_children)
        by_asset.setdefault(key, []).append(
            {"loan": loan_children, "properties": properties}
        )
    return by_asset


def load_xml_root(path: Path, xml_cache: dict | None = None):
    """Parse an XML file at most once per xml_cache, returning its root."""
    key = path.resolve()
    if xml_cache is not None and key in xml_cache:
        entry = xml_cache[key]
        return None if entry is None else entry["root"]
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError):
        if xml_cache is not None:
            xml_cache[key] = None
        return None
    if xml_cache is not None:
        xml_cache[key] = {"root": root, "index": None}
    return root


def _get_xml_index(path: Path, xml_cache: dict | None):
    key = path.resolve()
    if xml_cache is not None and key in xml_cache:
        entry = xml_cache[key]
        if entry is None:
            return None
        if entry["index"] is None:
            entry["index"] = _index_xml_root(entry["root"])
        return entry["index"]
    root = load_xml_root(path, xml_cache)
    if root is None:
        return None
    indexed = _index_xml_root(root)
    if xml_cache is not None:
        xml_cache[key]["index"] = indexed
    return indexed


def check_xml(row, run_dir, xml_cache: dict | None = None) -> tuple[bool, str]:
    file = row.get("file")
    if not isinstance(file, str):
        return False, "file missing"
    try:
        path = case_path(run_dir, file)
    except ValueError:
        return False, "path outside run"
    if not path.is_file():
        return False, "file not found"
    asset_number = row.get("asset_number")
    if asset_number is None:
        return False, "asset_number missing"
    level = row.get("level")
    if level not in ("loan", "property"):
        return False, "level invalid"
    element = row.get("element")
    if not isinstance(element, str):
        return False, "element missing"
    if level == "loan" and "property_index" in row:
        return False, "property_index not allowed"
    if level == "property" and "property_index" not in row:
        return False, "property_index missing"
    raw_text = row.get("raw_text")
    if not isinstance(raw_text, str):
        return False, "raw_text missing"
    indexed = _get_xml_index(path, xml_cache)
    if indexed is None:
        return False, "file not readable"
    matches = indexed.get(str(asset_number).strip(), [])
    if len(matches) != 1:
        return False, "asset not found"
    scope = matches[0]
    if level == "property":
        index = row.get("property_index")
        if not isinstance(index, int) or isinstance(index, bool) or index < 0:
            return False, "property_index invalid"
        properties = scope["properties"]
        if index >= len(properties):
            return False, "property not found"
        children = properties[index].get(element, [])
    else:
        children = scope["loan"].get(element, [])
    if len(children) != 1:
        return False, "element not found"
    text = children[0]
    if text.strip() != raw_text:
        return False, "raw_text mismatch"
    value = row.get("value")
    if value is not None:
        if row.get("scale") != 1:
            return False, "scale must be 1"
        try:
            if _decimal(value) != Decimal(text.strip()):
                return False, "value mismatch"
        except (DecimalException, ValueError):
            return False, "value mismatch"
    return True, ""


def _split_ref(ref):
    if not isinstance(ref, str):
        return None
    match = _CELL_REF.match(ref)
    if match is None:
        return None
    column = 0
    for char in match.group(1).upper():
        column = column * 26 + (ord(char) - 64)
    return column, int(match.group(2))


def _col_letters(column):
    letters = ""
    while column:
        column, remainder = divmod(column - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _cell_text(cell, shared):
    kind = cell.get("t")
    if kind == "inlineStr":
        inline = None
        for child in cell:
            if _local(child.tag) == "is":
                inline = child
                break
        if inline is None:
            return ""
        return "".join(
            (node.text or "")
            for node in inline.iter()
            if _local(node.tag) == "t"
        )
    if kind == "s":
        for child in cell:
            if _local(child.tag) == "v" and child.text is not None:
                try:
                    return shared[int(child.text)]
                except (ValueError, IndexError):
                    return ""
        return ""
    for child in cell:
        if _local(child.tag) == "v" and child.text is not None:
            return child.text
    return ""


def _sheet_path(workbook, rels, sheet_name):
    rid = None
    for node in workbook.iter():
        if _local(node.tag) == "sheet" and node.get("name") == sheet_name:
            rid = node.get("{%s}id" % _REL_NS) or node.get("r:id")
            break
    if rid is None:
        return None
    for node in rels.iter():
        if _local(node.tag) == "Relationship" and node.get("Id") == rid:
            target = node.get("Target")
            if not target:
                return None
            target = target.lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            return target
    return None


def _shared_strings(archive):
    name = "xl/sharedStrings.xml"
    if name not in archive.namelist():
        return []
    root = ET.fromstring(archive.read(name))
    strings = []
    for node in root.iter():
        if _local(node.tag) == "si":
            strings.append(
                "".join(
                    (part.text or "")
                    for part in node.iter()
                    if _local(part.tag) == "t"
                )
            )
    return strings


def _read_sheet(root, shared):
    cells = {}
    first_data_row = None
    for node in root.iter():
        if _local(node.tag) == "pane":
            top = node.get("topLeftCell")
            if top:
                split = _split_ref(top)
                if split is not None:
                    first_data_row = split[1]
    for row in root.iter():
        if _local(row.tag) != "row":
            continue
        for cell in row:
            if _local(cell.tag) != "c":
                continue
            ref = cell.get("r")
            if not ref:
                continue
            cells[ref] = _cell_text(cell, shared)
    return cells, first_data_row


def _row_header(cells, row, column, right=False):
    best = None
    best_column = None
    for ref, text in cells.items():
        if not text:
            continue
        split = _split_ref(ref)
        if split is None:
            continue
        other_column, other_row = split
        if other_row != row or other_column < 2:
            continue
        if right:
            if other_column < column:
                continue
            if best_column is None or other_column < best_column:
                best_column = other_column
                best = text
        else:
            if other_column > column:
                continue
            if best_column is None or other_column > best_column:
                best_column = other_column
                best = text
    return best


def _is_data_value(text):
    text = text.strip()
    if text == "**":
        return True
    try:
        parse_printed(text)
    except (TypeError, ValueError):
        return False
    return True


def _column_header(cells, first_data_row, column, target_row, right=False):
    if first_data_row is None:
        for row in range(1, target_row + 1):
            if cells.get("A%d" % row) and _is_data_value(
                cells.get("%s%d" % (_col_letters(column), row), "")
            ):
                first_data_row = row
                break
        if first_data_row is None:
            first_data_row = target_row
    if first_data_row > target_row:
        rows_to_read = range(1, target_row)
    else:
        rows_to_read = range(1, first_data_row)
    parts = []
    for row in rows_to_read:
        text = _row_header(cells, row, column, right)
        if text:
            parts.append(text)
    return " | ".join(parts)


def check_cell(row, run_dir) -> tuple[bool, str]:
    file = row.get("file")
    if not isinstance(file, str):
        return False, "file missing"
    try:
        path = case_path(run_dir, file)
    except ValueError:
        return False, "path outside run"
    if not path.is_file():
        return False, "file not found"
    sheet = row.get("sheet")
    if not isinstance(sheet, str):
        return False, "sheet missing"
    cell_ref = row.get("cell")
    split = _split_ref(cell_ref)
    if split is None:
        return False, "cell invalid"
    column, target_row = split
    printed = row.get("printed")
    if not isinstance(printed, str):
        return False, "printed missing"
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if "xl/workbook.xml" not in names:
                return False, "sheet not found"
            workbook = ET.fromstring(archive.read("xl/workbook.xml"))
            rels_name = "xl/_rels/workbook.xml.rels"
            if rels_name not in names:
                return False, "sheet not found"
            rels = ET.fromstring(archive.read(rels_name))
            sheet_name = _sheet_path(workbook, rels, sheet)
            if sheet_name is None or sheet_name not in names:
                return False, "sheet not found"
            shared = _shared_strings(archive)
            sheet_root = ET.fromstring(archive.read(sheet_name))
    except (zipfile.BadZipFile, ET.ParseError, OSError):
        return False, "workbook not readable"
    cells, first_data_row = _read_sheet(sheet_root, shared)
    stored = cells.get(cell_ref, "")
    if stored != printed:
        return False, "printed mismatch"
    if cells.get("A%d" % target_row, "") != row.get("row_label"):
        return False, "row label mismatch"
    header = _column_header(cells, first_data_row, column, target_row)
    if header != row.get("column_header"):
        legacy = row.get("suppressed") and _column_header(
            cells, first_data_row, column, target_row, right=True
        )
        if legacy != row.get("column_header"):
            return False, "column header mismatch"
    suppressed = row.get("suppressed")
    if suppressed:
        if stored != "**":
            return False, "suppressed text mismatch"
        if row.get("value") is not None:
            return False, "suppressed value not null"
        if row.get("reliability") is not None:
            return False, "suppressed reliability"
        if row.get("reliability_cell") is not None:
            return False, "suppressed reliability cell"
        return True, ""
    if stored == "**":
        return False, "suppressed flag missing"
    reliability_cell = row.get("reliability_cell")
    if not isinstance(reliability_cell, str):
        return False, "reliability_cell missing"
    if cells.get(reliability_cell) != row.get("reliability"):
        return False, "reliability mismatch"
    value = row.get("value")
    if value is not None:
        try:
            expected = parse_printed(printed) * _decimal(row.get("scale"))
        except (TypeError, ValueError, DecimalException):
            return False, "printed not parseable"
        if expected != _decimal(value):
            return False, "value mismatch"
    return True, ""


_PASSAGE_LINE = re.compile(r"^\s*(\d+):\s*(.*)$")


def _passage_rows(run_dir, passage_id, passage_cache: dict | None = None):
    try:
        path = case_path(run_dir, "passages.md")
    except ValueError:
        return None
    if not path.is_file():
        return None
    key = path.resolve()
    if passage_cache is not None and key in passage_cache:
        lines = passage_cache[key]
    else:
        lines = path.read_text(encoding="utf-8").splitlines()
        if passage_cache is not None:
            passage_cache[key] = lines
    start = None
    for index, line in enumerate(lines):
        if re.match(r"^##\s+" + re.escape(passage_id) + r"\b", line):
            start = index + 1
            break
    if start is None:
        return None
    result = []
    for line in lines[start:]:
        if line.startswith("## "):
            break
        match = _PASSAGE_LINE.match(line)
        if match is not None:
            result.append((int(match.group(1)), match.group(2)))
    return result


def _check_passage_column(passage, quote, column, printed):
    header_cells = None
    quote_cells = None
    for _, text in passage:
        if " | " not in text:
            continue
        cells = [cell.strip() for cell in text.split(" | ")]
        if norm(text) == norm(quote):
            quote_cells = cells
            break
        if (len(cells) >= 5
                and (prospectus._header_id_col(text, min_cols=5) is not None
                     or prospectus.is_header_label(cells[0].strip(" :")))):
            header_cells = cells
    if quote_cells is None:
        return False, "column not valid"
    if header_cells is None or column not in header_cells:
        return False, "column not valid"
    index = header_cells.index(column)
    if index >= len(quote_cells) or not quote_cells[index]:
        return False, "column not valid"
    if isinstance(printed, str) and printed.strip() not in quote_cells[index]:
        return False, "column not valid"
    return True, ""


def check_text(
    row, run_dir, text_cache: dict | None = None, passage_cache: dict | None = None
) -> tuple[bool, str]:
    file = row.get("file")
    if not isinstance(file, str):
        return False, "file missing"
    try:
        path = case_path(run_dir, file)
    except ValueError:
        return False, "path outside run"
    if not path.is_file():
        return False, "file not found"
    key = path.resolve()
    if text_cache is not None and key in text_cache:
        raw, lines, norm_raw = text_cache[key]
    else:
        raw = path.read_text(encoding="utf-8", errors="replace")
        lines = raw.splitlines()
        norm_raw = norm(raw)
        if text_cache is not None:
            text_cache[key] = (raw, lines, norm_raw)
    lines_ref = row.get("lines_ref")
    if type(lines_ref) is not int:
        return False, "lines_ref required"
    if not 1 <= lines_ref <= len(lines):
        return False, "quote not on stated line"
    quote = row.get("quote")
    if not isinstance(quote, str):
        return False, "quote not found"
    if norm(quote) not in norm_raw:
        return False, "quote not found"
    if norm(quote) not in norm(lines[lines_ref - 1]):
        return False, "quote not on stated line"
    if strict(quote) not in strict(lines[lines_ref - 1]):
        return False, "quote differs from line"
    column = row.get("column")
    if column is not None:
        if not isinstance(column, str) or not column.strip():
            return False, "column not valid"
        passage_id = row.get("passage_id")
        if isinstance(passage_id, str) and passage_id:
            passage = _passage_rows(run_dir, passage_id, passage_cache=passage_cache)
            if not passage:
                return False, "column not valid"
            verdict = _check_passage_column(
                passage, quote, column, row.get("printed")
            )
            if not verdict[0]:
                return verdict
        elif column not in raw:
            return False, "column not valid"
    value = row.get("value")
    printed = row.get("printed")
    if isinstance(printed, str):
        index = _first_whole_token(quote, printed)
        if index is None:
            return False, "printed not in quote"
        if value is not None:
            before = quote[index - 1] if index else ""
            after_index = index + len(printed)
            after = quote[after_index] if after_index < len(quote) else ""
            quoted_sign = (
                (before == "(" and after == ")") or before in ("-", "\u2212")
            )
            signed = printed.strip()
            carries_sign = (
                (signed.startswith("(") and signed.endswith(")"))
                or signed.startswith(("-", "\u2212"))
            )
            if quoted_sign and not carries_sign and _decimal(value) >= 0:
                return False, "sign differs from quote"
    elif value is not None:
        return False, "printed not in quote"
    if value is None:
        return True, ""
    scale = row.get("scale")
    if scale not in _SCALES:
        return False, "scale not allowed"
    try:
        scaled = parse_printed(printed) * _decimal(scale)
    except (TypeError, ValueError, DecimalException):
        return False, "printed not parseable"
    if scaled == _decimal(value):
        return True, ""
    return False, "value mismatch"


def _power(left, right):
    if not left.is_finite() or not right.is_finite():
        raise ValueError("power not finite")
    integral = right.to_integral_value()
    if right == integral:
        return left ** int(integral)
    if left < 0:
        raise ValueError("power of negative")
    return left ** right


def _eval_node(node, values):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, values)
    if isinstance(node, ast.Constant):
        if type(node.value) not in (int, float):
            raise ValueError("number required")
        return _decimal(node.value)
    if isinstance(node, ast.Name):
        if node.id not in values:
            raise ValueError("name not an input")
        return values[node.id]
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval_node(node.operand, values)
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in (
            "min", "max", "constant"
        ):
            raise ValueError("function not allowed")
        if node.keywords or not node.args:
            raise ValueError("function invalid")
        args = [_eval_node(arg, values) for arg in node.args]
        if node.func.id == "constant":
            if len(args) != 2:
                raise ValueError("function invalid")
            return constant(args[0], args[1])
        return min(args) if node.func.id == "min" else max(args)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
        return _power(_eval_node(node.left, values), _eval_node(node.right, values))
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](
            _eval_node(node.left, values), _eval_node(node.right, values)
        )
    raise ValueError("part not allowed")


def _check_derived(row, rows, status, id_index):
    value = row.get("value")
    if value is None:
        return False, "value missing"
    inputs = row.get("inputs")
    formula = row.get("formula")
    tolerance = row.get("tol", 0)
    if (
        isinstance(tolerance, bool)
        or not isinstance(tolerance, (Decimal, int, float))
        or _decimal(tolerance) < 0
    ):
        return False, "tol missing"
    bound = max(Decimal("0.00005"), Decimal("0.002") * abs(_decimal(value)))
    if _decimal(tolerance) > bound:
        return False, "tol too large"
    if not isinstance(inputs, list) or not isinstance(formula, str):
        return False, "formula invalid"
    values = {}
    for dep in inputs:
        index = id_index.get(dep)
        if index is None or status[index] is None or not status[index][0]:
            return False, "input {0} set aside".format(dep)
        dep_row = rows[index]
        if dep_row.get("kind") == "cell" and dep_row.get("suppressed"):
            return False, "input {0} suppressed".format(dep)
        if dep_row.get("kind") == "note":
            return False, "input {0} is a note".format(dep)
        dep_value = dep_row.get("value")
        if dep_value is None:
            return False, "input {0} set aside".format(dep)
        values[dep] = _decimal(dep_value)
    try:
        result = _eval_node(ast.parse(formula, mode="eval"), values)
        if abs(result - _decimal(value)) <= _decimal(tolerance):
            return True, ""
    except (SyntaxError, ValueError, ArithmeticError, DecimalException):
        return False, "formula invalid"
    return False, "value mismatch"


def check_rows(
    rows, run_dir, xml_cache: dict | None = None
) -> tuple[list[dict], list[tuple[dict, str]]]:
    """Return ``(kept, rejected)``; ``rejected`` holds ``(row, reason)`` pairs."""
    run_dir = Path(run_dir)
    if xml_cache is None:
        xml_cache = {}
    text_cache: dict = {}
    passage_cache: dict = {}
    count = len(rows)
    status = [None] * count
    id_index = {}
    duplicates = set()
    for index, row in enumerate(rows):
        rid = row.get("id")
        if isinstance(rid, str):
            if rid in id_index:
                duplicates.add(rid)
            else:
                id_index[rid] = index
    for rid in duplicates:
        for index, row in enumerate(rows):
            if row.get("id") == rid:
                status[index] = (False, "duplicate id")

    for index, row in enumerate(rows):
        if status[index] is not None:
            continue
        rid = row.get("id")
        if not isinstance(rid, str) or _ID.fullmatch(rid) is None:
            status[index] = (False, "invalid id")
            continue
        value = row.get("value")
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (Decimal, int, float))
        ):
            status[index] = (False, "invalid value")

    for index, row in enumerate(rows):
        if status[index] is not None:
            continue
        kind = row.get("kind")
        if kind == "text":
            status[index] = check_text(
                row, run_dir, text_cache=text_cache, passage_cache=passage_cache
            )
        elif kind == "xml":
            status[index] = check_xml(row, run_dir, xml_cache=xml_cache)
        elif kind == "cell":
            status[index] = check_cell(row, run_dir)
        elif kind in ("derived", "note"):
            pass
        else:
            status[index] = (False, "unknown kind")

    active = []

    def resolve(index):
        if status[index] is not None:
            return
        if index in active:
            start = active.index(index)
            for item in active[start:]:
                if status[item] is None:
                    status[item] = (False, "formula loop")
            return
        row = rows[index]
        if row.get("kind") != "derived":
            return
        active.append(index)
        inputs = row.get("inputs")
        if not isinstance(inputs, list):
            status[index] = (False, "formula invalid")
            active.pop()
            return
        for dep in inputs:
            dep_index = id_index.get(dep)
            if dep_index is None:
                if status[index] is None:
                    status[index] = (False, "input {0} set aside".format(dep))
                active.pop()
                return
            if status[dep_index] is None:
                resolve(dep_index)
            if status[dep_index] is not None and not status[dep_index][0]:
                if status[index] is None:
                    status[index] = (False, "input {0} set aside".format(dep))
                active.pop()
                return
        if status[index] is None:
            status[index] = _check_derived(row, rows, status, id_index)
        active.pop()

    for index, row in enumerate(rows):
        if status[index] is None and row.get("kind") == "derived":
            resolve(index)

    for index, row in enumerate(rows):
        if status[index] is not None or row.get("kind") != "note":
            continue
        value = row.get("value")
        if value is not None:
            status[index] = (False, "value must be null")
            continue
        refs = row.get("refs")
        if not isinstance(refs, list):
            status[index] = (False, "refs invalid")
            continue
        reason = None
        for ref in refs:
            ref_index = id_index.get(ref)
            if (
                ref_index is None
                or status[ref_index] is None
                or not status[ref_index][0]
            ):
                reason = "ref {0} set aside".format(ref)
                break
        status[index] = (True, "") if reason is None else (False, reason)

    kept = []
    rejected = []
    for index, row in enumerate(rows):
        state = status[index]
        if state is None:
            state = (False, "not checked")
        if state[0]:
            kept.append(row)
        else:
            rejected.append((row, state[1]))
    return kept, rejected


_case_path = case_path
_check_xml = check_xml
_check_cell = check_cell
_check_text = check_text
