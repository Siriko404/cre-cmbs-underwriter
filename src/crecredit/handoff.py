"""Handoff figure formatting and fail-closed numeric/citation audit (NUM-03/04)."""

from __future__ import annotations

import re
from decimal import Decimal, DecimalException

from .rows import fmt_decimal

_ID_BODY = r"[A-Za-z0-9_]+"
_CITATION = re.compile(r"\[(" + _ID_BODY + r")\]")
_ADJACENT = re.compile(r"\s*(?:\(user-stated\)\s*)?\[(" + _ID_BODY + r")\]")

NON_FIGURES = [
    re.compile(r"\d{4}-\d{2}-\d{2}"),
    re.compile(r"\d{2}-\d{2}-\d{4}"),
    re.compile(r"\brule line \d+\b"),
    re.compile(r"\bTable \d+(?:\.\d+)*\b"),
    re.compile(r"[+-]\d+(?:\.\d+)?\s*bp\b"),
    re.compile(r"[+-]\d+(?:\.\d+)?%"),
    re.compile(r"\b\d+\s+CFR\s+\d+\b"),
    re.compile(r"\bSection \d+\b"),
    re.compile(r"\bP\d+\b"),
    re.compile(r"\bF\d+\b"),
    re.compile(r"\bS\d+\b"),
    _CITATION,
]

_ADDRESS = re.compile(
    r"\b\d+\s+(?:[A-Z][A-Za-z.'-]*\s+){0,3}"
    r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|"
    r"Suite|Ste|Floor|Fl)\b"
)
_FIGURE = re.compile(
    r"(?<![\w.])(?P<num>\d[\d,]*(?:\.\d+)?)"
    r"(?P<suffix>\s*(?:x|%|[A-Z]{3}))?"
)


def fmt(style: str, value: Decimal, currency: str | None = None) -> str:
    """Render a figure in one of the handoff display styles."""
    number = value if isinstance(value, Decimal) else Decimal(str(value))
    if style == "x":
        return f"{number.quantize(Decimal('0.01'))}x"
    if style == "pct":
        return f"{(number * 100).quantize(Decimal('0.1'))}%"
    if style == "pct2":
        return f"{(number * 100).quantize(Decimal('0.01'))}%"
    if style == "money":
        if not currency:
            raise ValueError("money style requires a currency code")
        return f"{number:,.0f} {currency}"
    if style in ("year", "count"):
        return str(int(number))
    raise ValueError(f"unknown style {style!r}")


def cite(text: str, row_id: str) -> str:
    return f"{text} [{row_id}]"


def user(text: str, row_id: str) -> str:
    return f"{text} (user-stated) [{row_id}]"


def _decimals(text: str) -> int:
    if "." not in text:
        return 0
    return len(text.split(".", 1)[1])


def _figure_value(num_text: str, suffix: str):
    """Normalize a printed figure and return (value, tolerance)."""
    number = Decimal(num_text.replace(",", ""))
    digits = _decimals(num_text)
    if suffix.strip() == "%":
        number /= Decimal(100)
        digits += 2
    tolerance = Decimal("0.5") * (Decimal(10) ** -digits) + Decimal("1e-12")
    return number, tolerance


def _row_value(row: dict):
    value = row.get("value")
    if value is None or value == "":
        return None
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (DecimalException, ValueError, TypeError):
        return None
    return number if number.is_finite() else None


def _spans(line: str, patterns):
    return [(match.start(), match.end()) for pattern in patterns
            for match in pattern.finditer(line)]


def _overlaps(a, b) -> bool:
    return a[0] < b[1] and a[1] > b[0]


def _filed_quote_line(line: str, data_rows) -> bool:
    for row in data_rows:
        if row.get("class") != "filed":
            continue
        quote = row.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            continue
        if quote.strip() in line and f"[{row.get('id')}]" in line:
            return True
    return False


def audit(md: str, data_rows, calcs_rows) -> list[str]:
    """Return problems found in a handoff page; empty list means clean."""
    problems: list[str] = []
    index = {}
    for row in data_rows:
        if isinstance(row.get("id"), str):
            index[row["id"]] = row
    for row in calcs_rows:
        if isinstance(row.get("id"), str):
            index[row["id"]] = row

    for row in data_rows:
        cls, source = row.get("class"), row.get("source")
        if not (isinstance(cls, str) and cls.strip()) or not (
            isinstance(source, str) and source.strip()
        ):
            problems.append(f"data row {row.get('id')} missing class or source")

    for line_number, line in enumerate(md.splitlines(), start=1):
        citations = [match.group(1) for match in _CITATION.finditer(line)]
        for row_id in citations:
            if row_id != "cited" and row_id not in index:
                problems.append(f"unknown row {row_id}")

        masked = _spans(line, NON_FIGURES)
        if _filed_quote_line(line, data_rows):
            masked.extend(_spans(line, [_ADDRESS]))

        for match in _FIGURE.finditer(line):
            span = (match.start(), match.end())
            if any(_overlaps(span, other) for other in masked):
                continue
            printed = match.group(0).strip()
            adjacent = _ADJACENT.match(line, match.end())
            if adjacent is None:
                problems.append(f"uncited number {printed} on line {line_number}")
                continue
            row_id = adjacent.group(1)
            if row_id == "cited":
                continue
            row = index.get(row_id)
            if row is None:
                continue
            value = _row_value(row)
            if value is None:
                continue
            normalized, tolerance = _figure_value(
                match.group("num"), match.group("suffix") or ""
            )
            if abs(normalized - value) > tolerance:
                problems.append(
                    f"mismatch {printed} vs {row_id}={fmt_decimal(value)}"
                )

        for row_id in citations:
            if row_id == "cited":
                continue
            row = index.get(row_id)
            if row is None or row.get("class") != "user":
                continue
            if "[cited]" in line:
                problems.append(f"user row {row_id} printed as [cited]")
            elif "(user-stated)" not in line:
                problems.append(f"user row {row_id} printed without (user-stated)")

    return problems
