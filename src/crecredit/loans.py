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
    rows = []
    for element in loan_fields:
        raw = asset["loan"].get(element)
        if raw is None:
            continue
        raw_text = str(raw).strip()
        if raw_text == "":
            continue
        rows.append({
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
            rows.append({
                "id": "L{0}_P{1}_{2}{3}".format(asset_number, index, element, suffix),
                "kind": "xml", "file": file, "asset_number": asset_number,
                "level": "property", "property_index": index,
                "element": element, "raw_text": raw_text,
                "value": _decimal(raw_text), "scale": 1,
            })
    return rows


_NOI = "mostRecentNetOperatingIncomeAmount"
_DS = "mostRecentDebtServiceAmount"
_VALUATION = "mostRecentValuationAmount"
_VALUATION_UW = "valuationSecuritizationAmount"
_NOI_UW = "netOperatingIncomeSecuritizationAmount"
_OCCUPANCY = "mostRecentPhysicalOccupancyPercentage"
_DSCR_CODE = "mostRecentDebtServiceCoverageCode"
_START = "mostRecentFinancialsStartDate"
_END = "mostRecentFinancialsEndDate"


def _index(rows):
    loan = {}
    properties = {}
    for row in rows:
        if row.get("kind") != "xml":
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
        periods.append((start.get("raw_text"), end.get("raw_text")))
    return periods


def _missing_financials(prefix, reason):
    result = []
    for row_id in ("noi", "ds", "dscr", "occupancy"):
        result.append(_note(
            "{0}_{1}".format(prefix, row_id),
            "not computed ({0})".format(reason), [],
        ))
    return result


def _single(properties, index, prefix):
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
    occupancy = _row_decimal(occupancy_row)
    if occupancy is None:
        refs = [] if occupancy_row is None else [occupancy_row["id"]]
        result.append(_note(
            "{0}_occupancy".format(prefix),
            "not computed (occupancy missing)", refs,
        ))
    else:
        result.append(_derived(
            "{0}_occupancy".format(prefix), occupancy,
            [occupancy_row["id"]], occupancy_row["id"],
        ))
    return result


def _summed(properties, indices, prefix):
    noi_rows = [properties[index][_NOI] for index in indices]
    ds_rows = [properties[index][_DS] for index in indices]
    noi_ids = [row["id"] for row in noi_rows]
    ds_ids = [row["id"] for row in ds_rows]
    noi = sum((_row_decimal(row) for row in noi_rows), Decimal(0))
    ds = sum((_row_decimal(row) for row in ds_rows), Decimal(0))
    result = [
        _derived(
            "{0}_noi".format(prefix), noi, noi_ids, _sum_formula(noi_ids),
        ),
        _derived(
            "{0}_ds".format(prefix), ds, ds_ids, _sum_formula(ds_ids),
        ),
    ]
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


def aggregate(prefix, rows, codes=None):
    indices_list = None
    loan, properties = _index(rows)
    indices = sorted(properties.keys())
    if not indices:
        # maybe no property rows; try range 0
        indices = []
    result = [
        _sum_property_element(
            prefix, _VALUATION, indices, properties,
            ("valuation", "property value missing"),
        ),
        _sum_property_element(
            prefix, _VALUATION_UW, indices, properties,
            ("valuation_uw", "property value missing"),
        ),
        _sum_property_element(
            prefix, _NOI_UW, indices, properties,
            ("noi_uw", "property NOI missing"),
        ),
    ]

    code_row = None
    for index in indices:
        code_row = properties.get(index, {}).get(_DSCR_CODE)
        if code_row is not None and code_row.get("raw_text"):
            break
        code_row = None
    filled = _filled(properties, indices)
    if code_row is None:
        if len(indices) == 1 and len(filled) == 1:
            result.extend(_single(properties, filled[0], prefix))
            return result
        result.extend(_missing_financials(prefix, "no DSCR indicator code"))
        return result

    code = code_row.get("raw_text")
    description = _decode(_DSCR_CODE, code, codes)

    # Consolidated handling (code checked before single-filled)
    if "consolidated" in description.lower() or (
        len(indices) == 1 and len(filled) == 1
    ):
        if filled:
            result.extend(_single(properties, filled[0], prefix))
            return result
        reason = "property NOI missing" if any(
            _row_decimal(properties.get(i, {}).get(_NOI)) is None for i in indices
        ) else "consolidated financials missing"
        result.extend(_missing_financials(prefix, reason))
        return result

    if "full" in description.lower():
        if not filled or len(filled) != len(indices):
            if any(
                _row_decimal(properties.get(i, {}).get(_NOI)) is None for i in indices
            ):
                reason = "property NOI missing"
            else:
                reason = "property financials missing"
            result.extend(_missing_financials(prefix, reason))
            return result
        periods = _periods(properties, indices)
        if len(periods) != len(indices) or len(set(periods)) != 1:
            for row_id in ("noi", "ds", "dscr", "occupancy"):
                result.append(_note(
                    "{0}_{1}".format(prefix, row_id),
                    "not computed (staggered property periods)", [],
                ))
            return result
        result.extend(_summed(properties, indices, prefix))
        return result

    reason = "not computed ({0})".format(description)
    for row_id in ("noi", "ds", "dscr", "occupancy"):
        result.append(_note(
            "{0}_{1}".format(prefix, row_id), reason, [code_row["id"]],
        ))
    return result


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


def whole_share(prefix, rows):
    """Select the prospectus whole balance, falling back to the original only
    when no cut-off balance row exists. Returns ``(value, used_fallback)``.
    """
    by_id = {
        row.get("id"): row for row in rows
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


def annualization(prefix, rows, whole_share):
    loan, properties = _index(rows)
    indices = sorted(properties.keys())
    ratio_id = "{0}_annualization_ratio".format(prefix)
    class_id = "{0}_annualization".format(prefix)
    noi_id = "{0}_noi".format(prefix)
    noi_uw_id = "{0}_noi_uw".format(prefix)
    basis_id = "{0}_noi_basis".format(prefix)
    ds_period_id = "{0}_ds_period".format(prefix)
    dscr_id = "{0}_dscr".format(prefix)
    ds_id = "{0}_ds".format(prefix)
    by_id = {
        row.get("id"): row for row in rows
        if isinstance(row, dict) and row.get("id")
    }

    months = _annualization_months(properties, indices)
    basis_rows = []
    period_actual = False
    noi_value = None
    if months is not None and 0 < months < 12:
        noi_value = _figure(
            by_id, noi_id, _fallback_noi(properties, indices),
        )
        uw_value = _figure(
            by_id, noi_uw_id, _fallback_noi_uw(properties, indices),
        )
        basis_ratio = None
        if noi_value is not None and uw_value not in (None, 0):
            basis_ratio = noi_value / uw_value
            period_actual = (
                abs(basis_ratio - Decimal(months) / Decimal(12))
                <= Decimal("0.15")
                and abs(basis_ratio - Decimal(1)) > Decimal("0.25")
            )
        if period_actual:
            text = (
                "period ({0} months; NOI / underwritten NOI = {1})".format(
                    months, basis_ratio,
                )
            )
        else:
            text = "annualized by the servicer"
        basis_rows.append(_note(basis_id, text, [noi_id, noi_uw_id]))

    ds_rows = []
    for index in indices:
        row = properties.get(index, {}).get(_DS)
        if row is not None and _row_decimal(row) is not None:
            ds_rows.append(row)
    total_row = loan.get("totalScheduledPrincipalInterestDueAmount")
    share = _decimal(whole_share)
    inputs = [row["id"] for row in ds_rows]
    if total_row is not None:
        inputs.append(total_row["id"])

    def unclear(reason):
        return basis_rows + [
            _note(ratio_id, reason, inputs),
            _note(class_id, "unclear ({0})".format(reason), [ratio_id]),
        ]

    def not_computed(reason, extra=None):
        text = "not computed ({0})".format(reason)
        refs = inputs + [row["id"] for row in (extra or []) if isinstance(row, dict)]
        return basis_rows + [
            _note(ratio_id, text, refs),
            _note(class_id, text, [ratio_id]),
        ]

    if not ds_rows:
        return unclear("annualization unclear (debt service missing)")
    ds = sum((_row_decimal(row) for row in ds_rows), Decimal(0))
    total = _row_decimal(total_row)
    split_row = by_id.get("{0}_split".format(prefix))
    if isinstance(split_row, dict) and split_row.get("split") is None and share is None:
        return not_computed("split status unknown", [split_row])
    if total is None:
        return not_computed("scheduled P&I missing")
    if total == 0:
        return not_computed("scheduled P&I is zero")
    if share is None:
        return unclear("annualization unclear")
    if share <= 0:
        return not_computed("whole share is zero")
    if months is not None and months <= 0:
        months = None  # C-AR (task 55): no usable financial period; spec 5.1 ratio needs no months
    period_refs = []
    if months is None:  # the label still cites the financials date rows (missing or invalid)
        period_refs = [
            row["id"] for row in (
                properties.get(index, {}).get(element)
                for index in indices for element in (_START, _END)
            ) if isinstance(row, dict) and row.get("id")
        ]

    denominator = Decimal(12) * total * share
    ratio = ds / denominator
    ds_ids = [row["id"] for row in ds_rows]
    formula = "({0}) / (12 * {1} * {2})".format(
        _sum_formula(ds_ids), total_row["id"], share,
    )
    ratio_row = _derived(ratio_id, ratio, inputs, formula)

    noi_blocked = noi_id in by_id and _row_decimal(by_id[noi_id]) is None
    ds_blocked = ds_id in by_id and _row_decimal(by_id[ds_id]) is None
    if period_actual and ds != 0:
        ds_is_period = months < 12 and abs(
            ratio - Decimal(months) / Decimal(12)
        ) <= Decimal("0.04")
        if not ds_is_period:
            note = "period ({0} months; ratio = {1})".format(months, ratio)
            if noi_blocked or ds_blocked:
                return basis_rows + [
                    ratio_row,
                    _note(class_id, note, [ratio_id]),
                ]
            ds_period_value = ds * Decimal(months) / Decimal(12)
            ds_period_row = _derived(
                ds_period_id, ds_period_value, [ds_id],
                "{0} * {1} / 12".format(ds_id, months),
            )
            dscr_row = _derived(
                dscr_id, noi_value / ds_period_value, [noi_id, ds_period_id],
                "{0} / {1}".format(noi_id, ds_period_id),
            )
            return basis_rows + [
                ratio_row, ds_period_row, dscr_row,
                _note(class_id, note, [ratio_id]),
            ]
    if Decimal("0.97") <= ratio <= Decimal("1.04"):
        note = "annual (debt service / (12 x scheduled P&I x whole share) = {0})".format(ratio)
    elif months is None:
        note = "unclear (ratio = {0}; financial period missing)".format(ratio)
    elif months < 12 and abs(
        ratio - Decimal(months) / Decimal(12)
    ) <= Decimal("0.04"):
        note = "period ({0} months; ratio = {1})".format(months, ratio)
    else:
        note = "unclear (ratio = {0}, {1} months)".format(ratio, months)
    return basis_rows + [ratio_row, _note(class_id, note, [ratio_id] + period_refs)]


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


def split(prefix, rows, whole_rows, codes, file_date):
    loan, _ = _index(rows)
    structure_row = loan.get("loanStructureCode")
    result = []
    if structure_row is None:
        result.append(_note(
            "{0}_split".format(prefix),
            "not computed (split status unknown)", [],
            split=None, value_bool=None,
        ))
        result.append(_note(
            "{0}_whole_balance_usable".format(prefix),
            "not computed (split status unknown)", [],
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


def status(prefix, rows, codes):
    loan, properties = _index(rows)
    indices = sorted(properties.keys())
    result = []

    balance_row = loan.get("reportPeriodEndScheduledLoanBalanceAmount")
    liquidation_row = loan.get("liquidationPrepaymentCode")
    zero = _zero_or_none(_row_decimal(balance_row))
    liquidation_code = (
        liquidation_row is not None
        and bool(str(liquidation_row.get("raw_text", "")).strip())
    )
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
