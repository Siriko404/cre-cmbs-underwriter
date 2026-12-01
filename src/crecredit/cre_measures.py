"""s.5.2 core measures (balance, LTV, debt yield, cap rate, breakeven, UW)."""

from __future__ import annotations

import re
from decimal import Decimal, DecimalException

from . import rows
from .cre_sensitivity import as_decimal, index_rows, row_number

_OPEX = "operatingExpensesAmount"
_REVENUE = "mostRecentRevenueAmount"
_OCCUPANCY = "mostRecentPhysicalOccupancyPercentage"
_DSCR_UW = "debtServiceCoverageNetOperatingIncomeSecuritizationPercentage"
_OCCUPANCY_UW = "physicalOccupancySecuritizationPercentage"
_PERIOD_PAYMENT = "periodicPrincipalAndInterestPaymentSecuritizationAmount"
_VALUATION_DATE = "mostRecentValuationDate"
_SECURITIZATION_DATE = "valuationSecuritizationDate"
_BALANCE = "reportPeriodEndScheduledLoanBalanceAmount"
_WHOLE_CUTOFF = "whole_cutoff_balance"


def _property_indices(index, prefix):
    noi_row = index.get(prefix + "_noi")
    found = []
    if isinstance(noi_row, dict):
        pattern = re.compile(r"^" + re.escape(prefix) + r"_P(\d+)_")
        for dep in (noi_row.get("inputs") or []):
            match = pattern.match(str(dep))
            if match is None:
                continue
            idx = int(match.group(1))
            if idx not in found:
                found.append(idx)
    if found:
        return found
    pattern = re.compile(r"^" + re.escape(prefix) + r"_P(\d+)_" +
                         re.escape(_VALUATION_DATE) + r"$")
    scanned = []
    for key in index:
        match = pattern.match(str(key))
        if match is not None:
            idx = int(match.group(1))
            if idx not in scanned:
                scanned.append(idx)
    if scanned:
        return sorted(scanned)
    pattern = re.compile(r"^" + re.escape(prefix) + r"_P(\d+)_mostRecentValuationAmount$")
    scanned = []
    for key in index:
        match = pattern.match(str(key))
        if match is not None:
            idx = int(match.group(1))
            if idx not in scanned:
                scanned.append(idx)
    if scanned:
        return sorted(scanned)
    any_prop = re.compile(r"^" + re.escape(prefix) + r"_P(\d+)_(?!.*_M\d{6}$)")
    for key in index:
        match = any_prop.match(str(key))
        if match is not None:
            idx = int(match.group(1))
            if idx not in scanned:
                scanned.append(idx)
    return sorted(scanned)


def _date_key(raw):
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    parts = text.split("-")
    if len(parts) != 3:
        return None
    try:
        if len(parts[0]) == 4:
            year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
        else:
            month, day, year = int(parts[0]), int(parts[1]), int(parts[2])
    except (TypeError, ValueError):
        return None
    return (year, month, day)


def _to_iso(raw):
    key = _date_key(raw)
    if key is None:
        return str(raw).strip() if raw is not None else ""
    return "{0:04d}-{1:02d}-{2:02d}".format(*key)


def _extract_raw(row):
    if not isinstance(row, dict):
        return None
    for key in ("quote", "raw_text", "value"):
        val = row.get(key)
        if isinstance(val, str) and val.strip():
            if _date_key(val) is not None:
                return val.strip()
    for key in ("quote", "raw_text", "value"):
        val = row.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return None


def _dated_property_rows(index, prefix, element):
    pattern = re.compile(
        r"^" + re.escape(prefix) + r"_P(\d+)_" + re.escape(element) + r"$"
    )
    found = []
    for row_id in index:
        match = pattern.match(str(row_id))
        if match is not None:
            found.append((int(match.group(1)), str(row_id)))
    dated = []
    candidates = []
    for _, row_id in sorted(found):
        row = index.get(row_id)
        if not isinstance(row, dict):
            continue
        candidates.append(row)
        raw = _extract_raw(row)
        key = _date_key(raw)
        if key is not None:
            dated.append((key, row, raw))
    if dated:
        return dated, candidates
    # B-BAR C5 addition / V3-2: fall back to child P-k valuation dates
    child_pattern = re.compile(
        r"^" + re.escape(prefix) + r"_child_[^_]+_P(\d+)_" + re.escape(element) + r"$"
    )
    child_found = sorted(
        str(row_id) for row_id in index if child_pattern.match(str(row_id))
    )
    for row_id in child_found:
        row = index.get(row_id)
        if not isinstance(row, dict):
            continue
        candidates.append(row)
        raw = _extract_raw(row)
        key = _date_key(raw)
        if key is not None:
            dated.append((key, row, raw))
    return dated, candidates


def _annualization_state(index, prefix):
    row = index.get(prefix + "_annualization")
    text = None
    if isinstance(row, dict):
        text = row.get("text")
        if not isinstance(text, str):
            text = row.get("value")
            if not isinstance(text, str):
                text = None
    if isinstance(text, str):
        if text.startswith("annual"):
            return "annual", None
        if text.startswith("period"):
            return "period", "not computed (statement period under 6 months)"
        if text.startswith("unclear"):
            return "unclear", "not computed (annualization unclear)"
        if text.startswith("not computed"):
            return "unclear", text
    return "unclear", "not computed (annualization unclear)"


def _whole_share(index, prefix):
    split = index.get(prefix + "_split")
    split_unknown = isinstance(split, dict) and split.get("split") is None
    is_split = (bool(split.get("split")) if isinstance(split, dict) else False)
    if not is_split and not split_unknown:
        return Decimal(1), [], False
    whole_row = None
    whole = None
    used_original = False
    for suffix in (_WHOLE_CUTOFF, "whole_original_balance"):
        candidate = index.get(prefix + "_" + suffix)
        value = as_decimal(candidate.get("value") if isinstance(candidate, dict) else None)
        if isinstance(candidate, dict) and value is not None:
            whole_row = candidate
            whole = value
            used_original = suffix == "whole_original_balance"
            break
    trust_row = index.get(prefix + "_" + _BALANCE)
    trust = as_decimal(trust_row.get("value") if isinstance(trust_row, dict) else None)
    if whole is None or trust is None or trust == 0:
        return None, [], False
    return whole / trust, [whole_row["id"], trust_row["id"]], used_original


def _create_balance(index, prefix, mode):
    row_id = prefix + "_balance"
    if mode == "property":
        src_id = prefix + "_loan_amount"
        value = row_number(index, src_id)
        if value is None:
            return rows.note(row_id, "not computed (loan amount missing)", [])
        return rows.derived(row_id, value, [src_id], src_id)
    trust_bal_id = prefix + "_" + _BALANCE
    if row_number(index, trust_bal_id) is None:
        return rows.note(
            row_id,
            "not computed (reportPeriodEndScheduledLoanBalanceAmount not filed)",
            [],
        )
    split = index.get(prefix + "_split")
    if not isinstance(split, dict):
        src_id = prefix + "_" + _BALANCE
        value = row_number(index, src_id)
        if value is None:
            return rows.note(row_id, "not computed (balance missing)", [])
        return rows.derived(row_id, value, [src_id], src_id)
    if split.get("split") is None:
        for suffix in (_WHOLE_CUTOFF, "whole_original_balance"):
            src_id = prefix + "_" + suffix
            source = index.get(src_id)
            value = as_decimal(source.get("value") if isinstance(source, dict) else None)
            if isinstance(source, dict) and value is not None:
                return rows.derived(row_id, value, [src_id], src_id)
        return rows.note(row_id, "not computed (loan structure code not filed)", [split["id"]])
    is_split = bool(split.get("split"))
    if not is_split:
        src_id = prefix + "_" + _BALANCE
        value = row_number(index, src_id)
        if value is None:
            return rows.note(row_id, "not computed (balance missing)", [split["id"]])
        return rows.derived(row_id, value, [src_id], src_id)
    usable_row = index.get(prefix + "_whole_balance_usable")
    refs = [r["id"] for r in (split, usable_row) if isinstance(r, dict)]
    for suffix in (_WHOLE_CUTOFF, "whole_original_balance"):
        src_id = prefix + "_" + suffix
        source = index.get(src_id)
        value = as_decimal(source.get("value") if isinstance(source, dict) else None)
        if isinstance(source, dict) and value is not None:
            return rows.derived(row_id, value, [src_id], src_id)
    usable = (bool(usable_row.get("usable"))
              if isinstance(usable_row, dict) else False)
    if not usable:
        return rows.note(row_id, "not computed (split, amortizing or modified)", refs)
    return rows.note(row_id, "not computed (split loan: whole balance from prospectus missing)", refs)


def _ltv(index, prefix):
    row_id = prefix + "_ltv"
    balance_id = prefix + "_balance"
    valuation_id = prefix + "_valuation"
    balance = row_number(index, balance_id)
    valuation = row_number(index, valuation_id)
    refs = [rid for rid in (balance_id, valuation_id) if rid in index]
    if balance is None:
        src = index.get(balance_id)
        text = None
        if isinstance(src, dict) and isinstance(src.get("text"), str) and src["text"].startswith("not computed"):
            text = src["text"]
        return rows.note(row_id, text or "not computed (balance missing)", refs)
    if valuation is None:
        src = index.get(valuation_id)
        text = None
        if isinstance(src, dict) and isinstance(src.get("text"), str) and src["text"].startswith("not computed"):
            text = src["text"]
        return rows.note(row_id, text or "not computed (valuation missing)", refs)
    if valuation == 0:
        return rows.note(row_id, "not computed (valuation is zero)", refs)
    return rows.derived(row_id, balance / valuation, [balance_id, valuation_id],
                        "{0} / {1}".format(balance_id, valuation_id))


def _ltv_date(index, prefix, mode):
    row_id = prefix + "_ltv_date"
    if mode == "property":
        src = index.get(prefix + "_value_date")
        raw = _extract_raw(src)
        refs = [src["id"]] if isinstance(src, dict) and src.get("id") else []
        if raw is None:
            return [rows.note(row_id, "not computed (valuation date missing)", refs)]
        return [rows.note(row_id, _to_iso(raw), refs)]
    dated, candidates = _dated_property_rows(index, prefix, _VALUATION_DATE)
    used_fallback = False
    if not dated:
        dated2, candidates2 = _dated_property_rows(index, prefix, _SECURITIZATION_DATE)
        if dated2:
            dated = dated2
            candidates = candidates + candidates2
            used_fallback = True
    if not dated:
        refs = [r["id"] for r in candidates if isinstance(r, dict) and r.get("id")]
        return [rows.note(row_id, "not computed (valuation date missing)", refs)]
    dates = {entry[0] for entry in dated}
    refs = [entry[1]["id"] for entry in dated if isinstance(entry[1], dict) and entry[1].get("id")]
    if len(dates) > 1:
        unique_sorted = sorted({_to_iso(entry[2]) for entry in dated})
        text = "mixed valuation dates: " + ", ".join(unique_sorted)
        out = [rows.note(row_id, text, refs)]
        if used_fallback:
            out.append(rows.note(prefix + "_fallback_ltv_date",
                                "fallback: ltv_date uses valuationSecuritizationDate",
                                refs, policy_line="fallback"))
        return out
    text = _to_iso(dated[0][2])
    out = [rows.note(row_id, text, refs)]
    if used_fallback:
        out.append(rows.note(prefix + "_fallback_ltv_date",
                            "fallback: ltv_date uses valuationSecuritizationDate",
                            refs, policy_line="fallback"))
    return out


def _debt_yield(index, prefix):
    row_id = prefix + "_debt_yield"
    annual, reason = _annualization_state(index, prefix)
    ann_id = prefix + "_annualization"
    if annual != "annual":
        refs = [ann_id] if ann_id in index else []
        return rows.note(row_id, reason, refs)
    noi_id = prefix + "_noi"
    balance_id = prefix + "_balance"
    noi = row_number(index, noi_id)
    balance = row_number(index, balance_id)
    refs = [rid for rid in (noi_id, balance_id) if rid in index]
    if noi is None:
        src = index.get(noi_id)
        text = None
        if isinstance(src, dict) and isinstance(src.get("text"), str) and src["text"].startswith("not computed"):
            text = src["text"]
        return rows.note(row_id, text or "not computed (NOI missing)", refs)
    if balance is None:
        src = index.get(balance_id)
        text = None
        if isinstance(src, dict) and isinstance(src.get("text"), str) and src["text"].startswith("not computed"):
            text = src["text"]
        return rows.note(row_id, text or "not computed (balance missing)", refs)
    if balance == 0:
        return rows.note(row_id, "not computed (balance is zero)", refs)
    return rows.derived(row_id, noi / balance, [noi_id, balance_id],
                        "{0} / {1}".format(noi_id, balance_id))


def _breakeven_value(row_id, opex_id, ds_id, revenue_id, occupancy_id, refs,
                      opex, revenue, occupancy, ds):
    if opex is None or revenue is None or occupancy is None or ds is None:
        return rows.note(row_id, "not computed (break-even inputs missing)", refs)
    if occupancy == 0:
        return rows.note(row_id, "not computed (occupancy is zero)", refs)
    grossed = revenue / occupancy
    if grossed == 0:
        return rows.note(row_id, "not computed (revenue is zero)", refs)
    value = (opex + ds) / grossed
    formula = "({0} + {1}) / ({2} / {3})".format(
        opex_id, ds_id, revenue_id, occupancy_id)
    inputs = [opex_id, ds_id, revenue_id, occupancy_id]
    return rows.derived(row_id, value, inputs, formula)


def _breakeven_loan(index, prefix):
    row_id = prefix + "_breakeven_occupancy"
    annual, reason = _annualization_state(index, prefix)
    ann_id = prefix + "_annualization"
    if annual != "annual":
        refs = [ann_id] if ann_id in index else []
        return rows.note(row_id, reason, refs)
    indices = _property_indices(index, prefix)
    if len(indices) != 1:
        noi_id = prefix + "_noi"
        refs = [noi_id] if noi_id in index else []
        return rows.note(row_id, "not computed (multi-property breakeven)", refs)
    prop_index = indices[0]
    opex_id = "{0}_P{1}_{2}".format(prefix, prop_index, _OPEX)
    revenue_id = "{0}_P{1}_{2}".format(prefix, prop_index, _REVENUE)
    occupancy_id = prefix + "_occupancy"
    occupancy_row = index.get(occupancy_id)
    if not (isinstance(occupancy_row, dict) and occupancy_row.get("kind") != "note"):
        prop_occ_id = "{0}_P{1}_{2}".format(prefix, prop_index, _OCCUPANCY)
        if prop_occ_id in index:
            occupancy_row = index.get(prop_occ_id)
            occupancy_id = prop_occ_id
    opex = row_number(index, opex_id)
    revenue = row_number(index, revenue_id)
    occupancy = as_decimal(occupancy_row.get("value") if isinstance(occupancy_row, dict) else None)
    if occupancy is not None and occupancy > Decimal(1):
        occupancy = occupancy / Decimal(100)
    ds_id = prefix + "_ds"
    ds = row_number(index, ds_id)
    refs = []
    for rid in (opex_id, ds_id, revenue_id, occupancy_id):
        if rid in index:
            refs.append(rid)
    return _breakeven_value(row_id, opex_id, ds_id, revenue_id, occupancy_id,
                            refs, opex, revenue, occupancy, ds)


def _breakeven_property(index, prefix):
    row_id = prefix + "_breakeven_occupancy"
    annual, reason = _annualization_state(index, prefix)
    ann_id = prefix + "_annualization"
    if annual != "annual":
        refs = [ann_id] if ann_id in index else []
        return rows.note(row_id, reason, refs)
    opex_id = prefix + "_annual_operating_expenses"
    revenue_id = prefix + "_annual_revenue"
    ds_id = prefix + "_ds"
    occupancy_id = prefix + "_occupancy"
    opex = row_number(index, opex_id)
    revenue = row_number(index, revenue_id)
    ds = row_number(index, ds_id)
    occ_row = index.get(occupancy_id)
    occupancy = as_decimal(occ_row.get("value") if isinstance(occ_row, dict) else None)
    refs = [rid for rid in (opex_id, ds_id, revenue_id, occupancy_id) if rid in index]
    return _breakeven_value(row_id, opex_id, ds_id, revenue_id, occupancy_id,
                            refs, opex, revenue, occupancy, ds)


def _cap_rate(index, prefix):
    row_id = prefix + "_cap_rate"
    annual, reason = _annualization_state(index, prefix)
    ann_id = prefix + "_annualization"
    if annual != "annual":
        refs = [ann_id] if ann_id in index else []
        return rows.note(row_id, reason, refs)
    noi_id = prefix + "_noi"
    valuation_id = prefix + "_valuation"
    noi = row_number(index, noi_id)
    valuation = row_number(index, valuation_id)
    refs = [rid for rid in (noi_id, valuation_id) if rid in index]
    if noi is None:
        src = index.get(noi_id)
        text = None
        if isinstance(src, dict) and isinstance(src.get("text"), str) and src["text"].startswith("not computed"):
            text = src["text"]
        return rows.note(row_id, text or "not computed (NOI missing)", refs)
    if valuation is None:
        src = index.get(valuation_id)
        text = None
        if isinstance(src, dict) and isinstance(src.get("text"), str) and src["text"].startswith("not computed"):
            text = src["text"]
        return rows.note(row_id, text or "not computed (valuation missing)", refs)
    if valuation == 0:
        return rows.note(row_id, "not computed (valuation is zero)", refs)
    return rows.derived(row_id, noi / valuation, [noi_id, valuation_id],
                        "{0} / {1}".format(noi_id, valuation_id))


def _noi_vs_uw(index, prefix):
    row_id = prefix + "_noi_vs_uw"
    annual, reason = _annualization_state(index, prefix)
    ann_id = prefix + "_annualization"
    if annual != "annual":
        refs = [ann_id] if ann_id in index else []
        return rows.note(row_id, reason, refs)
    noi_id = prefix + "_noi"
    uw_id = prefix + "_noi_uw"
    noi = row_number(index, noi_id)
    uw = row_number(index, uw_id)
    refs = [rid for rid in (noi_id, uw_id) if rid in index]
    if noi is None:
        src = index.get(noi_id)
        text = None
        if isinstance(src, dict) and isinstance(src.get("text"), str) and src["text"].startswith("not computed"):
            text = src["text"]
        return rows.note(row_id, text or "not computed (NOI missing)", refs)
    if uw is None:
        src = index.get(uw_id)
        text = None
        if isinstance(src, dict) and isinstance(src.get("text"), str) and src["text"].startswith("not computed"):
            text = src["text"]
        return rows.note(row_id, text or "not computed (underwritten NOI missing)", refs)
    if uw == 0:
        return rows.note(row_id, "not computed (underwritten NOI is zero)", refs)
    return rows.derived(row_id, noi / uw - 1, [noi_id, uw_id],
                        "{0} / {1} - 1".format(noi_id, uw_id))


def _dscr_uw(index, prefix):
    row_id = prefix + "_dscr_uw"
    indices = _property_indices(index, prefix)
    if len(indices) == 1:
        prop_id = "{0}_P{1}_{2}".format(prefix, indices[0], _DSCR_UW)
        src = index.get(prop_id)
        value = as_decimal(src.get("value") if isinstance(src, dict) else None)
        if isinstance(src, dict) and value is not None:
            return [rows.derived(row_id, value, [prop_id], prop_id)]
    noi_uw_id = prefix + "_noi_uw"
    payment_id = prefix + "_" + _PERIOD_PAYMENT
    noi_uw = row_number(index, noi_uw_id)
    payment = row_number(index, payment_id)
    share, share_ids, used_original = _whole_share(index, prefix)
    refs = [rid for rid in (noi_uw_id, payment_id) if rid in index] + share_ids
    if noi_uw is not None and payment is not None and payment != 0 and share is not None and share != 0:
        value = noi_uw / (Decimal(12) * payment * share)
        if share_ids:
            formula = "{0} / (12 * {1} * ({2} / {3}))".format(
                noi_uw_id, payment_id, share_ids[0], share_ids[1])
        else:
            formula = "{0} / (12 * {1})".format(noi_uw_id, payment_id)
        inputs = [noi_uw_id, payment_id] + share_ids
        out = [rows.derived(row_id, value, inputs, formula)]
        if used_original:
            out.append(rows.note(prefix + "_fallback_whole_share",
                                "fallback: whole_share uses whole_original_balance",
                                share_ids, policy_line="fallback"))
        return out
    ps_id = prefix + "_dscr_uw_ps"
    src = index.get(ps_id)
    value = as_decimal(src.get("value") if isinstance(src, dict) else None)
    if isinstance(src, dict) and value is not None:
        return [rows.derived(row_id, value, [ps_id], ps_id),
               rows.note(prefix + "_fallback_dscr_uw",
                         "fallback: dscr_uw uses prospectus dscr_uw_ps",
                         [ps_id], policy_line="fallback")]
    if noi_uw is None:
        src = index.get(noi_uw_id)
        text = None
        if isinstance(src, dict) and isinstance(src.get("text"), str) and src["text"].startswith("not computed"):
            text = src["text"]
        return [rows.note(row_id, text or "not computed (underwritten NOI missing)", refs)]
    if payment is None:
        return [rows.note(row_id, "not computed (underwritten DSCR missing)", refs)]
    if payment == 0:
        return [rows.note(row_id, "not computed (periodic P&I is zero)", refs)]
    if share is None:
        split = index.get(prefix + "_split")
        if isinstance(split, dict) and split.get("split") is None:
            return [rows.note(row_id, "not computed (split status unknown)", refs)]
        return [rows.note(row_id, "not computed (whole share missing)", refs)]
    if share == 0:
        return [rows.note(row_id, "not computed (whole share is zero)", refs)]
    return [rows.note(row_id, "not computed (underwritten DSCR missing)", refs)]


def _occupancy_uw(index, prefix):
    row_id = prefix + "_occupancy_uw"
    indices = _property_indices(index, prefix)
    if len(indices) == 1:
        prop_id = "{0}_P{1}_{2}".format(prefix, indices[0], _OCCUPANCY_UW)
        src = index.get(prop_id)
        value = as_decimal(src.get("value") if isinstance(src, dict) else None)
        if isinstance(src, dict) and value is not None:
            if value > Decimal(1):
                scaled = value / Decimal(100)
                label = "filed in percent ({0}), read as {1}".format(
                    rows.fmt_decimal(value), rows.fmt_decimal(scaled),
                )
                derived_row = rows.derived(row_id, scaled, [prop_id], "{0} / 100".format(prop_id))
                derived_row["note"] = label
                fb = rows.note(
                    prefix + "_fallback_occupancy_uw_pct_scale",
                    "fallback: underwritten occupancy {0}".format(label),
                    [prop_id],
                    policy_line="fallback",
                )
                return [derived_row, fb]
            return [rows.derived(row_id, value, [prop_id], prop_id)]
    if len(indices) != 1:
        noi_id = prefix + "_noi"
        refs = [noi_id] if noi_id in index else []
        return [rows.note(row_id, "not computed (multi-property underwritten occupancy)", refs)]
    prop_id = "{0}_P{1}_{2}".format(prefix, indices[0], _OCCUPANCY_UW)
    src = index.get(prop_id)
    refs = [src["id"]] if isinstance(src, dict) and src.get("id") else []
    return [rows.note(row_id, "not computed (underwritten occupancy missing)", refs)]


def measures(prefix, rows_input, policy, mode="loan"):
    index = index_rows(rows_input)
    index = dict(index)
    result = []

    balance_id = prefix + "_balance"
    if balance_id not in index:
        bal_row = _create_balance(index, prefix, mode)
        result.append(bal_row)
        index[bal_row["id"]] = bal_row

    result.append(_ltv(index, prefix))
    result.extend(_ltv_date(index, prefix, mode))
    result.append(_debt_yield(index, prefix))

    if mode == "property":
        result.append(_breakeven_property(index, prefix))
    else:
        result.append(_breakeven_loan(index, prefix))

    if mode != "property":
        result.extend(_dscr_uw(index, prefix))
        result.extend(_occupancy_uw(index, prefix))
        result.append(_noi_vs_uw(index, prefix))

    result.append(_cap_rate(index, prefix))

    return result
