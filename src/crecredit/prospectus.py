"""Flatten a 424B2 prospectus to visible text lines and cut per-loan passages.

``flatten`` turns HTML bytes into one line per visible block or table row;
table cells on a row are joined by `` | ``. ``cut`` selects one loan's summary
section and annex row from those lines and renders ``passages.md`` text.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

_MAX_PASSAGE_CHARS = 8000
_MAX_PASSAGE_ROWS = 100
_MAX_TOTAL_CHARS = 150000

_LOAN_ANY = re.compile(
    r"^(?:LOAN|Loan)\s+(?:#|No\.)\s*(\d+)\b", re.IGNORECASE
)
_ANNEX = re.compile(r"^(ANNEX|Annex) A\b", re.IGNORECASE)
_ANNEX_NEXT = re.compile(r"^(ANNEX|Annex) [B-Z]\b", re.IGNORECASE)
_HEADER_LABEL = re.compile(
    r"^(?:(?:mortgage\s+)?loan\s*)?"
    r"(?:#|no\.?|number|id(?:\s+(?:#|no\.?|number))?)$",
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


def _loan_heading(line: str, number: str) -> bool:
    return re.match(
        r"^(?:LOAN|Loan)\s+(?:#|No\.)\s*" + re.escape(number) + r"\b",
        line,
        re.IGNORECASE,
    ) is not None


def _is_row(line: str) -> bool:
    return " | " in line


def _first_cell(line: str) -> str:
    return line.split(" | ", 1)[0].strip()


def is_header_label(cell: str) -> bool:
    """Return True when a cell is an annex-table loan-id header label."""
    return _HEADER_LABEL.match(cell.strip()) is not None


def _is_header_line(line: str) -> bool:
    cells = line.split(" | ")
    return _is_row(line) and len(cells) >= 5 and is_header_label(cells[0])


def _annex_header_index(lines: list[str]) -> int | None:
    candidates = [i for i, line in enumerate(lines) if _is_header_line(line)]
    for index in candidates:
        rows = [
            j for j in range(index + 1, min(index + 4, len(lines)))
            if _is_row(lines[j])
        ]
        if any(_first_cell(lines[j]) == "1" for j in rows):
            return index
    return candidates[-1] if candidates else None


def _annex_headers(lines: list[str]) -> tuple[list[int], int]:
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
    return [i for i in range(first, end) if _is_header_line(lines[i])], end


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
        match = _LOAN_ANY.match(lines[i])
        if (
            (match is not None and match.group(1) != number)
            or _ANNEX.match(lines[i])
            or (header is not None and i == header)
        ):
            end = i
            break
    return list(range(start, end))


def _chunk_indices(
    lines: list[str], header: int, stop: int, number: str
) -> list[int] | None:
    own = None
    i = header + 1
    while i < stop and _is_row(lines[i]):
        if _first_cell(lines[i]) == number:
            own = i
            break
        i += 1
    if own is None:
        return None
    indices = [header, own]
    for i in range(own + 1, stop):
        if _is_row(lines[i]) and _first_cell(lines[i]) == "":
            indices.append(i)
        else:
            break
    return indices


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
    """Render the summary and annex passages for one loan as passages.md text."""
    number = str(asset_number)
    blocks: list[str] = []
    passage_no = 0
    used = 0

    def add(indices: list[int]) -> None:
        nonlocal used
        nonlocal passage_no
        passage_no += 1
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
    summary = _summary_indices(
        lines, number, headers[0] if headers else None
    )
    if summary is None:
        blocks.append("no summary section found for loan {0}\n".format(number))
    else:
        add(summary)

    found = False
    for position, header in enumerate(headers):
        stop = headers[position + 1] if position + 1 < len(headers) else annex_end
        annex = _chunk_indices(lines, header, stop, number)
        if annex is None:
            continue
        add(annex)
        found = True
    if not found:
        blocks.append("no annex row found for loan {0}\n".format(number))

    return "".join(blocks)
