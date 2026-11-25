"""In-memory row constructors shared by every cre-credit step."""

from __future__ import annotations

from decimal import Decimal


def fmt_decimal(v: Decimal | None) -> str:
    """Plain decimal text: no exponent, no separators, trailing zeros stripped."""
    if v is None:
        return ""
    d = v if isinstance(v, Decimal) else Decimal(str(v))
    text = format(d, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def derived(
    row_id, value: Decimal, inputs: list[str], formula: str,
    unit: str = "", policy_line: str = "",
) -> dict:
    return {
        "id": row_id,
        "kind": "derived",
        "value": value,
        "inputs": list(inputs),
        "formula": formula,
        "unit": unit,
        "policy_line": policy_line,
    }


def note(
    row_id, text: str, refs: list[str],
    unit: str = "", policy_line: str = "",
) -> dict:
    return {
        "id": row_id,
        "kind": "note",
        "value": None,
        "text": text,
        "refs": list(refs),
        "unit": unit,
        "policy_line": policy_line,
    }


def data_row(id, value, unit, cls, source, locator, quote, as_of) -> dict:
    return {
        "id": id,
        "value": value,
        "unit": unit,
        "class": cls,
        "source": source,
        "locator": locator,
        "quote": quote,
        "as_of": as_of,
    }
