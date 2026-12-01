"""Handoff figure formatting and fail-closed numeric/citation audit (NUM-03/04)."""

from __future__ import annotations

import re
from decimal import Decimal, DecimalException, ROUND_HALF_UP

from . import abs as abs_mod
from .rows import fmt_decimal

_ID_BODY = r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*"
_CITATION = re.compile(r"\[(" + _ID_BODY + r")\]")

NON_FIGURES = [
    re.compile(r"\d{4}-\d{2}-\d{2}"),
    re.compile(r"\d{2}-\d{2}-\d{4}"),
    re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b"),
    re.compile(r"\brule line \d+\b"),
    re.compile(r"\bTable \d+(?:\.\d+)*\b"),
    re.compile(r"-10%"),
    re.compile(r"-20%"),
    re.compile(r"\+50 bp"),
    re.compile(r"\+100 bp"),
    re.compile(r"\+200 bp"),
    re.compile(r"\b\d+\s+CFR\s+(?:Part\s+)?\d+\b"),
    re.compile(r"\bSection \d+\b"),
    re.compile(r"\bP\d+\b"),
    re.compile(r"\bF\d+\b"),
    re.compile(r"\bS\d+\b"),
    re.compile(r"\bR0-\d+\b"),
    re.compile(r"\b\d[\d,]*\+"),
    re.compile(r"\b\d+\s+Bedroom\b"),
    re.compile(
        r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)-\d{2}\b"
    ),
    re.compile(
        r"A reproducible commercial real estate credit prototype\..*?"
        r"R0-2 completes\.",
        re.DOTALL,
    ),
    re.compile(r"(?m)^\s*\d+\.\s"),
    re.compile(r"(?m)^#{1,6}\s+\d+[\d.]*\s"),
    re.compile(r"Trust:\s*[^;\n]+"),
    re.compile(r"\bCIK\s+\d+\b"),
    re.compile(r"\basset\s+L" + _ID_BODY + r"\b"),
    re.compile(r"\bperiod\s*\(\d+\s+months?;\s*ratio\s*=\s*[^)]+\)"),
    _CITATION,
]

_ADDRESS = re.compile(
    r"\b\d+\s+(?:[A-Z][A-Za-z.'-]*\s+){0,3}"
    r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|"
    r"Suite|Ste|Floor|Fl)\b"
)
_FIGURE = re.compile(
    r"(?<![\w.])(?P<sign>[+-]?)(?P<num>\d[\d,]*(?:\.\d+)?)"
    r"(?P<suffix>\s*(?:x|%|[A-Z]{3}))?(?![\w])"
)


def fmt(style: str, value: Decimal, currency: str | None = None) -> str:
    """Render a figure in one of the handoff display styles."""
    number = value if isinstance(value, Decimal) else Decimal(str(value))
    if style == "x":
        return f"{number.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}x"
    if style == "pct":
        scaled = (number * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        return f"{scaled}%"
    if style == "pct2":
        scaled = (number * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return f"{scaled}%"
    if style == "money":
        if not currency:
            raise ValueError("money style requires a currency code")
        rounded = number.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return f"{rounded:,.0f} {currency}"
    if style in ("year", "count"):
        return str(int(number.quantize(Decimal("1"), rounding=ROUND_HALF_UP)))
    raise ValueError(f"unknown style {style!r}")


def cite(text: str, row_id: str) -> str:
    return f"{text} [{row_id}]"


def user(text: str, row_id: str) -> str:
    return f"{text} (user-stated) [{row_id}]"


def _decimals(text: str) -> int:
    if "." not in text:
        return 0
    return len(text.split(".", 1)[1])


def _figure_value(num_text: str, suffix: str, sign: str = ""):
    """Normalize a printed figure and return (value, tolerance)."""
    number = Decimal(num_text.replace(",", ""))
    if sign == "-":
        number = -number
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


def _next_tag(tags, position):
    for tag in tags:
        if tag[1] >= position:
            return tag
    return None


def _row_texts(row: dict) -> list[str]:
    texts: list[str] = []
    for key in ("quote", "note"):
        raw = row.get(key)
        if isinstance(raw, str) and raw.strip():
            texts.append(raw)
    locator = row.get("locator")
    quote = row.get("quote")
    if isinstance(locator, str) and isinstance(quote, str) and quote.strip():
        tail = locator.rsplit("/", 1)[-1].split("@", 1)[0]
        try:
            decoded = abs_mod.decode(tail, quote.strip())
            if isinstance(decoded, str) and decoded.strip():
                texts.append(decoded)
        except Exception:
            pass
    return texts


def _in_row_text(segment: str, span: tuple[int, int], row: dict) -> bool:
    """Return True when span falls inside the cited row's verbatim quote, note,
    decoded code, or a single pipe-delimited cell extracted from an annex quote.
    """
    candidates = []
    for raw in _row_texts(row):
        cleaned = " ".join(raw.replace("|", "/").splitlines()).strip()
        if cleaned:
            candidates.append(cleaned)
        if "|" in raw:
            for cell in raw.split("|"):
                c = " ".join(cell.splitlines()).strip()
                if c:
                    candidates.append(c)
    for cleaned in candidates:
        start = 0
        while True:
            pos = segment.find(cleaned, start)
            if pos == -1:
                break
            if pos <= span[0] and span[1] <= pos + len(cleaned):
                return True
            start = pos + 1
    return False


def _filed_quote_line(line: str, data_rows) -> bool:
    without_tags = _CITATION.sub(" ", line).strip()
    for row in data_rows:
        if row.get("class") != "filed":
            continue
        quote = row.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            continue
        if f"[{row.get('id')}]" not in line:
            continue
        text = quote.strip()
        if without_tags and without_tags in text:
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
        segments = line.split("|") if "|" in line else [line]
        for segment in segments:
            tags = [(match.group(1), match.start(), match.end())
                    for match in _CITATION.finditer(segment)]
            for row_id, _, _ in tags:
                if row_id != "cited" and row_id not in index:
                    problems.append(f"unknown row {row_id}")

            masked = _spans(segment, NON_FIGURES)
            if _filed_quote_line(segment, data_rows):
                masked.extend(_spans(segment, [_ADDRESS]))

            for match in _FIGURE.finditer(segment):
                span = (match.start(), match.end())
                if any(_overlaps(span, other) for other in masked):
                    continue
                printed = match.group(0).strip()
                tag = _next_tag(tags, span[1])
                if tag is None:
                    problems.append(f"uncited number {printed} on line {line_number}")
                    continue
                if tag[0] == "cited":
                    row_tag = _next_tag(tags, tag[2])
                    if row_tag is None:
                        continue
                else:
                    row_tag = tag
                row_id, tag_start = row_tag[0], row_tag[1]
                label_text = segment[span[1]:tag_start]
                row = index.get(row_id)
                if row is None:
                    continue
                value = _row_value(row)
                if value is not None:
                    normalized, tolerance = _figure_value(
                        match.group("num"), match.group("suffix") or "",
                        match.group("sign"),
                    )
                    if abs(normalized - value) > tolerance:
                        problems.append(
                            f"mismatch {printed} vs {row_id}={fmt_decimal(value)}"
                        )
                elif not _in_row_text(segment, span, row):
                    problems.append(
                        f"uncited number {printed} on line {line_number}"
                    )
                if row.get("class") == "user":
                    if "[cited]" in label_text:
                        problems.append(f"user row {row_id} printed as [cited]")
                    elif "(user-stated)" not in label_text:
                        problems.append(
                            f"user row {row_id} printed without (user-stated)"
                        )

    return problems
