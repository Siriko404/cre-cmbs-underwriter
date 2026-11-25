"""NUM-01: independent recompute from raw XML text + quotes.

This module deliberately does not import any ``crecredit`` calc module: it
parses the XML itself and applies its own formulas so it can check the pipeline
without sharing its arithmetic.
"""

from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
from decimal import Decimal, DecimalException
from pathlib import Path

from tests.evidence import write_evidence

_ELEMENTS = {
    "noi": "mostRecentNetOperatingIncomeAmount",
    "ds": "mostRecentDebtServiceAmount",
    "revenue": "mostRecentRevenueAmount",
    "opex": "operatingExpensesAmount",
    "valuation": "mostRecentValuationAmount",
    "occupancy": "mostRecentPhysicalOccupancyPercentage",
    "balance": "reportPeriodEndScheduledLoanBalanceAmount",
}

_RATIO_SUFFIXES = {
    "ltv", "dscr", "dscr_uw", "debt_yield", "cap_rate",
    "breakeven_occupancy", "noi_vs_uw", "occupancy", "occupancy_uw",
    "annualization_ratio", "ratio",
}

_MONEY_MIN = Decimal("0.01")
_MONEY_REL = Decimal("1e-4")
_RATIO_ABS = Decimal("1e-4")


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _number(text):
    if text is None:
        return None
    cleaned = str(text).strip().replace(",", "").replace("$", "").strip()
    if cleaned.startswith("(") and cleaned.endswith(")"):
        cleaned = "-" + cleaned[1:-1]
    if cleaned.endswith("%"):
        cleaned = cleaned[:-1]
    if cleaned in ("", "-", "NAP", "N/A"):
        return None
    try:
        return Decimal(cleaned)
    except (DecimalException, ValueError):
        return None


def _decimal(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (DecimalException, TypeError, ValueError):
        return None


def _values(root, element):
    found = []
    for node in root.iter():
        if _local(node.tag) == element:
            value = _number(node.text)
            if value is not None:
                found.append(value)
    return found


def _quote_value(quote):
    if isinstance(quote, dict):
        for key in ("value", "printed", "quote", "text"):
            if key in quote:
                value = _number(quote[key])
                if value is not None:
                    return value
        return None
    return _number(quote)


def _prefix(asset):
    if isinstance(asset, dict):
        asset = asset.get("asset_number", asset.get("asset", ""))
    text = str(asset).strip()
    if text.upper().startswith("L") and text[1:].isdigit():
        return text
    return "L" + text


def recompute(xml_paths, quotes, asset):
    """Recompute the shared-contract-A figures from raw XML and quotes."""
    prefix = _prefix(asset)
    found = {key: [] for key in _ELEMENTS}
    for path in xml_paths or []:
        root = ET.parse(str(path)).getroot()
        for key, element in _ELEMENTS.items():
            found[key].extend(_values(root, element))

    result = {}
    balance_values = found["balance"]
    balance = sum(balance_values, Decimal(0)) if balance_values else None
    if balance is not None:
        result[prefix + "_balance"] = balance

    noi_values = found["noi"]
    if noi_values:
        noi = sum(noi_values, Decimal(0))
    elif found["revenue"] and found["opex"]:
        noi = sum(found["revenue"], Decimal(0)) - sum(found["opex"], Decimal(0))
    else:
        noi = None
    if noi is not None:
        result[prefix + "_noi"] = noi

    ds_values = found["ds"]
    if ds_values:
        result[prefix + "_ds"] = sum(ds_values, Decimal(0))
    if noi is not None and ds_values:
        ds = sum(ds_values, Decimal(0))
        if ds != 0:
            result[prefix + "_dscr"] = noi / ds

    valuation_values = found["valuation"]
    if valuation_values:
        result[prefix + "_valuation"] = sum(valuation_values, Decimal(0))
    valuation = result.get(prefix + "_valuation")
    if found["occupancy"]:
        result[prefix + "_occupancy"] = found["occupancy"][0]

    if valuation not in (None, 0):
        if balance is not None:
            result[prefix + "_ltv"] = balance / valuation
        if noi is not None:
            result[prefix + "_cap_rate"] = noi / valuation
    if balance not in (None, 0) and noi is not None:
        result[prefix + "_debt_yield"] = noi / balance

    for quote_id, quote in (quotes or {}).items():
        value = _quote_value(quote)
        if value is not None:
            result[quote_id] = value
    return result


def _tolerance(row_id, value):
    suffix = re.sub(r"^L\d+_", "", row_id)
    if suffix in _RATIO_SUFFIXES:
        return _RATIO_ABS
    return max(_MONEY_MIN, _MONEY_REL * abs(value))


def _values_of(rows):
    result = {}
    if isinstance(rows, dict):
        items = rows.items()
    else:
        items = ((row.get("id"), row) for row in rows or [])
    for row_id, row in items:
        if not row_id:
            continue
        result[row_id] = row.get("value") if isinstance(row, dict) else row
    return result


def compare(recomputed, calcs_rows):
    """Return a diff line for every figure outside its tolerance."""
    calcs = _values_of(calcs_rows)
    diffs = []
    for row_id in sorted(recomputed):
        if row_id not in calcs:
            continue
        mine = _decimal(recomputed[row_id])
        theirs = _decimal(calcs[row_id])
        if mine is None or theirs is None:
            if mine is None and theirs is None:
                continue
            diffs.append(
                "{0}: recomputed {1!r} vs calcs {2!r}".format(
                    row_id, recomputed[row_id], calcs[row_id]
                )
            )
            continue
        tolerance = _tolerance(row_id, mine)
        if abs(mine - theirs) > tolerance:
            diffs.append(
                "{0}: recomputed {1} vs calcs {2} (tol {3})".format(
                    row_id, mine, theirs, tolerance
                )
            )
    return diffs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", help="JSON spec: asset/xml_paths/quotes/calcs_rows")
    args = parser.parse_args(argv)
    spec = json.loads(Path(args.input).read_text(encoding="utf-8"))
    recomputed = recompute(
        spec.get("xml_paths", []), spec.get("quotes", {}), spec.get("asset", "")
    )
    diffs = compare(recomputed, spec.get("calcs_rows", []))
    payload = {
        "case": "num01",
        "checked": len(set(recomputed) & set(_values_of(spec.get("calcs_rows", [])))),
        "diff_count": len(diffs),
        "fields": [item.split(":", 1)[0] for item in diffs],
        "pass": not diffs,
    }
    write_evidence("num01_independent_recompute", payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
