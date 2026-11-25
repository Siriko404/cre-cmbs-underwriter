"""NUM-01: independent recompute from raw XML text + quotes.

This module deliberately does not import any ``crecredit`` calc module: it
parses the XML itself, reads thresholds from ``data/cre_policy.json`` and
applies its own Decimal formulas so it can check the pipeline without sharing
its arithmetic.
"""

from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
from decimal import Decimal, DecimalException
from pathlib import Path

from tests.evidence import write_evidence

_POLICY = Path(__file__).resolve().parents[2] / "data" / "cre_policy.json"
_ELEMENTS = {
    "noi": "mostRecentNetOperatingIncomeAmount",
    "ds": "mostRecentDebtServiceAmount",
    "revenue": "mostRecentRevenueAmount",
    "opex": "operatingExpensesAmount",
    "valuation": "mostRecentValuationAmount",
    "occupancy": "mostRecentPhysicalOccupancyPercentage",
    "balance": "reportPeriodEndScheduledLoanBalanceAmount",
    "rate": "reportPeriodInterestRatePercentage",
    "noi_uw": "netOperatingIncomeSecuritizationAmount",
    "dscr_uw_ps": "debtServiceCoverageNetOperatingIncomeSecuritizationPercentage",
    "occupancy_uw": "physicalOccupancySecuritizationPercentage",
    "payment": "periodicPrincipalAndInterestPaymentSecuritizationAmount",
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


def _quote_map(quotes):
    if isinstance(quotes, list):
        return {row.get("id"): row for row in quotes if isinstance(row, dict) and row.get("id")}
    return dict(quotes or {})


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
    match = re.search(r"L\d+$", text, flags=re.IGNORECASE)
    if match:
        return match.group(0).upper()
    if text.isdigit():
        return "L" + text
    return "L" + text


def _asset_number(asset):
    prefix = _prefix(asset)
    return prefix.lstrip("Ll")


def _normal_number(text):
    value = str(text or "").strip().lstrip("Ll")
    return str(int(value)) if value.isdigit() else value


def _asset_roots(root, wanted):
    parents = {child: parent for parent in root.iter() for child in parent}
    selected = []
    for node in root.iter():
        if _local(node.tag) != "assetNumber":
            continue
        if _normal_number(node.text) != wanted:
            continue
        parent = parents.get(node, root)
        if parent not in selected:
            selected.append(parent)
    return selected


def _policy():
    return json.loads(_POLICY.read_text(encoding="utf-8"))


def _constant(rate, years):
    monthly = rate / Decimal(12)
    periods = Decimal(12) * years
    return Decimal(12) * monthly / (
        Decimal(1) - (Decimal(1) + monthly) ** (-periods)
    )


def _noi_tag(value):
    percent = abs(Decimal(str(value))) * Decimal(100)
    return "noi_m{0}".format(int(percent))


def _bp_tag(label, value):
    return "{0}_p{1}".format(label, int(abs(Decimal(str(value)))))


_MEASURES = (
    "noi", "ds", "dscr", "ltv", "debt_yield", "cap_rate",
    "breakeven_occupancy", "noi_vs_uw", "dscr_uw", "occupancy_uw",
)
_STRUCTURES = ("S1", "S2")
_STRUCTURE_FIELDS = (
    "amount_dscr", "amount_ltv", "amount_dy", "amount", "dscr_at_amount",
)


def _pinned_ids(prefix):
    sens = _policy()["sensitivity"]
    tags = (
        [_noi_tag(value) for value in sens["noi"]]
        + [_bp_tag("cap", value) for value in sens["cap_rate_bp"]]
        + [_bp_tag("rate", value) for value in sens["rate_bp"]]
    )
    ids = {prefix + "_" + name for name in _MEASURES}
    for tag in tags:
        ids.add(prefix + "_sens_" + tag + "_dscr")
        ids.add(prefix + "_sens_" + tag + "_ltv")
    for structure in _STRUCTURES:
        for field in _STRUCTURE_FIELDS:
            ids.add(prefix + "_" + structure + "_" + field)
    return ids


def recompute(xml_paths, quotes, asset):
    """Recompute the pinned figures from raw XML, quotes and policy."""
    prefix = _prefix(asset)
    wanted = _asset_number(asset)
    found = {key: [] for key in _ELEMENTS}
    for path in xml_paths or []:
        root = ET.parse(str(path)).getroot()
        for asset_root in _asset_roots(root, wanted):
            for key, element in _ELEMENTS.items():
                found[key].extend(_values(asset_root, element))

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
    ds = sum(ds_values, Decimal(0)) if ds_values else None
    if ds is not None:
        result[prefix + "_ds"] = ds
    if noi is not None and ds:
        result[prefix + "_dscr"] = noi / ds

    valuation_values = found["valuation"]
    if valuation_values:
        result[prefix + "_valuation"] = sum(valuation_values, Decimal(0))
    valuation = result.get(prefix + "_valuation")
    rate = found["rate"][0] if found["rate"] else None

    if valuation not in (None, 0):
        if balance is not None:
            result[prefix + "_ltv"] = balance / valuation
        if noi is not None:
            result[prefix + "_cap_rate"] = noi / valuation
    if balance not in (None, 0) and noi is not None:
        result[prefix + "_debt_yield"] = noi / balance

    noi_uw_values = found["noi_uw"]
    noi_uw = sum(noi_uw_values, Decimal(0)) if noi_uw_values else None
    if noi is not None and noi_uw:
        result[prefix + "_noi_vs_uw"] = noi / noi_uw - Decimal(1)
    if found["dscr_uw_ps"]:
        result[prefix + "_dscr_uw"] = found["dscr_uw_ps"][0]
    elif noi_uw is not None and found["payment"]:
        payment = sum(found["payment"], Decimal(0))
        if payment:
            result[prefix + "_dscr_uw"] = noi_uw / (Decimal(12) * payment)
    if found["occupancy_uw"]:
        result[prefix + "_occupancy_uw"] = found["occupancy_uw"][0]
    opex = sum(found["opex"], Decimal(0)) if found["opex"] else None
    revenue = sum(found["revenue"], Decimal(0)) if found["revenue"] else None
    occupancy = found["occupancy"][0] if found["occupancy"] else None
    if opex is not None and revenue and occupancy and ds is not None:
        grossed = revenue / occupancy
        if grossed:
            result[prefix + "_breakeven_occupancy"] = (opex + ds) / grossed

    policy = _policy()
    sens = policy["sensitivity"]
    years = _decimal(sens["refinance_amortization_years"])
    cap_rate = result.get(prefix + "_cap_rate")
    for shock in sens["noi"]:
        tag = _noi_tag(shock)
        shocked = noi * (Decimal(1) + _decimal(shock)) if noi is not None else None
        if shocked is not None and ds:
            result[prefix + "_sens_" + tag + "_dscr"] = shocked / ds
        if shocked is not None and cap_rate and balance is not None:
            result[prefix + "_sens_" + tag + "_ltv"] = balance / (shocked / cap_rate)
    for shock in sens["cap_rate_bp"]:
        tag = _bp_tag("cap", shock)
        if cap_rate is not None:
            result[prefix + "_sens_" + tag + "_dscr"] = result.get(prefix + "_dscr")
            shocked = cap_rate + _decimal(shock) / Decimal(10000)
            if shocked and noi is not None and balance is not None:
                result[prefix + "_sens_" + tag + "_ltv"] = balance / (noi / shocked)
    for shock in sens["rate_bp"]:
        tag = _bp_tag("rate", shock)
        if rate is not None and balance and noi is not None and years:
            shocked_rate = rate + _decimal(shock) / Decimal(10000)
            constant = _constant(shocked_rate, years)
            if constant:
                result[prefix + "_sens_" + tag + "_dscr"] = noi / (balance * constant)
        if valuation not in (None, 0) and balance is not None:
            result[prefix + "_sens_" + tag + "_ltv"] = balance / valuation

    sizing = policy["sizing"]
    sizing_dscr = _decimal(sizing["dscr"])
    sizing_ltv = _decimal(sizing["ltv"])
    sizing_dy = _decimal(sizing["debt_yield"])
    for structure, terms in policy["structures"].items():
        if not re.fullmatch(r"S\d+", structure):
            continue
        constant = None
        if rate is not None and terms.get("amortization_years"):
            term_years = _decimal(terms["amortization_years"])
            if term_years:
                constant = _constant(rate + _decimal(terms["rate_add"]), term_years)
        amounts = {}
        if noi is not None and constant and sizing_dscr:
            amounts["amount_dscr"] = noi / (sizing_dscr * constant)
        if valuation is not None and sizing_ltv:
            amounts["amount_ltv"] = sizing_ltv * valuation
        if noi is not None and sizing_dy:
            amounts["amount_dy"] = noi / sizing_dy
        for suffix, value in amounts.items():
            result[prefix + "_" + structure + "_" + suffix] = value
        if amounts:
            amount = min(amounts.values())
            result[prefix + "_" + structure + "_amount"] = amount
            if noi is not None and constant and amount:
                result[prefix + "_" + structure + "_dscr_at_amount"] = (
                    noi / (amount * constant)
                )

    for quote_id, quote in _quote_map(quotes).items():
        if quote_id in result:
            continue
        if isinstance(quote, dict) and quote.get("kind") in ("derived", "note"):
            continue
        value = _quote_value(quote)
        if value is not None:
            result[quote_id] = value
    return result


def _tolerance(row_id, value):
    suffix = re.sub(r"^L\d+_", "", row_id)
    shock_ratio = suffix.startswith("sens_") and suffix.endswith(
        ("_dscr", "_ltv")
    )
    if suffix in _RATIO_SUFFIXES or shock_ratio or suffix.endswith("_dscr_at_amount"):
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
    prefix = next((key[:-4] for key in recomputed if key.endswith("_noi")), None)
    if prefix is None:
        diffs.append("coverage: no recomputed ids for a loan prefix")
    else:
        for pinned in sorted(_pinned_ids(prefix)):
            if pinned not in recomputed or pinned not in calcs:
                diffs.append(
                    pinned + ": not compared (missing from recompute or calcs)"
                )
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
    parser.add_argument("input", help="JSON spec: asset/xml_paths|run_dir/quotes/calcs_rows")
    args = parser.parse_args(argv)
    spec = json.loads(Path(args.input).read_text(encoding="utf-8"))
    paths = spec.get("xml_paths")
    if not paths and spec.get("run_dir"):
        paths = sorted(
            str(path)
            for path in (Path(spec["run_dir"]) / "sources" / "abs").glob("*.xml")
        )
    recomputed = recompute(paths, spec.get("quotes", {}), spec.get("asset", ""))
    calcs = spec.get("calcs_rows", [])
    diffs = compare(recomputed, calcs)
    required = _pinned_ids(_prefix(spec.get("asset", "")))
    checked = len(set(recomputed) & set(_values_of(calcs)) & required)
    payload = {
        "case": "num01",
        "checked": checked,
        "required": len(required),
        "diff_count": len(diffs),
        "fields": [item.split(":", 1)[0] for item in diffs],
        "pass": not diffs and checked == len(required),
    }
    write_evidence("num01_independent_recompute", payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
