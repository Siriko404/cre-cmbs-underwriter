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

_PASSAGE_RESERVE = 256
_TOTAL_RESERVE = 64

_LOAN_ANY = re.compile(r"^LOAN #\d+\b", re.IGNORECASE)
_ANNEX = re.compile(r"^ANNEX\b", re.IGNORECASE)

_SKIP_TAGS = frozenset({"head", "script", "style", "noscript"})
_BLOCK_TAGS = frozenset({
    "p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "ul", "ol",
    "section", "article", "header", "footer", "blockquote", "table", "hr",
})


def _collapse(value: str) -> str:
    return " ".join(value.split())


class _Flattener(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self._parts: list[str] = []
        self._cells: list[str] = []
        self._cell_parts: list[str] = []
        self._in_row = False
        self._in_cell = False
        self._skip = 0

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
            self._cell_parts.append(text)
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
                self._cell_parts.append(" ")
            elif not self._in_row:
                self._flush()
            return
        if tag == "tr":
            self._flush()
            self._in_row = True
            self._cells = []
            return
        if tag in ("td", "th"):
            self._in_cell = True
            self._cell_parts = []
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
            if self._in_cell:
                self._cells.append(" ".join(self._cell_parts).strip())
                self._in_cell = False
            return
        if tag == "tr":
            self._in_row = False
            cells = self._cells
            self._cells = []
            if any(cells):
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
    return re.match(r"^LOAN #" + re.escape(number) + r"\b", line, re.IGNORECASE) is not None


def _is_row(line: str) -> bool:
    return " | " in line


def _first_cell(line: str) -> str:
    return line.split(" | ", 1)[0].strip()


def _summary_indices(lines: list[str], number: str) -> list[int] | None:
    start = next(
        (i for i, line in enumerate(lines) if _loan_heading(line, number)), None
    )
    if start is None:
        return None
    end = len(lines) - 1
    for i in range(start + 1, len(lines)):
        if _LOAN_ANY.match(lines[i]) or _ANNEX.match(lines[i]):
            end = i - 1
            break
    return list(range(start, end + 1))


def _annex_indices(lines: list[str], number: str) -> list[int] | None:
    start = next((i for i, line in enumerate(lines) if _ANNEX.match(line)), None)
    if start is None:
        return None
    header = next(
        (i for i in range(start + 1, len(lines)) if _is_row(lines[i])), None
    )
    if header is None:
        return None
    own = next(
        (
            i
            for i in range(header + 1, len(lines))
            if _is_row(lines[i]) and _first_cell(lines[i]) == number
        ),
        None,
    )
    if own is None:
        return None
    indices = [header, own]
    for i in range(own + 1, len(lines)):
        if _is_row(lines[i]) and _first_cell(lines[i]) == "":
            indices.append(i)
        else:
            break
    return indices


def _render_passage(
    number: int, indices: list[int], lines: list[str], file: str
) -> str:
    included: list[tuple[int, str]] = []
    used = 0
    rows = 0
    budget = _MAX_PASSAGE_CHARS - _PASSAGE_RESERVE
    for index in indices:
        text = lines[index]
        rendered = "{0}: {1}\n".format(index + 1, text)
        is_row = _is_row(text)
        if used + len(rendered) > budget:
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

    summary = _summary_indices(lines, number)
    if summary is None:
        blocks.append("no summary section found for loan {0}\n".format(number))
    else:
        passage_no += 1
        blocks.append(_render_passage(passage_no, summary, lines, file))

    annex = _annex_indices(lines, number)
    if annex is None:
        blocks.append("no annex row found for loan {0}\n".format(number))
    else:
        passage_no += 1
        blocks.append(_render_passage(passage_no, annex, lines, file))

    text = "".join(blocks)
    if len(text) > _MAX_TOTAL_CHARS:
        kept = text[: _MAX_TOTAL_CHARS - _TOTAL_RESERVE]
        seen = [int(match.group(1)) for match in re.finditer(r"(?m)^(\d+): ", kept)]
        omitted_first = seen[-1] + 1 if seen else 1
        truncation = "[truncated: lines {0}-{1} omitted]\n".format(
            omitted_first, len(lines)
        )
        text = kept + truncation
    return text
