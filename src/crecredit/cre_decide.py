"""Seven-line first-match-wins outcome rule (s.6)."""

from __future__ import annotations

import re
from decimal import Decimal

from . import policy as policy_mod
from . import rows

_MONTH_SUFFIX = re.compile(r"_M(\d{6})$")

DECLINE_FLAGS = (
    ("dscr_below_floor", 1),
    ("payment_not_current", 5),
    ("special_servicing", 6),
)
WATCH_FLAGS = (
    ("dscr_drop", 2),
    ("occupancy_drop", 3),
    ("maturity_near", 4),
    ("modified", 7),
)
PROPERTY_DECLINE_FLAGS = (("dscr_below_floor", 1),)
PROPERTY_WATCH_FLAGS = (("maturity_near", 4),)

DEFAULT_OUTCOMES = (
    "not graded (liquidated)",
    "not graded (defeased)",
    "not completed (data missing)",
    "decline to refinance",
    "watch-list",
    "refinance with conditions",
    "renew / refinance as proposed",
)


def _iter_rows(value):
    if value is None:
        return
    if isinstance(value, dict):
        if isinstance(value.get("id"), str) or "kind" in value:
            yield value
            return
        for item in value.values():
            yield from _iter_rows(item)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_rows(item)


def _row_map(source):
    result = {}
    for row in _iter_rows(source):
        row_id = row.get("id")
        if isinstance(row_id, str):
            result[row_id] = row
    return result


def _latest_month(row_map):
    months = []
    for row_id in row_map:
        match = _MONTH_SUFFIX.search(row_id)
        if match is not None:
            months.append(match.group(1))
    return max(months) if months else None


def _number(row):
    if row is None:
        return None
    value = row.get("value")
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        return value
    try:
        number = Decimal(str(value).strip())
    except Exception:
        return None
    return number if number.is_finite() else None


def _clean_refs(refs):
    result = []
    for ref in refs:
        if isinstance(ref, str) and ref and ref not in result:
            result.append(ref)
    return result


def _outcome_text(policy, line):
    rules = policy.get("outcome_rule_first_match_wins") if isinstance(policy, dict) else None
    if isinstance(rules, list) and len(rules) >= line:
        text = rules[line - 1].get("outcome")
        if text:
            return text
    return DEFAULT_OUTCOMES[line - 1]


def _status(row, field, token):
    if row is None:
        return False
    value = row.get(field)
    if isinstance(value, bool):
        return value
    text = str(row.get("text") or "").strip().lower()
    return token in text and not text.startswith("not ")


def _emit(prefix, line, refs, text):
    inputs = _clean_refs(refs)
    rule_line = rows.derived(
        "{0}_rule_line".format(prefix), Decimal(line), inputs, str(line),
        "", "rule_{0}".format(line),
    )
    outcome = rows.note(
        "{0}_outcome".format(prefix), text, inputs, "", "rule_{0}".format(line),
    )
    outcome.update({
        "outcome": text,
        "rule_line": line,
        "rule_index": line - 1,
    })
    return [rule_line, outcome]


def _flag_id(prefix, number, month):
    base = "{0}_F{1}".format(prefix, number)
    return "{0}_M{1}".format(base, month) if month else base


def _raised_flag_ids(row_map, prefix, month, flags):
    raised = []
    for _, number in flags:
        row = row_map.get(_flag_id(prefix, number, month))
        if row is not None and row.get("raised") is True:
            raised.append(row["id"])
    return raised


def decide(prefix, rows, policy, mode):
    """Return the rule-line and outcome note rows for the latest month."""
    prefix = str(prefix)
    by_id = _row_map(rows)
    month = _latest_month(by_id)
    label_id = (
        "{0}_label_M{1}".format(prefix, month) if month else None
    )
    decline = PROPERTY_DECLINE_FLAGS if mode == "property" else DECLINE_FLAGS
    watch = PROPERTY_WATCH_FLAGS if mode == "property" else WATCH_FLAGS

    if mode != "property":
        label = by_id.get(label_id) if label_id else None
        liquidated = _status(
            by_id.get("{0}_liquidated".format(prefix)), "liquidated", "liquidated"
        ) or (label is not None and label.get("label") == "liquidated")
        if liquidated:
            refs = [label_id] if label is not None else []
            refs.append("{0}_liquidated".format(prefix))
            return _emit(prefix, 1, refs, _outcome_text(policy, 1))

        defeased = _status(
            by_id.get("{0}_defeased".format(prefix)), "defeased", "defeased"
        ) or (label is not None and label.get("label") == "defeased")
        if defeased:
            refs = [label_id] if label is not None else []
            refs.append("{0}_defeased".format(prefix))
            return _emit(prefix, 2, refs, _outcome_text(policy, 2))

    dscr_row = by_id.get("{0}_dscr".format(prefix))
    dscr = _number(dscr_row)
    refs = [dscr_row["id"]] if dscr_row is not None else []
    if dscr is None:
        return _emit(prefix, 3, refs, _outcome_text(policy, 3))

    raised = _raised_flag_ids(by_id, prefix, month, decline)
    if raised:
        return _emit(prefix, 4, refs + raised, _outcome_text(policy, 4))

    raised = _raised_flag_ids(by_id, prefix, month, watch)
    if raised:
        return _emit(prefix, 5, refs + raised, _outcome_text(policy, 5))

    ltv_row = by_id.get("{0}_ltv".format(prefix))
    balance_row = by_id.get("{0}_balance".format(prefix))
    ltv = _number(ltv_row)
    condition_refs = list(refs)
    for row in (ltv_row, balance_row):
        if row is not None:
            condition_refs.append(row["id"])
    amount_rows = [
        by_id["{0}_{1}_amount".format(prefix, structure)]
        for structure in ("S1", "S2")
        if "{0}_{1}_amount".format(prefix, structure) in by_id
    ]
    condition_refs.extend(row["id"] for row in amount_rows)
    conditions = []

    if dscr < policy_mod.value(policy, "desk_dscr_min"):
        conditions.append("dscr below desk minimum")
    if ltv is None:
        conditions.append("LTV not computed")
    elif ltv > policy_mod.value(policy, "desk_ltv_limit"):
        conditions.append("LTV above desk limit")
    if amount_rows:
        balance = _number(balance_row)
        if balance is not None:
            sized = any(
                row.get("kind") == "derived"
                and _number(row) is not None
                and _number(row) >= balance
                for row in amount_rows
            )
            if not sized:
                conditions.append("neither structure sized at or above the balance")
    if conditions:
        return _emit(prefix, 6, condition_refs, _outcome_text(policy, 6))
    return _emit(prefix, 7, condition_refs, _outcome_text(policy, 7))
