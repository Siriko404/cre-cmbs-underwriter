"""ABS-EE loan-file rows, property aggregation, annualization, split and status.

Standard library only.  Money and ratios are computed with Decimal.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from calendar import monthrange
from datetime import date
from decimal import Decimal, DecimalException
from pathlib import Path

from . import errors, paths, rows

_FIELDS = None
_CURTAILMENT_CODES = frozenset({"1", "10", "11"})


def _fields_path():
    return paths.data_dir() / "loan_fields.json"


def _load_fields():
    payload = json.loads(_fields_path().read_text(encoding="utf-8"))
    return _field_lists(payload)


def _field_lists(payload):
    if isinstance(payload, list):
        return payload, payload
    if isinstance(payload, dict):
        if "loan" not in payload:
            raise KeyError("loan")
        if "property" not in payload:
            raise KeyError("property")
        return payload["loan"], payload["property"]
    raise TypeError("loan_fields.json must hold a list or an object")


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def parse_root(root):
    """Return asset number -> {loan, properties} from a parsed XML root."""
    blocks = [element for element in root.iter() if _local(element.tag) == "assets"]
    if not blocks and _local(root.tag) == "assets":
        blocks = [root]
    result = {}
    for block in blocks:
        asset_number = None
        loan = {}
        properties = []
        for child in list(block):
            name = _local(child.tag)
            if name == "property":
                prop = {}
                for part in list(child):
                    raw = (part.text or "").strip()
                    if raw:
                        prop[_local(part.tag)] = raw
                properties.append(prop)
                continue
            if name == "assetNumber":
                asset_number = (child.text or "").strip()
                continue
            raw = (child.text or "").strip()
            if raw:
                loan[name] = raw
        if asset_number is None:
            raise KeyError("assetNumber missing from an asset block")
        result[asset_number] = {"loan": loan, "properties": properties}
    return result


def parse(path):
    """Return asset number -> {loan, properties}."""
    root = ET.parse(str(path)).getroot()
    return parse_root(root)


def resolve_parent_asset(parsed, asset_str):
    """Resolve a portfolio child asset 'P-k' to its parent 'P' when 'P' is in
    the same filing and holds the loan-level balance (B-BAR C5).
    Returns (effective_asset, drawn_property_name).
    """
    key = str(asset_str)
    if key not in parsed or "-" not in key:
        return key, None
    parent = key.rsplit("-", 1)[0]
    if not parent or parent == key or parent not in parsed:
        return key, None
    child_block = parsed[key]
    parent_block = parsed[parent]
    child_has_bal = "reportPeriodEndScheduledLoanBalanceAmount" in child_block.get("loan", {})
    parent_has_bal = "reportPeriodEndScheduledLoanBalanceAmount" in parent_block.get("loan", {})
    if not child_has_bal and parent_has_bal:
        props = child_block.get("properties") or []
        prop_name = (
            props[0].get("propertyName")
            if props and isinstance(props[0], dict)
            else None
        )
        return parent, prop_name
    return key, None


def parse_date(raw):
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass
    parts = text.split("-")
    if len(parts) == 3:
        try:
            return date(int(parts[2]), int(parts[0]), int(parts[1]))
        except (TypeError, ValueError):
            return None
    return None


def parse_bool(raw):
    if not isinstance(raw, str):
        return None
    text = raw.strip().lower()
    if text in ("true", "1", "y"):
        return True
    if text in ("false", "0", "n"):
        return False
    return None


def _decimal(value):
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return Decimal(int(value))
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    if isinstance(value, str):
        try:
            return Decimal(value.strip())
        except (DecimalException, ValueError):
            return None
    return None


def _as_date(value):
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return parse_date(value)
    return None


def _month_suffix(month):
    digits = "".join(ch for ch in str(month) if ch.isdigit())
    if len(digits) >= 6:
        return digits[-6:]
    return str(month).strip()


def rows_for(run_dir, file, asset_number, asset, month=None):
    loan_fields, property_fields = _load_fields()
    suffix = ""
    if month is not None:
        suffix = "_M" + _month_suffix(month)
    asset_number = str(asset_number)
    rows_out = []
    for element in loan_fields:
        raw = asset["loan"].get(element)
        if raw is None:
            continue
        raw_text = str(raw).strip()
        if raw_text == "":
            continue
        rows_out.append({
            "id": "L{0}_{1}{2}".format(asset_number, element, suffix),
            "kind": "xml", "file": file, "asset_number": asset_number,
            "level": "loan", "element": element, "raw_text": raw_text,
            "value": _decimal(raw_text), "scale": 1,
        })
    for index, prop in enumerate(asset["properties"]):
        for element in property_fields:
            raw = prop.get(element)
            if raw is None:
                continue
            raw_text = str(raw).strip()
            if raw_text == "":
                continue
            rows_out.append({
                "id": "L{0}_P{1}_{2}{3}".format(asset_number, index, element, suffix),
                "kind": "xml", "file": file, "asset_number": asset_number,
                "level": "property", "property_index": index,
                "element": element, "raw_text": raw_text,
                "value": _decimal(raw_text), "scale": 1,
            })
    return rows_out


_NOI = "mostRecentNetOperatingIncomeAmount"
_DS = "mostRecentDebtServiceAmount"
_VALUATION = "mostRecentValuationAmount"
_VALUATION_DATE = "mostRecentValuationDate"
_VALUATION_UW = "valuationSecuritizationAmount"
_VALUATION_UW_DATE = "valuationSecuritizationDate"
_NOI_UW = "netOperatingIncomeSecuritizationAmount"
_OCCUPANCY = "mostRecentPhysicalOccupancyPercentage"
_DSCR_CODE = "mostRecentDebtServiceCoverageCode"
_START = "mostRecentFinancialsStartDate"
_END = "mostRecentFinancialsEndDate"
_PAY_FREQ = "paymentFrequencyCode"
_TOTAL_PI = "totalScheduledPrincipalInterestDueAmount"
_PERIODIC_PI = "periodicPrincipalAndInterestPaymentSecuritizationAmount"


def _index(rows_input):
    loan = {}
    properties = {}
    for row in rows_input:
        if row.get("kind") != "xml":
            continue
        if "_child_" in str(row.get("id") or ""):
            continue
        level = row.get("level")
        if level == "loan":
            loan[row.get("element")] = row
        elif level == "property":
            index = row.get("property_index")
            properties.setdefault(index, {})[row.get("element")] = row
    return loan, properties


def _row_decimal(row):
    if row is None:
        return None
    return _decimal(row.get("value"))


def _derived(row_id, value, inputs, formula):
    return rows.derived(row_id, value, list(inputs), formula)


def _note(row_id, text, refs, **fields):
    r = rows.note(row_id, text, [ref for ref in refs if ref])
    r.update(fields)
    return r


def _decode(element, code, codes):
    if codes is not None:
        try:
            code_type = codes["fields"][element]
        except (KeyError, TypeError):
            raise errors.UnknownCode(element, str(code))
        try:
            table = codes["codes"][code_type]
        except (KeyError, TypeError):
            raise errors.UnknownCode(element, str(code))
        value = str(code)
        if value not in table:
            raise errors.UnknownCode(element, value)
        return table[value]
    try:
        from . import abs as _abs

        return _abs.decode(element, code)
    except Exception as exc:
        if isinstance(exc, errors.UnknownCode):
            raise
        raise errors.UnknownCode(element, str(code))


def _sum_formula(inputs):
    return " + ".join(inputs)


def _property_indices(properties):
    if properties:
        return sorted(properties.keys())
    return []


def _months_between(first, last):
    if first is None or last is None or last < first:
        return None
    m = (last.year * 12 + last.month) - (first.year * 12 + first.month) + 1
    return m if m >= 1 else None


def is_end_state(asset, codes=None):
    """Return True if parsed asset dict is liquidated (excluding curtailments)
    or fully defeased.
    """
    loan = asset.get("loan", {}) if isinstance(asset, dict) else {}
    bal = _decimal(loan.get("reportPeriodEndScheduledLoanBalanceAmount"))
    if bal is not None and bal == 0:
        return True
    liq_code = str(loan.get("liquidationPrepaymentCode") or "").strip()
    if liq_code and liq_code not in _CURTAILMENT_CODES:
        return True
    for prop in asset.get("properties", []) or []:
        raw = str(prop.get("DefeasedStatusCode") or "").strip()
        if not raw:
            continue
        try:
            desc = _decode("DefeasedStatusCode", raw, codes).strip().lower()
        except Exception:
            continue
        if "full" in desc and "defeasance" in desc:
            return True
    return False


def _prop_raw(prop_map, element):
    val = prop_map.get(element)
    if isinstance(val, dict):
        return val.get("raw_text")
    return val


def _prop_decimal(prop_map, element):
    val = prop_map.get(element)
    if isinstance(val, dict):
        return _row_decimal(val)
    return _decimal(val)


def _resolve_statement(props_by_idx, indices, codes=None):
    """Unified statement-validity resolver shared by fetch (C12) and finish
    (B-BAR C4/C12/C13, JUDGE-RULES V3-4).

    Returns (start_date, end_date, months, used_indices, staggered).
    """
    if not indices:
        return None, None, None, [], False

    filled_dated = []
    coded = []
    periods_all = []
    for idx in indices:
        prop = props_by_idx.get(idx, {})
        noi = _prop_decimal(prop, _NOI)
        first = parse_date(_prop_raw(prop, _START))
        last = parse_date(_prop_raw(prop, _END))
        if first is not None and last is not None:
            periods_all.append((first, last))
        if noi is not None and _months_between(first, last) is not None:
            filled_dated.append((idx, first, last))
        raw_code = str(_prop_raw(prop, _DSCR_CODE) or "").strip()
        if raw_code:
            try:
                desc = _decode(_DSCR_CODE, raw_code, codes).lower()
            except Exception:
                desc = ""
            coded.append((idx, raw_code, desc))

    if len(indices) == 1:
        if filled_dated:
            idx, first, last = filled_dated[0]
            return first, last, _months_between(first, last), [idx], False
        return None, None, None, [], False

    # Multi-property consolidated (B-BAR C13 / V3-4): all coded properties have
    # code C and exactly one property files NOI + both dates.
    if coded and all("consolidated" in desc for _, _, desc in coded):
        if len(filled_dated) == 1:
            idx, first, last = filled_dated[0]
            return first, last, _months_between(first, last), [idx], False
        return None, None, None, [], False

    # Any other non-Full code (Average, Partial, Worst Case, None Collected, mixed)
    if coded and not all("full" in desc for _, _, desc in coded):
        return None, None, None, [], False

    if len(filled_dated) == len(indices):
        periods = {(f, l) for _, f, l in filled_dated}
        if len(periods) == 1:
            _, first, last = filled_dated[0]
            return first, last, _months_between(first, last), list(indices), False
        return None, None, None, [], True

    if len(set(periods_all)) > 1:
        return None, None, None, [], True
    return None, None, None, [], False


def has_valid_statement(asset, codes=None):
    """Return True if parsed asset dict holds a usable current operating
    statement (B-BAR C4/C12/C13, JUDGE-RULES).
    """
    props = asset.get("properties") or [] if isinstance(asset, dict) else []
    if not props:
        return False
    props_by_idx = {i: prop for i, prop in enumerate(props)}
    first, last, months, used, _ = _resolve_statement(
        props_by_idx, list(range(len(props))), codes=codes,
    )
    return first is not None and last is not None and months is not None and bool(used)


def _filled_with_dates(properties, indices):
    """Return indices that have numeric NOI and valid start/end dates."""
    out = []
    for index in indices:
        rows_map = properties.get(index, {})
        noi = _row_decimal(rows_map.get(_NOI))
        start_row = rows_map.get(_START)
        end_row = rows_map.get(_END)
        first = parse_date(start_row.get("raw_text")) if start_row else None
        last = parse_date(end_row.get("raw_text")) if end_row else None
        if noi is not None and _months_between(first, last) is not None:
            out.append((index, first, last))
    return out


def _filled(properties, indices):
    filled = []
    for index in indices:
        rows_map = properties.get(index, {})
        if _row_decimal(rows_map.get(_NOI)) is not None and \
                _row_decimal(rows_map.get(_DS)) is not None:
            filled.append(index)
    return filled


def _periods(properties, indices):
    periods = []
    for index in indices:
        rows_map = properties.get(index, {})
        start = rows_map.get(_START)
        end = rows_map.get(_END)
        if start is None or end is None:
            continue
        first = parse_date(start.get("raw_text"))
        last = parse_date(end.get("raw_text"))
        if first is None or last is None:
            continue
        periods.append((first, last))
    return periods


def _occupancy_rows(prefix, occupancy_row, code_row=None, code_desc=None):
    """Build single-property occupancy row(s) with C14 (>1 as /100) and
    V3-3 (0 filed as 0.0%, not blank).
    """
    occupancy = _row_decimal(occupancy_row)
    if occupancy is None:
        refs = [] if occupancy_row is None else [occupancy_row["id"]]
        return [_note(
            "{0}_occupancy".format(prefix),
            "not computed (occupancy missing)", refs,
        )]
    if occupancy > Decimal(1):
        scaled = occupancy / Decimal(100)
        label = "filed in percent ({0}), read as {1}".format(
            rows.fmt_decimal(occupancy), rows.fmt_decimal(scaled),
        )
        occ_row = _derived(
            "{0}_occupancy".format(prefix), scaled,
            [occupancy_row["id"]], "{0} / 100".format(occupancy_row["id"]),
        )
        occ_row["note"] = label
        fb = _note(
            "{0}_fallback_occupancy_pct_scale".format(prefix),
            "fallback: occupancy {0}".format(label),
            [occupancy_row["id"]],
            policy_line="fallback",
        )
        return [occ_row, fb]
    occ_row = _derived(
        "{0}_occupancy".format(prefix), occupancy,
        [occupancy_row["id"]], occupancy_row["id"],
    )
    if occupancy == 0 and code_row is not None:
        raw_code = str(code_row.get("raw_text") or "").strip()
        if raw_code and code_desc:
            occ_row["note"] = "filed as 0; servicer DSCR code: {0} ({1})".format(
                raw_code, code_desc
            )
        elif raw_code:
            occ_row["note"] = "filed as 0; servicer DSCR code: {0}".format(raw_code)
    return [occ_row]


def _missing_financials(prefix, reason, properties=None, indices=None, code_row=None, code_desc=None):
    result = []
    for row_id in ("noi", "ds", "dscr"):
        result.append(_note(
            "{0}_{1}".format(prefix, row_id),
            "not computed ({0})".format(reason), [],
        ))
    if properties is not None and indices is not None and len(indices) == 1:
        occ_row = properties.get(indices[0], {}).get(_OCCUPANCY)
        if _row_decimal(occ_row) is not None:
            result.extend(_occupancy_rows(prefix, occ_row, code_row=code_row, code_desc=code_desc))
        elif reason == "no DSCR indicator code":
            result.append(_note(
                "{0}_occupancy".format(prefix),
                "not computed ({0})".format(reason), [],
            ))
        else:
            result.append(_note(
                "{0}_occupancy".format(prefix),
                "not computed (occupancy missing)", [],
            ))
    elif properties is not None and indices is not None and len(indices) > 1:
        result.append(_note(
            "{0}_occupancy".format(prefix),
            "not computed (per-property occupancy)", [],
        ))
    else:
        result.append(_note(
            "{0}_occupancy".format(prefix),
            "not computed (occupancy missing)", [],
        ))
    return result


def _single(properties, index, prefix, code_row=None, code_desc=None):
    rows_map = properties.get(index, {})
    result = []
    noi_row = rows_map.get(_NOI)
    ds_row = rows_map.get(_DS)
    occupancy_row = rows_map.get(_OCCUPANCY)
    noi = _row_decimal(noi_row)
    ds = _row_decimal(ds_row)
    result.append(_derived(
        "{0}_noi".format(prefix), noi, [noi_row["id"]], noi_row["id"],
    ))
    if ds is None:
        result.append(_note(
            "{0}_ds".format(prefix),
            "not computed (debt service missing)",
            [noi_row["id"]],
        ))
        result.append(_note(
            "{0}_dscr".format(prefix),
            "not computed (debt service is zero or missing)",
            [noi_row["id"]],
        ))
    else:
        result.append(_derived(
            "{0}_ds".format(prefix), ds, [ds_row["id"]], ds_row["id"],
        ))
        if ds == 0:
            result.append(_note(
                "{0}_dscr".format(prefix),
                "not computed (debt service is zero or missing)",
                [noi_row["id"], ds_row["id"]],
            ))
        else:
            result.append(_derived(
                "{0}_dscr".format(prefix), noi / ds,
                [noi_row["id"], ds_row["id"]],
                "{0} / {1}".format(noi_row["id"], ds_row["id"]),
            ))
    result.extend(_occupancy_rows(prefix, occupancy_row, code_row=code_row, code_desc=code_desc))
    return result


def _summed(properties, indices, prefix):
    noi_rows = [properties[index][_NOI] for index in indices]
    noi_ids = [row["id"] for row in noi_rows]
    noi = sum((_row_decimal(row) for row in noi_rows), Decimal(0))
    ds_rows = [properties[index].get(_DS) for index in indices]
    all_ds = all(row is not None and _row_decimal(row) is not None for row in ds_rows)
    result = [
        _derived(
            "{0}_noi".format(prefix), noi, noi_ids, _sum_formula(noi_ids),
        ),
    ]
    if not all_ds:
        ds_refs = [row["id"] for row in ds_rows if row is not None]
        result.append(_note(
            "{0}_ds".format(prefix),
            "not computed (debt service missing)", ds_refs,
        ))
        result.append(_note(
            "{0}_dscr".format(prefix),
            "not computed (debt service is zero or missing)", noi_ids + ds_refs,
        ))
    else:
        ds_ids = [row["id"] for row in ds_rows]
        ds = sum((_row_decimal(row) for row in ds_rows), Decimal(0))
        result.append(_derived(
            "{0}_ds".format(prefix), ds, ds_ids, _sum_formula(ds_ids),
        ))
        if ds == 0:
            result.append(_note(
                "{0}_dscr".format(prefix),
                "not computed (debt service is zero or missing)", noi_ids + ds_ids,
            ))
        else:
            result.append(_derived(
                "{0}_dscr".format(prefix), noi / ds, noi_ids + ds_ids,
                "({0}) / ({1})".format(
                    _sum_formula(noi_ids), _sum_formula(ds_ids)
                ),
            ))
    occupancy_rows = [
        properties[index].get(_OCCUPANCY) for index in indices
    ]
    occupancy_refs = [
        row["id"] for row in occupancy_rows if row is not None
    ]
    result.append(_note(
        "{0}_occupancy".format(prefix),
        "not computed (per-property occupancy)", occupancy_refs,
    ))
    return result


def _sum_property_element(prefix, element, indices, properties, reason):
    ids = []
    total = Decimal(0)
    missing = False
    for index in indices:
        row = properties.get(index, {}).get(element)
        value = _row_decimal(row)
        if row is None or value is None:
            missing = True
            continue
        ids.append(row["id"])
        total += value
    row_id = "{0}_{1}".format(prefix, reason[0])
    if missing or not ids:
        return _note(row_id, "not computed ({0})".format(reason[1]), ids)
    return _derived(row_id, total, ids, _sum_formula(ids))


def _format_valuation_dates(indices, properties, date_element):
    dates = []
    refs = []
    for index in indices:
        row = properties.get(index, {}).get(date_element)
        if row is None:
            continue
        parsed = parse_date(row.get("raw_text"))
        if parsed is None:
            continue
        iso = parsed.isoformat()
        if iso not in dates:
            dates.append(iso)
        refs.append(row["id"])
    if not dates:
        return "date not filed", refs
    if len(dates) == 1:
        return dates[0], refs
    return "mixed dates " + ", ".join(sorted(dates)), refs


def _format_child_valuation_dates(rows_input, date_element):
    """B-BAR C5 addition / V3-2: collect valuation dates from child rows P-k."""
    dates = []
    refs = []
    for row in rows_input:
        if row.get("kind") != "xml":
            continue
        if "_child_" not in str(row.get("id") or ""):
            continue
        if row.get("element") != date_element:
            continue
        parsed = parse_date(row.get("raw_text"))
        if parsed is None:
            continue
        iso = parsed.isoformat()
        if iso not in dates:
            dates.append(iso)
        refs.append(row["id"])
    if not dates:
        return "date not filed", refs
    if len(dates) == 1:
        return dates[0], refs
    return "mixed dates " + ", ".join(sorted(dates)), refs


def aggregate(prefix, rows_input, codes=None):
    loan, properties = _index(rows_input)
    indices = sorted(properties.keys())

    val_mr = _sum_property_element(
        prefix, _VALUATION, indices, properties,
        ("valuation", "property value missing"),
    )
    val_uw = _sum_property_element(
        prefix, _VALUATION_UW, indices, properties,
        ("valuation_uw", "property value missing"),
    )
    noi_uw = _sum_property_element(
        prefix, _NOI_UW, indices, properties,
        ("noi_uw", "property NOI missing"),
    )

    extra_rows = []
    if val_mr.get("kind") == "derived":
        valuation_row = val_mr
        date_text, date_refs = _format_valuation_dates(indices, properties, _VALUATION_DATE)
        if date_text == "date not filed":
            date_text, date_refs = _format_child_valuation_dates(rows_input, _VALUATION_DATE)
        val_basis = _note(
            "{0}_valuation_basis".format(prefix),
            "most recent: {0}".format(date_text),
            list(val_mr.get("inputs") or []) + date_refs,
        )
    elif val_uw.get("kind") == "derived":
        # B-BAR C3: fallback to valuationSecuritizationAmount
        valuation_row = _derived(
            "{0}_valuation".format(prefix),
            val_uw["value"],
            list(val_uw["inputs"]),
            val_uw["formula"],
        )
        date_text, date_refs = _format_valuation_dates(indices, properties, _VALUATION_UW_DATE)
        if date_text == "date not filed":
            date_text, date_refs = _format_child_valuation_dates(rows_input, _VALUATION_UW_DATE)
        val_basis = _note(
            "{0}_valuation_basis".format(prefix),
            "at securitization: {0}".format(date_text),
            list(val_uw.get("inputs") or []) + date_refs,
        )
        extra_rows.append(_note(
            "{0}_fallback_valuation".format(prefix),
            "fallback: valuation uses valuationSecuritizationAmount",
            list(val_uw.get("inputs") or []),
            policy_line="fallback",
        ))
    else:
        valuation_row = val_mr
        val_basis = _note(
            "{0}_valuation_basis".format(prefix),
            "none: no valuation filed",
            list(val_mr.get("refs") or []),
        )

    result = [valuation_row, val_basis, val_uw, noi_uw] + extra_rows

    coded_rows = []
    for index in indices:
        cr = properties.get(index, {}).get(_DSCR_CODE)
        if cr is not None and cr.get("raw_text"):
            coded_rows.append((cr, _decode(_DSCR_CODE, cr.get("raw_text"), codes)))

    code_row = coded_rows[0][0] if coded_rows else None
    description = coded_rows[0][1] if coded_rows else None

    filled_dated = _filled_with_dates(properties, indices)
    if code_row is None:
        if len(indices) == 1 and len(filled_dated) == 1:
            result.extend(_single(properties, filled_dated[0][0], prefix))
            return result
        if len(indices) > 1 and len(filled_dated) == len(indices):
            periods = {(f, l) for _, f, l in filled_dated}
            if len(periods) == 1:
                result.extend(_summed(properties, indices, prefix))
                return result
            result.extend(_missing_financials(
                prefix, "staggered property periods", properties=properties, indices=indices,
            ))
            return result
        result.extend(_missing_financials(
            prefix, "no DSCR indicator code", properties=properties, indices=indices,
        ))
        return result

    all_consolidated = all("consolidated" in d.lower() for _, d in coded_rows)
    all_full = all("full" in d.lower() for _, d in coded_rows)

    # Single-property with NOI + dates (or multi-property C13 consolidated)
    if len(indices) == 1 and len(filled_dated) == 1:
        result.extend(_single(
            properties, filled_dated[0][0], prefix, code_row=code_row, code_desc=description,
        ))
        return result

    if all_consolidated:
        if len(filled_dated) == 1:
            result.extend(_single(
                properties, filled_dated[0][0], prefix, code_row=code_row, code_desc=description,
            ))
            return result
        reason = "property NOI missing" if any(
            _row_decimal(properties.get(i, {}).get(_NOI)) is None for i in indices
        ) else "statement dates missing"
        result.extend(_missing_financials(
            prefix, reason, properties=properties, indices=indices,
            code_row=code_row, code_desc=description,
        ))
        return result

    if all_full:
        if len(filled_dated) != len(indices) or not filled_dated:
            if any(
                _row_decimal(properties.get(i, {}).get(_NOI)) is None for i in indices
            ):
                reason = "property NOI missing"
            else:
                reason = "statement dates missing"
            result.extend(_missing_financials(
                prefix, reason, properties=properties, indices=indices,
                code_row=code_row, code_desc=description,
            ))
            return result
        periods = {(f, l) for _, f, l in filled_dated}
        if len(periods) != 1:
            for row_id in ("noi", "ds", "dscr"):
                result.append(_note(
                    "{0}_{1}".format(prefix, row_id),
                    "not computed (staggered property periods)", [],
                ))
            result.append(_note(
                "{0}_occupancy".format(prefix),
                "not computed (per-property occupancy)" if len(indices) > 1 else "not computed (occupancy missing)",
                [],
            ))
            return result
        result.extend(_summed(properties, indices, prefix))
        return result

    reason = "not computed ({0})".format(description)
    for row_id in ("noi", "ds", "dscr"):
        result.append(_note(
            "{0}_{1}".format(prefix, row_id), reason, [code_row["id"]],
        ))
    if len(indices) == 1 and _row_decimal(properties.get(indices[0], {}).get(_OCCUPANCY)) is not None:
        result.extend(_occupancy_rows(
            prefix, properties[indices[0]][_OCCUPANCY], code_row=code_row, code_desc=description,
        ))
    else:
        result.append(_note(
            "{0}_occupancy".format(prefix), reason, [code_row["id"]],
        ))
    return result


def _statement_period(properties, indices, codes=None):
    """Return (start_date, end_date, months, prop_indices_used, staggered) for
    the current operating statement, or (None, None, None, [], staggered).
    """
    return _resolve_statement(properties, indices, codes=codes)


def _annualization_months(properties, indices):
    seen = []
    for index in indices:
        rows_map = properties.get(index, {})
        start = rows_map.get(_START)
        end = rows_map.get(_END)
        if start is None or end is None:
            continue
        first = parse_date(start.get("raw_text"))
        last = parse_date(end.get("raw_text"))
        if first is None or last is None:
            continue
        seen.append((first, last))
    if not seen:
        return None
    first, last = seen[0]
    return (last.year * 12 + last.month) - (first.year * 12 + first.month) + 1


def _fallback_noi(properties, indices):
    filled = _filled(properties, indices)
    if len(filled) == 1:
        return _row_decimal(properties[filled[0]].get(_NOI))
    total = Decimal(0)
    for index in indices:
        value = _row_decimal(properties.get(index, {}).get(_NOI))
        if value is None:
            return None
        total += value
    if not indices:
        return None
    return total


def _fallback_noi_uw(properties, indices):
    total = Decimal(0)
    for index in indices:
        value = _row_decimal(properties.get(index, {}).get(_NOI_UW))
        if value is None:
            return None
        total += value
    if not indices:
        return None
    return total


def whole_share(prefix, rows_input):
    """Select the prospectus whole balance, falling back to the original only
    when no cut-off balance row exists. Returns ``(value, used_fallback)``.
    """
    by_id = {
        row.get("id"): row for row in rows_input
        if isinstance(row, dict) and row.get("id")
    }
    cutoff = by_id.get("{0}_whole_cutoff_balance".format(prefix))
    if cutoff is not None:
        return _row_decimal(cutoff), False
    original = by_id.get("{0}_whole_original_balance".format(prefix))
    if original is not None:
        return _row_decimal(original), True
    return None, False


def _figure(by_id, row_id, fallback):
    if row_id in by_id:
        val = _row_decimal(by_id[row_id])
        if val is not None:
            return val
    return fallback


def _is_monthly_payment(loan, codes=None):
    """Return True iff paymentFrequencyCode is monthly ('1')."""
    freq_row = loan.get(_PAY_FREQ)
    if freq_row is None:
        return False
    raw = str(freq_row.get("raw_text") or "").strip()
    if raw == "1":
        return True
    if raw:
        try:
            desc = _decode(_PAY_FREQ, raw, codes)
            return desc.strip().lower() == "monthly"
        except Exception:
            return False
    return False


def _c6_annual_ds(prefix, loan, share, share_refs, codes=None):
    """B-BAR C6 debt service fallback (monthly payment frequency only).
    Returns (ds_row, fallback_row_or_None).
    """
    ds_id = "{0}_ds".format(prefix)
    if not _is_monthly_payment(loan, codes):
        refs = [loan[_PAY_FREQ]["id"]] if _PAY_FREQ in loan else []
        return _note(ds_id, "not computed (payment frequency not monthly)", refs), None
    if share is None:
        return _note(ds_id, "not computed (whole share missing)", share_refs), None
    if share <= 0:
        return _note(ds_id, "not computed (whole share is zero)", share_refs), None

    total_row = loan.get(_TOTAL_PI)
    total = _row_decimal(total_row)
    if total is not None and total > 0:
        val = Decimal(12) * total * share
        inputs = [total_row["id"]] + list(share_refs)
        formula = "12 * {0} * {1}".format(total_row["id"], share)
        fb = _note(
            "{0}_fallback_ds".format(prefix),
            "fallback: debt service from scheduled P&I x 12",
            inputs, policy_line="fallback",
        )
        return _derived(ds_id, val, inputs, formula), fb

    periodic_row = loan.get(_PERIODIC_PI)
    periodic = _row_decimal(periodic_row)
    if periodic is not None and periodic > 0:
        val = Decimal(12) * periodic * share
        inputs = [periodic_row["id"]] + list(share_refs)
        formula = "12 * {0} * {1}".format(periodic_row["id"], share)
        fb = _note(
            "{0}_fallback_ds".format(prefix),
            "fallback: debt service from securitization P&I x 12",
            inputs, policy_line="fallback",
        )
        return _derived(ds_id, val, inputs, formula), fb

    sched_int_row = loan.get("scheduledInterestAmount")
    sched_int = _row_decimal(sched_int_row)
    sched_prin_row = loan.get("scheduledPrincipalAmount")
    sched_prin = _row_decimal(sched_prin_row)
    if sched_int is not None:
        pi_sum = sched_int + (sched_prin if sched_prin is not None else Decimal(0))
        if pi_sum > 0:
            val = Decimal(12) * pi_sum * share
            if sched_prin_row is not None and sched_prin is not None:
                inputs = [sched_int_row["id"], sched_prin_row["id"]] + list(share_refs)
                formula = "12 * ({0} + {1}) * {2}".format(
                    sched_int_row["id"], sched_prin_row["id"], share
                )
            else:
                inputs = [sched_int_row["id"]] + list(share_refs)
                formula = "12 * {0} * {1}".format(sched_int_row["id"], share)
            fb = _note(
                "{0}_fallback_ds".format(prefix),
                "fallback: debt service from scheduled interest + principal x 12",
                inputs, policy_line="fallback",
            )
            return _derived(ds_id, val, inputs, formula), fb

    if total is not None and total == 0:
        inputs = [total_row["id"]] + list(share_refs)
        formula = "12 * {0} * {1}".format(total_row["id"], share)
        fb = _note(
            "{0}_fallback_ds".format(prefix),
            "fallback: debt service from scheduled P&I x 12",
            inputs, policy_line="fallback",
        )
        return _derived(ds_id, Decimal(0), inputs, formula), fb

    if periodic is not None and periodic == 0:
        inputs = [periodic_row["id"]] + list(share_refs)
        formula = "12 * {0} * {1}".format(periodic_row["id"], share)
        fb = _note(
            "{0}_fallback_ds".format(prefix),
            "fallback: debt service from securitization P&I x 12",
            inputs, policy_line="fallback",
        )
        return _derived(ds_id, Decimal(0), inputs, formula), fb

    refs = [
        r["id"] for r in (total_row, periodic_row, sched_int_row, sched_prin_row)
        if isinstance(r, dict)
    ]
    return _note(ds_id, "not computed (scheduled P&I missing)", refs), None


def annualization(prefix, rows_input, whole_share_val, codes=None, statement_filing_end_date=None):
    """Rule set C (B-BAR M1-M4, C1, C2, C4, C6, C12; JUDGE-RULES) income basis,
    part-year annualization (6-11m), under-6m period basis, servicer-annualized
    detection, and underwritten NOI fallback.
    """
    loan, properties = _index(rows_input)
    indices = sorted(properties.keys())
    ratio_id = "{0}_annualization_ratio".format(prefix)
    class_id = "{0}_annualization".format(prefix)
    noi_id = "{0}_noi".format(prefix)
    noi_uw_id = "{0}_noi_uw".format(prefix)
    basis_id = "{0}_noi_basis".format(prefix)
    dscr_id = "{0}_dscr".format(prefix)
    ds_id = "{0}_ds".format(prefix)
    by_id = {
        row.get("id"): row for row in rows_input
        if isinstance(row, dict) and row.get("id")
    }

    share = _decimal(whole_share_val)
    split_row = by_id.get("{0}_split".format(prefix))
    share_refs = [split_row["id"]] if isinstance(split_row, dict) and split_row.get("id") else []

    first, last, months, used_indices, staggered = _statement_period(properties, indices, codes)
    older_suffix = (
        "; statement from the filing for period ending {0}".format(statement_filing_end_date)
        if statement_filing_end_date else ""
    )

    # Check if we have a valid current operating statement
    if first is not None and last is not None and months is not None and used_indices:
        start_iso = first.isoformat()
        end_iso = last.isoformat()
        noi_xml_rows = [properties[i][_NOI] for i in used_indices if _NOI in properties[i]]
        noi_ids = [r["id"] for r in noi_xml_rows]
        raw_noi = sum((_row_decimal(r) for r in noi_xml_rows), Decimal(0))

        ds_xml_rows = [properties[i].get(_DS) for i in used_indices]
        has_all_ds = all(r is not None and _row_decimal(r) is not None for r in ds_xml_rows)
        raw_ds = sum((_row_decimal(r) for r in ds_xml_rows), Decimal(0)) if has_all_ds else None
        ds_ids = [r["id"] for r in ds_xml_rows if r is not None]

        # Servicer-annualized ratio check (M4 / JUDGE-RULES)
        total_row = loan.get(_TOTAL_PI)
        total_pi = _row_decimal(total_row)
        ratio = None
        ratio_row = None
        if raw_ds is not None and total_pi is not None and total_pi > 0 and share is not None and share > 0:
            denom = Decimal(12) * total_pi * share
            ratio = raw_ds / denom
            r_inputs = ds_ids + [total_row["id"]]
            ratio_row = _derived(
                ratio_id, ratio, r_inputs,
                "({0}) / (12 * {1} * {2})".format(_sum_formula(ds_ids), total_row["id"], share),
            )
        else:
            r_inputs = list(ds_ids)
            if total_row is not None:
                r_inputs.append(total_row["id"])
            if raw_ds is None:
                r_reason = "debt service missing"
            elif total_pi is None:
                r_reason = "scheduled P&I missing"
            elif total_pi == 0:
                r_reason = "scheduled P&I is zero"
            elif share is None:
                if isinstance(split_row, dict) and split_row.get("split") is None:
                    r_reason = "loan structure code not filed"
                else:
                    r_reason = "whole share missing"
            else:
                r_reason = "whole share is zero"
            ratio_row = _note(ratio_id, "not computed ({0})".format(r_reason), r_inputs)

        # B-BAR M4 (judge v3 rule V3-1): servicer-annualized only when the
        # statement dates span under 12 months.
        servicer_annualized = (
            months < 12
            and ratio is not None
            and Decimal("0.97") <= ratio <= Decimal("1.04")
        )

        out = [ratio_row]
        if months >= 12:
            basis_text = "annual: {0} to {1}{2}".format(start_iso, end_iso, older_suffix)
            out.append(_note(basis_id, basis_text, noi_ids))
            out.append(_note(class_id, "annual ({0})".format(basis_text), [basis_id]))
            out.append(_derived(noi_id, raw_noi, noi_ids, _sum_formula(noi_ids)))
            if raw_ds is not None:
                ds_row = _derived(ds_id, raw_ds, ds_ids, _sum_formula(ds_ids))
                out.append(ds_row)
            else:
                ds_row, fb = _c6_annual_ds(prefix, loan, share, share_refs, codes)
                out.append(ds_row)
                if fb is not None:
                    out.append(fb)
            ds_val = _row_decimal(ds_row)
            if ds_val not in (None, 0):
                out.append(_derived(
                    dscr_id, raw_noi / ds_val, [noi_id, ds_id],
                    "{0} / {1}".format(noi_id, ds_id),
                ))
            else:
                out.append(_note(
                    dscr_id, "not computed (debt service is zero or missing)", [noi_id, ds_id],
                ))
            return out

        if servicer_annualized:
            basis_text = "annual (servicer-annualized): {0} to {1}{2}".format(
                start_iso, end_iso, older_suffix
            )
            out.append(_note(basis_id, basis_text, noi_ids + [ratio_id]))
            out.append(_note(class_id, "annual ({0})".format(basis_text), [basis_id, ratio_id]))
            out.append(_derived(noi_id, raw_noi, noi_ids, _sum_formula(noi_ids)))
            ds_row = _derived(ds_id, raw_ds, ds_ids, _sum_formula(ds_ids))
            out.append(ds_row)
            if raw_ds != 0:
                out.append(_derived(
                    dscr_id, raw_noi / raw_ds, [noi_id, ds_id],
                    "{0} / {1}".format(noi_id, ds_id),
                ))
            else:
                out.append(_note(
                    dscr_id, "not computed (debt service is zero or missing)", [noi_id, ds_id],
                ))
            return out

        if 6 <= months <= 11:
            # B-BAR C1: annualize 6-11 month statements by x 12 / months
            ann_noi = raw_noi * Decimal(12) / Decimal(months)
            basis_text = "annualized from {0} months: {1} to {2}{3}".format(
                months, start_iso, end_iso, older_suffix
            )
            out.append(_note(basis_id, basis_text, noi_ids))
            out.append(_note(class_id, "annual ({0})".format(basis_text), [basis_id]))
            out.append(_derived(
                noi_id, ann_noi, noi_ids,
                "({0}) * 12 / {1}".format(_sum_formula(noi_ids), months),
            ))
            if raw_ds is not None:
                ann_ds = raw_ds * Decimal(12) / Decimal(months)
                ds_row = _derived(
                    ds_id, ann_ds, ds_ids,
                    "({0}) * 12 / {1}".format(_sum_formula(ds_ids), months),
                )
                out.append(ds_row)
            else:
                ds_row, fb = _c6_annual_ds(prefix, loan, share, share_refs, codes)
                out.append(ds_row)
                if fb is not None:
                    out.append(fb)
            ds_val = _row_decimal(ds_row)
            if ds_val not in (None, 0):
                out.append(_derived(
                    dscr_id, ann_noi / ds_val, [noi_id, ds_id],
                    "{0} / {1}".format(noi_id, ds_id),
                ))
            else:
                out.append(_note(
                    dscr_id, "not computed (debt service is zero or missing)", [noi_id, ds_id],
                ))
            return out

        # 1 <= months < 6: period basis (B-BAR C1 / M2 / JUDGE-RULES)
        basis_text = "period of {0} months: {1} to {2}{3}".format(
            months, start_iso, end_iso, older_suffix
        )
        out.append(_note(basis_id, basis_text, noi_ids))
        out.append(_note(
            class_id,
            "period ({0} months; statement period under 6 months)".format(months),
            [basis_id],
        ))
        out.append(_derived(noi_id, raw_noi, noi_ids, _sum_formula(noi_ids)))
        if raw_ds is not None:
            out.append(_derived(ds_id, raw_ds, ds_ids, _sum_formula(ds_ids)))
            if raw_ds != 0:
                out.append(_derived(
                    dscr_id, raw_noi / raw_ds, [noi_id, ds_id],
                    "{0} / {1}".format(noi_id, ds_id),
                ))
            else:
                out.append(_note(
                    dscr_id, "not computed (debt service is zero or missing)", [noi_id, ds_id],
                ))
        else:
            out.append(_note(ds_id, "not computed (debt service missing)", noi_ids))
            out.append(_note(
                dscr_id, "not computed (debt service is zero or missing)", [noi_id, ds_id],
            ))
        return out

    # No valid current operating statement: B-BAR C4 underwritten fallback
    date_refs = [
        row["id"] for index in indices for el in (_START, _END)
        for row in (properties.get(index, {}).get(el),)
        if isinstance(row, dict) and row.get("id")
    ]
    noi_uw_val = _figure(by_id, noi_uw_id, _fallback_noi_uw(properties, indices))
    if noi_uw_val is not None:
        basis_text = "underwritten at securitization"
        noi_uw_refs = ([noi_uw_id] if noi_uw_id in by_id else []) + date_refs
        out = [
            _note(ratio_id, "not computed (underwritten NOI basis)", noi_uw_refs),
            _note(basis_id, basis_text, noi_uw_refs),
            _note(class_id, "annual (underwritten at securitization)", [basis_id]),
            _derived(noi_id, noi_uw_val, [noi_uw_id], noi_uw_id),
            _note(
                "{0}_fallback_noi_underwritten".format(prefix),
                "fallback: NOI uses netOperatingIncomeSecuritizationAmount (no current operating statement filed)",
                [noi_uw_id], policy_line="fallback",
            ),
        ]
        # Per JUDGE-RULES: on underwritten basis, filed most recent DS is NOT used; use C6 only.
        ds_row, fb = _c6_annual_ds(prefix, loan, share, share_refs, codes)
        out.append(ds_row)
        if fb is not None:
            out.append(fb)
        ds_val = _row_decimal(ds_row)
        if ds_val not in (None, 0):
            out.append(_derived(
                dscr_id, noi_uw_val / ds_val, [noi_id, ds_id],
                "{0} / {1}".format(noi_id, ds_id),
            ))
        else:
            reason_text = ds_row.get("text") if isinstance(ds_row, dict) else None
            out.append(_note(
                dscr_id,
                reason_text or "not computed (debt service is zero or missing)",
                [noi_id, ds_id],
            ))
        return out

    # Neither current statement nor underwritten NOI available
    if staggered:
        basis_text = "none: properties filed different statement periods"
    else:
        basis_text = "none: no operating statement filed in the searched filings"
    return [
        _note(ratio_id, "not computed (no operating statement filed)", []),
        _note(basis_id, basis_text, []),
        _note(class_id, "not computed (no operating statement filed)", [basis_id]),
        _note(noi_id, "not computed (no operating statement filed)", [basis_id]),
        _note(ds_id, "not computed (no operating statement filed)", [basis_id]),
        _note(dscr_id, "not computed (no operating statement filed)", [basis_id]),
    ]


def _int_element(loan, element):
    row = loan.get(element)
    raw = row.get("raw_text") if isinstance(row, dict) else row
    if raw is None:
        return None
    try:
        return int(Decimal(str(raw).strip()))
    except (DecimalException, TypeError, ValueError):
        return None


def _zero_or_none(value):
    return value is not None and value == 0


def _add_months(day, months):
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def _whole_balance_usable(loan, file_date):
    reasons = []
    interest_only = loan.get("interestOnlyIndicator")
    io_raw = interest_only.get("raw_text") if isinstance(interest_only, dict) else interest_only
    io_parsed = parse_bool(str(io_raw).strip() if io_raw is not None else None)
    if io_parsed is not True:
        reasons.append("IO indicator not true")
    principal = _row_decimal(loan.get("scheduledPrincipalAmount"))
    if not _zero_or_none(principal):
        reasons.append("scheduled principal not zero")
    current = _row_decimal(loan.get("reportPeriodEndScheduledLoanBalanceAmount"))
    securitization = _row_decimal(
        loan.get("scheduledPrincipalBalanceSecuritizationAmount")
    )
    if current is None or securitization is None or current != securitization:
        reasons.append("balance differs from securitization balance")
    amortization = _int_element(loan, "originalAmortizationTermNumber")
    if amortization != 0:
        io_term = _int_element(loan, "originalInterestOnlyTermNumber")
        origination_row = loan.get("originationDate")
        origination_raw = (
            origination_row.get("raw_text")
            if isinstance(origination_row, dict) else origination_row
        )
        origination = parse_date(origination_raw)
        if io_term is None or origination is None or file_date is None:
            reasons.append("amortizing after IO term")
        elif file_date >= _add_months(origination, io_term):
            reasons.append("amortizing after IO term")
    modified = False
    for element in ("modifiedIndicator", "reportPeriodModificationIndicator"):
        row = loan.get(element)
        raw = row.get("raw_text") if isinstance(row, dict) else row
        if parse_bool(str(raw).strip() if raw is not None else None) is True:
            modified = True
    code_row = loan.get("modificationCode")
    code_raw = code_row.get("raw_text") if isinstance(code_row, dict) else code_row
    if str(code_raw or "").strip():
        modified = True
    if modified:
        reasons.append("modified")
    return not reasons, reasons


def split(prefix, rows_input, whole_rows, codes, file_date):
    loan, _ = _index(rows_input)
    structure_row = loan.get("loanStructureCode")
    result = []
    if structure_row is None:
        result.append(_note(
            "{0}_split".format(prefix),
            "not computed (loan structure code not filed)", [],
            split=None, value_bool=None,
        ))
        result.append(_note(
            "{0}_whole_balance_usable".format(prefix),
            "not computed (loan structure code not filed)", [],
            usable=None, value_bool=None,
        ))
        return result
    else:
        code = structure_row.get("raw_text")
        description = _decode("loanStructureCode", code, codes)
        is_split = "whole loan" not in description.strip().lower()
        if is_split:
            text = "split loan"
        else:
            text = "whole loan"
        result.append(_note(
            "{0}_split".format(prefix), text, [structure_row["id"]],
            split=bool(is_split), value_bool=bool(is_split),
        ))

    fd = _as_date(file_date)
    usable, reasons = _whole_balance_usable(loan, fd)
    refs = [
        row["id"] for row in (
            loan.get("interestOnlyIndicator"),
            loan.get("scheduledPrincipalAmount"),
            loan.get("reportPeriodEndScheduledLoanBalanceAmount"),
            loan.get("scheduledPrincipalBalanceSecuritizationAmount"),
            loan.get("originalAmortizationTermNumber"),
            loan.get("originalInterestOnlyTermNumber"),
            loan.get("modifiedIndicator"),
            loan.get("reportPeriodModificationIndicator"),
        ) if isinstance(row, dict)
    ]
    if usable:
        text = "cut-off whole balance usable (interest-only and unmodified)"
    else:
        text = "not computed (split, amortizing or modified): " + "; ".join(reasons)
    result.append(_note(
        "{0}_whole_balance_usable".format(prefix), text, refs,
        usable=bool(usable), value_bool=bool(usable),
    ))
    return result


def _defeased(properties, indices, codes):
    found = False
    refs = []
    for index in indices:
        row = properties.get(index, {}).get("DefeasedStatusCode")
        if row is None or not row.get("raw_text"):
            continue
        refs.append(row["id"])
        description = _decode(
            "DefeasedStatusCode", row.get("raw_text"), codes,
        )
        text = description.strip().lower()
        if "full" in text and "defeasance" in text:
            found = True
    return found, refs


def status(prefix, rows_input, codes):
    loan, properties = _index(rows_input)
    indices = sorted(properties.keys())
    result = []

    balance_row = loan.get("reportPeriodEndScheduledLoanBalanceAmount")
    liquidation_row = loan.get("liquidationPrepaymentCode")
    zero = _zero_or_none(_row_decimal(balance_row))
    liq_code_text = (
        str(liquidation_row.get("raw_text", "")).strip()
        if liquidation_row is not None else ""
    )
    # Curtailment codes (1, 10, 11) are not liquidation end states (JUDGE-RULES).
    liquidation_code = bool(liq_code_text) and liq_code_text not in _CURTAILMENT_CODES
    liquidated = bool(zero or liquidation_code)
    liquidated_refs = [
        row["id"] for row in (balance_row, liquidation_row) if isinstance(row, dict)
    ]
    liquidated_text = "liquidated" if liquidated else "not liquidated"
    result.append(_note(
        "{0}_liquidated".format(prefix), liquidated_text, liquidated_refs,
        liquidated=liquidated, value_bool=bool(liquidated),
    ))

    defeased, defeased_refs = _defeased(properties, indices, codes)
    defeased_text = "defeased" if defeased else "not defeased"
    result.append(_note(
        "{0}_defeased".format(prefix), defeased_text, defeased_refs,
        defeased=defeased, value_bool=bool(defeased),
    ))

    transfer_row = loan.get("mostRecentSpecialServicerTransferDate")
    return_row = loan.get("mostRecentMasterServicerReturnDate")
    transfer = parse_date(
        transfer_row.get("raw_text") if isinstance(transfer_row, dict) else transfer_row
    )
    returned = parse_date(
        return_row.get("raw_text") if isinstance(return_row, dict) else return_row
    )
    if transfer is None:
        active = False
    else:
        active = returned is None or not (returned > transfer)
    servicing_refs = [
        row["id"] for row in (transfer_row, return_row) if isinstance(row, dict)
    ]
    servicing_text = (
        "special servicing active" if active
        else "special servicing not active"
    )
    result.append(_note(
        "{0}_special_servicing".format(prefix), servicing_text,
        servicing_refs, active=bool(active), value_bool=bool(active),
    ))

    modified_row = loan.get("modifiedIndicator")
    period_modified_row = loan.get("reportPeriodModificationIndicator")
    modification_code_row = loan.get("modificationCode")
    modified = False
    modified_invalid = False
    for row, element in (
        (modified_row, "modifiedIndicator"),
        (period_modified_row, "reportPeriodModificationIndicator"),
    ):
        if isinstance(row, dict):
            parsed = parse_bool(str(row.get("raw_text", "")).strip())
            if parsed is True:
                modified = True
            elif parsed is None and str(row.get("raw_text", "")).strip() != "":
                modified_invalid = True
    if isinstance(modification_code_row, dict) and str(modification_code_row.get("raw_text", "")).strip() != "":
        modified = True
    modified_refs = [
        row["id"] for row in (modified_row, period_modified_row, modification_code_row)
        if isinstance(row, dict)
    ]
    if modified_invalid and not modified:
        modified_text = "not computed (invalid boolean: modifiedIndicator)"
    else:
        modified_text = "modified" if modified else "not modified"
    result.append(_note(
        "{0}_modified".format(prefix), modified_text, modified_refs,
        modified=bool(modified), value_bool=bool(modified),
    ))
    return result
