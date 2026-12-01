"""Flatten a 424B2 prospectus to visible text lines and cut per-loan passages.

``flatten`` turns HTML bytes into one line per visible block or table row;
table cells on a row are joined by `` | ``. ``cut`` selects one loan's summary
section, whole-loan summary rows, and annex rows from those lines and renders
``passages.md`` text.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

_MAX_PASSAGE_CHARS = 8000
_MAX_PASSAGE_ROWS = 100
_MAX_TOTAL_CHARS = 150000

_LOAN_ID_PAT = r"(?:\d+[A-Za-z0-9._-]*|[A-Za-z]+\d+[A-Za-z0-9._-]*)"
_LOAN_ANY = re.compile(
    r"^(?:(?:Mortgage\s+)?Loan\s+(?:(?:#|No\.?)\s*(" + _LOAN_ID_PAT + r")|(" + _LOAN_ID_PAT + r")(?=\s*[:\-–—]|\s*$)))",
    re.IGNORECASE,
)
_ANNEX = re.compile(r"^(ANNEX|Annex) A\b", re.IGNORECASE)
_ANNEX_NEXT = re.compile(r"^(ANNEX|Annex) [B-Z]\b", re.IGNORECASE)
_HEADER_LABEL = re.compile(
    r"^(?:(?:(?:prospectus|mortgage|control)\s+)?(?:loan|asset)?(?:\s*/\s*property)?\s*)?"
    r"(?:#|no\.?|number|id(?:\s+(?:#|no\.?|number))?)"
    r"(?:\s*/\s*(?:property|control)\s*(?:#|no\.?|number|id))?"
    r"(?:\s*(?:\([A-Za-z0-9]+\)|[*†‡§¹²³]))*$",
    re.IGNORECASE,
)
_PREFIX_COL0_LABELS = frozenset({
    "", "seq", "seq.", "footnote", "footnotes", "control", "control #",
    "control no.", "control number", "flag", "loan/property flag",
    "loan / property flag", "property flag",
})
_FOOTNOTE_TAIL = re.compile(r"(?:\s*(?:\([A-Za-z0-9]+\)|[*†‡§¹²³]))+$")
_WHOLE_LOAN_KW = re.compile(
    r"whole\s+loan|companion\s+loan|split\s+loan|total\s+loan|pari\s+passu",
    re.IGNORECASE,
)

_SKIP_TAGS = frozenset({"script", "style"})
_BLOCK_TAGS = frozenset({
    "p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
    "table", "section",
})


def _collapse(value: str) -> str:
    return " ".join(value.split())


class _Flattener(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self._parts: list[str] = []
        self._rows: list[list[str]] = []
        self._cell_parts: list[list[str]] = []
        self._cell_nested: list[bool] = []
        self._skip = 0

    @property
    def _in_cell(self) -> bool:
        return bool(self._cell_parts)

    def _flush(self) -> None:
        if self._parts and not self._in_cell:
            text = _collapse(" ".join(self._parts))
            if text:
                self.lines.append(text)
        self._parts = []

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        text = _collapse(data)
        if not text:
            return
        if self._in_cell:
            self._cell_parts[-1].append(text)
        else:
            self._parts.append(text)

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _SKIP_TAGS:
            self._skip += 1
            return
        if self._skip:
            return
        if tag == "br":
            if self._in_cell:
                self._cell_parts[-1].append(" ")
            elif not self._rows:
                self._flush()
            return
        if tag == "table":
            if self._in_cell:
                self._cell_nested[-1] = True
            self._flush()
            return
        if tag == "tr":
            self._flush()
            self._rows.append([])
            return
        if tag in ("td", "th"):
            self._cell_parts.append([])
            self._cell_nested.append(False)
            return
        if tag in _BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TAGS:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if tag in ("td", "th"):
            if self._cell_parts:
                parts = self._cell_parts.pop()
                nested = self._cell_nested.pop()
                cell = _collapse(" ".join(parts))
                if cell or not nested:
                    self._rows[-1].append(cell)
            return
        if tag == "tr":
            if self._rows:
                cells = self._rows.pop()
                if self._rows:
                    self._rows[-1].extend(cells)
                elif any(cells):
                    self.lines.append(" | ".join(cells))
            return
        if tag in _BLOCK_TAGS:
            self._flush()

    def finish(self) -> list[str]:
        self._flush()
        return self.lines


def flatten(html: bytes) -> list[str]:
    """Return one visible text line per block or table row, deterministically."""
    parser = _Flattener()
    parser.feed(html.decode("utf-8", errors="replace"))
    parser.close()
    return parser.finish()


def _loan_heading_number(line: str) -> str | None:
    match = _LOAN_ANY.match(line)
    if match is None:
        return None
    return match.group(1) or match.group(2)


def _norm_asset_id(raw: str) -> str:
    cleaned = _FOOTNOTE_TAIL.sub("", raw.strip()).strip()
    cleaned = re.sub(r"^(?:loan\s*)?(?:#|no\.?)\s*", "", cleaned, flags=re.IGNORECASE).strip()
    match = re.match(r"^0+(\d)(.*)$", cleaned)
    if match:
        cleaned = match.group(1) + match.group(2)
    return cleaned.upper()


def _loan_heading(line: str, number: str) -> bool:
    found = _loan_heading_number(line)
    if found is None:
        return False
    return _norm_asset_id(found) == _norm_asset_id(number)


def _is_row(line: str) -> bool:
    return " | " in line


def _cell_at(line: str, col: int) -> str:
    cells = line.split(" | ")
    return cells[col].strip() if col < len(cells) else ""


def _first_cell(line: str) -> str:
    return line.split(" | ", 1)[0].strip()


def _cell_matches_number(cell: str, number: str) -> bool:
    cleaned = _norm_asset_id(cell)
    if not cleaned:
        return False
    return cleaned == _norm_asset_id(number)


def is_header_label(cell: str) -> bool:
    """Return True when a cell is an annex-table loan-id header label."""
    return _HEADER_LABEL.match(cell.strip()) is not None


def _header_id_col(line: str, min_cols: int = 5) -> int | None:
    if not _is_row(line):
        return None
    cells = line.split(" | ")
    if len(cells) < min_cols:
        return None
    # Prefer a non-prefix loan-id column over a leading prefix label like Seq./Control No.
    for col in range(min(3, len(cells) - min_cols + 1)):
        if not all(cells[p].strip().lower() in _PREFIX_COL0_LABELS for p in range(col)):
            break
        if col > 0 and is_header_label(cells[col]):
            return col
    if is_header_label(cells[0]):
        return 0
    return None


def _is_header_line(line: str) -> bool:
    return _header_id_col(line, min_cols=5) is not None


def _is_whole_loan_header(line: str, context_lines: list[str] | None = None) -> int | None:
    col = _header_id_col(line, min_cols=3)
    if col is None:
        return None
    if _WHOLE_LOAN_KW.search(line):
        return col
    if context_lines:
        for prev in context_lines:
            if not _is_row(prev) and _WHOLE_LOAN_KW.search(prev):
                return col
    return None


def _annex_header_index(lines: list[str]) -> int | None:
    candidates = [
        (i, col) for i, line in enumerate(lines)
        if (col := _header_id_col(line, min_cols=5)) is not None
    ]
    for index, col in candidates:
        rows = [
            j for j in range(index + 1, min(index + 4, len(lines)))
            if _is_row(lines[j])
        ]
        if any(_cell_matches_number(_cell_at(lines[j], col), "1") for j in rows):
            return index
    return candidates[-1][0] if candidates else None


def _annex_headers(lines: list[str]) -> tuple[list[tuple[int, int]], int]:
    first = _annex_header_index(lines)
    if first is None:
        return [], len(lines)
    end = next(
        (
            i for i in range(first + 1, len(lines))
            if _ANNEX_NEXT.match(lines[i])
        ),
        len(lines),
    )
    found = [
        (i, col) for i in range(first, end)
        if (col := _header_id_col(lines[i], min_cols=5)) is not None
    ]
    return found, end


def _summary_indices(
    lines: list[str], number: str, header: int | None
) -> list[int] | None:
    start = next(
        (i for i, line in enumerate(lines) if _loan_heading(line, number)), None
    )
    if start is None:
        return None
    end = len(lines)
    for i in range(start + 1, len(lines)):
        other = _loan_heading_number(lines[i])
        if (
            (other is not None and not _loan_heading(lines[i], number))
            or _ANNEX.match(lines[i])
            or (header is not None and i == header)
        ):
            end = i
            break
    return list(range(start, end))


_PAGE_BREAK = re.compile(
    r"^(?:(?:Page\s+)?A-\d+(?:-\d+)?|\d+|Annex\s+A(?:-?\d+)?\b.*\(continued\)|\(continued\))$",
    re.IGNORECASE,
)


def _is_page_break(line: str) -> bool:
    return _PAGE_BREAK.match(line.strip()) is not None


def _chunk_indices(
    lines: list[str], header: int, stop: int, number: str, id_col: int = 0
) -> list[int] | None:
    own = None
    i = header + 1
    while i < stop and (_is_row(lines[i]) or _is_page_break(lines[i])):
        if _is_row(lines[i]) and _cell_matches_number(_cell_at(lines[i], id_col), number):
            own = i
            break
        i += 1
    if own is None:
        return None
    indices = [header, own]
    for i in range(own + 1, stop):
        if _is_row(lines[i]) and _cell_at(lines[i], id_col) == "":
            indices.append(i)
        else:
            break
    return indices


def _whole_loan_table_chunks(
    lines: list[str], number: str, limit: int, covered: set[int]
) -> list[list[int]]:
    """Surface split/whole-loan summary tables appearing before Annex A."""
    wl_headers = []
    for i in range(limit):
        ctx = lines[max(0, i - 4):i]
        col = _is_whole_loan_header(lines[i], context_lines=ctx)
        if col is not None:
            wl_headers.append((i, col))
    chunks: list[list[int]] = []
    for pos, (hdr, col) in enumerate(wl_headers):
        stop = wl_headers[pos + 1][0] if pos + 1 < len(wl_headers) else limit
        chunk = _chunk_indices(lines, hdr, stop, number, id_col=col)
        if chunk is None:
            continue
        if all(idx in covered for idx in chunk):
            continue
        chunks.append(chunk)
        covered.update(chunk)
    return chunks


def _render_passage(
    number: int, indices: list[int], lines: list[str], file: str,
    budget: int | None = None,
) -> str | None:
    included: list[tuple[int, str]] = []
    used = 0
    rows = 0
    provisional = "## P{0} (file: {1}, lines {2}-{3})\n".format(
        number, file, indices[0] + 1, indices[-1] + 1
    )
    if budget is not None and len(provisional) > budget:
        return None
    for index in indices:
        text = lines[index]
        rendered = "{0}: {1}\n".format(index + 1, text)
        is_row = _is_row(text)
        if used + len(rendered) > _MAX_PASSAGE_CHARS:
            break
        if budget is not None and len(provisional) + used + len(rendered) > budget:
            break
        if is_row and rows >= _MAX_PASSAGE_ROWS:
            break
        included.append((index, rendered))
        used += len(rendered)
        if is_row:
            rows += 1

    first = included[0][0] + 1 if included else indices[0] + 1
    last = included[-1][0] + 1 if included else indices[0] + 1
    header = "## P{0} (file: {1}, lines {2}-{3})\n".format(
        number, file, first, last
    )
    body = "".join(rendered for _, rendered in included)
    if len(included) < len(indices):
        omitted_first = included[-1][0] + 2 if included else indices[0] + 1
        omitted_last = indices[-1] + 1
        truncation = "[truncated: lines {0}-{1} omitted]\n".format(
            omitted_first, omitted_last
        )
    else:
        truncation = ""
    return header + body + truncation


def cut(
    lines: list[str],
    asset_number: str,
    file: str = "sources/prospectus/lines.txt",
) -> str:
    """Render the summary, whole-loan table, and annex passages for one loan."""
    number = str(asset_number)
    blocks: list[str] = []
    passage_no = 0
    used = 0
    covered: set[int] = set()

    def add(indices: list[int]) -> None:
        nonlocal used
        nonlocal passage_no
        passage_no += 1
        covered.update(indices)
        remaining = _MAX_TOTAL_CHARS - used
        rendered = _render_passage(passage_no, indices, lines, file, remaining)
        first = indices[0] + 1
        last = indices[-1] + 1
        if rendered is None or len(rendered) > remaining:
            header = "## P{0} (file: {1}, lines {2}-{3})\n".format(
                passage_no, file, first, last
            )
            blocks.append(header)
            blocks.append(
                "[truncated: lines {0}-{1} omitted]\n".format(first, last)
            )
            return
        blocks.append(rendered)
        used += len(rendered)

    headers, annex_end = _annex_headers(lines)
    first_header = headers[0][0] if headers else None
    summary = _summary_indices(lines, number, first_header)
    if summary is None:
        blocks.append("no summary section found for loan {0}\n".format(number))
    else:
        add(summary)

    wl_limit = first_header if first_header is not None else len(lines)
    for chunk in _whole_loan_table_chunks(lines, number, wl_limit, covered):
        add(chunk)

    found = False
    for position, (header, id_col) in enumerate(headers):
        stop = headers[position + 1][0] if position + 1 < len(headers) else annex_end
        annex = _chunk_indices(lines, header, stop, number, id_col=id_col)
        if annex is None:
            continue
        add(annex)
        found = True
    if not found:
        blocks.append("no annex row found for loan {0}\n".format(number))

    if summary is None and not found:
        base_match = re.fullmatch(r"(\d+)[A-Za-z]+", number)
        if base_match:
            return cut(lines, base_match.group(1), file=file)

    return "".join(blocks)
