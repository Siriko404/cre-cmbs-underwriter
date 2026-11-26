"""Monitoring flags F1-F7 and liquidation/defeasance labels (s.5.5)."""

from __future__ import annotations

import re
from datetime import date, datetime, timezone
from decimal import Decimal, DecimalException

from . import abs as abs_mod
from . import cre_measures
from . import loans
from . import policy as policy_mod
from . import rows

FLAG_NAMES = (
    ("dscr_below_floor", 1),
    ("dscr_drop", 2),
    ("occupancy_drop", 3),
    ("maturity_near", 4),
    ("payment_not_current", 5),
    ("special_servicing", 6),
    ("modified", 7),
)

_POLICY_FLAG_KEYS = {"maturity_near": "maturity_near_months"}
_NOT_APPLICABLE = "not applicable (property interview)"
_NOT_REPORTED = "not reported"
_MONTH_SUFFIX = re.compile(r"_M(\d{6})$")
_LOCATOR_MONTH = re.compile(r"@(\d{6})\s*$")
_DIGITS = re.compile(r"\D")
_FLAG_MEASURES = ("dscr", "dscr_uw", "occupancy", "occupancy_uw")


def iter_rows(value):
    """Yield row dicts from a row, an id map or a nested month map."""
    if value is None:
        return
    if isinstance(value, dict):
        if isinstance(value.get("id"), str) or "kind" in value:
            yield value
            return
        for item in value.values():
            yield from iter_rows(item)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            yield from iter_rows(item)


def month_from_id(row_id):
    match = _MONTH_SUFFIX.search(str(row_id or ""))
    return match.group(1) if match else None


def strip_month_suffix(row_id):
    return _MONTH_SUFFIX.sub("", row_id)


def _decimal(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    try:
        number = Decimal(str(value).strip())
    except (DecimalException, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _parse_date(value):
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if re.fullmatch(r"\d{8}", text):
        text = text[:4] + "-" + text[4:6] + "-" + text[6:]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    parts = re.split(r"[-/.]", text)
    if len(parts) != 3:
        return None
    try:
        numbers = [int(part) for part in parts]
    except ValueError:
        return None
    if len(parts[0]) == 4:
        year, month, day = numbers
    else:
        month, day, year = numbers
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _date_of(row):
    if not isinstance(row, dict):
        return None
    for key in ("raw_text", "value", "quote", "text"):
        parsed = _parse_date(row.get(key))
        if parsed is not None:
            return parsed
    return None


def _month_key(value):
    if isinstance(value, date):
        return value.strftime("%Y%m")
    text = str(value).strip()
    digits = _DIGITS.sub("", text)
    if len(digits) >= 6:
        return digits[:6]
    return text or None


def _group_rows(rows_by_month):
    groups = {}
    if isinstance(rows_by_month, dict):
        items = list(rows_by_month.items())
    else:
        items = [(None, rows_by_month)]
    for key, value in items:
        fallback = _month_key(key)
        for row in iter_rows(value):
            locator = row.get("locator")
            match = _LOCATOR_MONTH.search(str(locator)) if locator else None
            month = match.group(1) if match else None
            if month is None:
                month = month_from_id(row.get("id"))
            if month is None:
                month = fallback
            if month is not None:
                groups.setdefault(month, []).append(row)
    return groups


def _row_map(month_rows):
    result = {}
    for row in month_rows:
        row_id = row.get("id")
        if not isinstance(row_id, str):
            continue
        base = strip_month_suffix(row_id)
        result[base] = row
        if base != row_id:
            result[row_id] = row
    return result


def _policy_number(policy, dotted):
    return policy_mod.value(policy, dotted)


def _measure(row_map, prefix, suffix):
    row = row_map.get("{0}_{1}".format(prefix, suffix))
    if row is None:
        return None, []
    number = _decimal(row.get("value"))
    return number, [row["id"]]


def _ensure_month_measures(row_map, prefix, policy):
    missing = [
        name for name in _FLAG_MEASURES
        if "{0}_{1}".format(prefix, name) not in row_map
    ]
    if not missing:
        return
    base_rows = {}
    has_xml = False
    for key, row in row_map.items():
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        base_id = strip_month_suffix(row["id"])
        if key != base_id:
            continue
        if row.get("kind") == "xml":
            has_xml = True
        copied = dict(row)
        copied["id"] = base_id
        base_rows[base_id] = copied
    if not has_xml:
        return
    xml_rows = [row for row in base_rows.values() if row.get("kind") == "xml"]
    if "dscr" in missing or "occupancy" in missing:
        codes = abs_mod._load_codes()
        for row in loans.aggregate(prefix, xml_rows, codes):
            row_id = row["id"]
            if row_id not in row_map:
                row_map[row_id] = row
            if row_id not in base_rows:
                base_rows[row_id] = row
    if "dscr_uw" in missing or "occupancy_uw" in missing:
        computed = cre_measures.measures(
            prefix, list(base_rows.values()), policy, "loan"
        )
        for row in computed:
            row_id = row["id"]
            if row_id not in row_map:
                row_map[row_id] = row


def _status(row_map, prefix, name, field, token):
    row = row_map.get("{0}_{1}".format(prefix, name))
    if row is None:
        return None, []
    value = row.get(field)
    if isinstance(value, bool):
        return value, [row["id"]]
    text = str(row.get("text") or "").strip().lower()
    if text.startswith("not ") or ("not " + token) in text:
        return False, [row["id"]]
    if token in text:
        return True, [row["id"]]
    return False, [row["id"]]


def _bool(raw):
    text = str(raw or "").strip().lower()
    if text in ("true", "1", "y"):
        return True
    if text in ("false", "0", "n"):
        return False
    return None


def _liquidated(row_map, prefix):
    value, refs = _status(row_map, prefix, "liquidated", "liquidated", "liquidated")
    if value is not None:
        return value, refs
    balance = row_map.get("{0}_reportPeriodEndScheduledLoanBalanceAmount".format(prefix))
    liquidation = row_map.get("{0}_liquidationPrepaymentCode".format(prefix))
    refs = [row["id"] for row in (balance, liquidation) if row is not None]
    zero = _decimal(balance.get("value")) == 0 if balance is not None else False
    coded = bool(str(liquidation.get("raw_text") or "").strip()) if liquidation else False
    return bool(zero or coded), refs


def _defeased(row_map, prefix):
    value, refs = _status(row_map, prefix, "defeased", "defeased", "defeased")
    if value is not None:
        return value, refs
    found = False
    refs = []
    for row_id, row in row_map.items():
        if not re.fullmatch(re.escape(prefix) + r"_P\d+_DefeasedStatusCode", row_id):
            continue
        code = str(row.get("raw_text") or "").strip()
        if not code:
            continue
        refs.append(row_id)
        try:
            description = abs_mod.decode("DefeasedStatusCode", code)
        except Exception:
            description = ""
        text = description.strip().lower()
        if "full" in text and "defeas" in text:
            found = True
    return found, refs


def _special_servicing(row_map, prefix):
    value, refs = _status(
        row_map, prefix, "special_servicing", "active", "active"
    )
    if value is not None:
        return value, refs
    transfer_row = row_map.get(
        "{0}_mostRecentSpecialServicerTransferDate".format(prefix)
    )
    return_row = row_map.get(
        "{0}_mostRecentMasterServicerReturnDate".format(prefix)
    )
    transfer = _date_of(transfer_row)
    returned = _date_of(return_row)
    active = transfer is not None and (returned is None or returned <= transfer)
    refs = [row["id"] for row in (transfer_row, return_row) if row is not None]
    return bool(active), refs


def _modified(row_map, prefix):
    value, refs = _status(row_map, prefix, "modified", "modified", "modified")
    found = bool(value)
    refs = list(refs)
    for element in ("modifiedIndicator", "reportPeriodModificationIndicator"):
        row = row_map.get("{0}_{1}".format(prefix, element))
        if row is None:
            continue
        if _bool(row.get("raw_text")) is True:
            found = True
            refs.append(row["id"])
    code = row_map.get("{0}_modificationCode".format(prefix))
    if code is not None and str(code.get("raw_text") or "").strip():
        found = True
        refs.append(code["id"])
    return found, refs


def _result(raised, text, refs):
    return {
        "raised": raised,
        "text": text,
        "refs": [ref for ref in refs if ref],
    }


def _word(raised):
    return "raised" if raised else "not raised"


def _evaluate(name, row_map, prefix, policy, mode, as_of):
    if mode == "property" and name not in (
        "dscr_below_floor", "maturity_near"
    ):
        return _result(None, _NOT_APPLICABLE, [])

    if name == "dscr_below_floor":
        number, refs = _measure(row_map, prefix, "dscr")
        if number is None:
            return _result(None, _NOT_REPORTED, refs)
        raised = number < _policy_number(policy, "flags.dscr_below_floor")
        return _result(raised, _word(raised), refs)

    if name == "dscr_drop":
        current, current_refs = _measure(row_map, prefix, "dscr")
        uw, uw_refs = _measure(row_map, prefix, "dscr_uw")
        refs = current_refs + uw_refs
        if current is None or uw is None:
            return _result(None, _NOT_REPORTED, refs)
        threshold = _policy_number(policy, "flags.dscr_drop")
        raised = current < uw * (Decimal(1) - threshold)
        return _result(raised, _word(raised), refs)

    if name == "occupancy_drop":
        current, current_refs = _measure(row_map, prefix, "occupancy")
        uw, uw_refs = _measure(row_map, prefix, "occupancy_uw")
        refs = current_refs + uw_refs
        if current is None or uw is None:
            return _result(None, _NOT_REPORTED, refs)
        threshold = _policy_number(policy, "flags.occupancy_drop")
        raised = current < uw - threshold
        return _result(raised, _word(raised), refs)

    if name == "maturity_near":
        maturity_row = row_map.get("{0}_maturity_date".format(prefix))
        if maturity_row is None:
            maturity_row = row_map.get("{0}_maturityDate".format(prefix))
        maturity = _date_of(maturity_row)
        if mode == "property":
            start_row = None
            start = _parse_date(as_of)
            if start is None:
                start = datetime.now(timezone.utc).date()
        else:
            start_row = row_map.get("{0}_reportingPeriodEndDate".format(prefix))
            start = _date_of(start_row)
        refs = [
            row["id"] for row in (maturity_row, start_row) if row is not None
        ]
        if maturity is None or start is None:
            return _result(None, _NOT_REPORTED, refs)
        months = (
            (maturity.year - start.year) * 12
            + (maturity.month - start.month)
            - (1 if maturity.day < start.day else 0)
        )
        threshold = _policy_number(policy, "flags.maturity_near_months")
        raised = months <= threshold
        return _result(raised, _word(raised), refs)

    if name == "payment_not_current":
        row = row_map.get("{0}_paymentStatusLoanCode".format(prefix))
        code = str(row.get("raw_text") or "").strip() if row is not None else ""
        refs = [row["id"]] if row is not None else []
        if not code:
            return _result(None, _NOT_REPORTED, refs)
        try:
            description = abs_mod.decode("paymentStatusLoanCode", code)
        except Exception:
            return _result(None, _NOT_REPORTED, refs)
        raised = description.strip().lower() != "current"
        return _result(raised, _word(raised), refs)

    if name == "special_servicing":
        active, refs = _special_servicing(row_map, prefix)
        return _result(active, _word(active), refs)

    modified, refs = _modified(row_map, prefix)
    return _result(modified, _word(modified), refs)


def _policy_flag_id(policy, name, number):
    key = _POLICY_FLAG_KEYS.get(name, name)
    flags = policy.get("flags", {}) if isinstance(policy, dict) else {}
    node = flags.get(key, {})
    if isinstance(node, dict) and node.get("id"):
        return node["id"]
    return "F{0}".format(number)


def _flag_row(prefix, number, month, result, policy):
    policy_line = _policy_flag_id(policy, FLAG_NAMES[number - 1][0], number)
    row = rows.note(
        "{0}_F{1}_M{2}".format(prefix, number, month),
        result["text"], result["refs"], "", policy_line,
    )
    row["raised"] = result["raised"]
    return row


def _changed_row(prefix, number, month, current, previous, policy):
    policy_line = _policy_flag_id(policy, FLAG_NAMES[number - 1][0], number)
    row_id = "{0}_F{1}_changed_M{2}".format(prefix, number, month)
    if previous is None:
        row = rows.note(
            row_id, _NOT_REPORTED, [current["id"]], "", policy_line,
        )
        row.update({"changed": None, "previous": None, "current": None})
        return row
    now = current["raised"] is True
    before = previous["raised"] is True
    changed = now != before
    text = "changed" if changed else "unchanged"
    row = rows.note(
        row_id, text, [current["id"], previous["id"]], "", policy_line,
    )
    row.update({"changed": changed, "previous": before, "current": now})
    return row


def flags(prefix, rows_by_month, policy, mode, as_of=None):
    """Return flag, changed and status-label note rows grouped by YYYYMM."""
    prefix = str(prefix)
    output = []
    previous = {}
    groups = _group_rows(rows_by_month)
    for month in sorted(groups):
        row_map = _row_map(groups[month])
        if mode != "property":
            _ensure_month_measures(row_map, prefix, policy)
        label = None
        refs = []
        if mode != "property":
            liquidated, liquidated_refs = _liquidated(row_map, prefix)
            defeased, defeased_refs = _defeased(row_map, prefix)
            if liquidated:
                label = "liquidated"
                refs = liquidated_refs
            elif defeased:
                label = "defeased"
                refs = defeased_refs
        if label is not None:
            row = rows.note(
                "{0}_label_M{1}".format(prefix, month),
                "not graded ({0})".format(label), refs,
            )
            row.update({
                "label": label,
                "graded": False,
                "liquidated": label == "liquidated",
                "defeased": label == "defeased",
            })
            output.append(row)
            previous = {}
            continue
        current = {}
        for name, number in FLAG_NAMES:
            result = _evaluate(name, row_map, prefix, policy, mode, as_of)
            row = _flag_row(prefix, number, month, result, policy)
            output.append(row)
            current[name] = row
        if mode == "watch":
            for name, number in FLAG_NAMES:
                output.append(
                    _changed_row(
                        prefix, number, month,
                        current[name], previous.get(name), policy,
                    )
                )
        previous = current
    return output
