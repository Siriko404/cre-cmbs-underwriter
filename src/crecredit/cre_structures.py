"""s.5.4 refinance sizing, structures and policy checks on Decimal rows."""

from __future__ import annotations

from decimal import Decimal, DecimalException, localcontext

from . import rows
from .mathx import constant

_TOL = Decimal("1e-9")
_STRUCTURES = ("S1", "S2")
_LIMITS = (
    ("P1", "ltv_ceiling_improved", "max", "ltv"),
    ("P3", "desk_ltv_limit", "max", "ltv"),
    ("P4", "desk_dscr_min", "min", "dscr"),
    ("P5", "desk_debt_yield_min", "min", "debt_yield"),
)
_PERIOD_REASON = "unannualized sub-12-month NOI"


def _decimal(value) -> Decimal | None:
    if isinstance(value, Decimal):
        return value
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (DecimalException, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _index(rows_input) -> dict:
    if isinstance(rows_input, dict):
        return rows_input
    return {
        row["id"]: row for row in rows_input or []
        if isinstance(row, dict) and row.get("id") is not None
    }


def _number(index: dict, row_id: str) -> Decimal | None:
    row = index.get(row_id)
    if not isinstance(row, dict) or row.get("kind") == "note":
        return None
    return _decimal(row.get("value"))


def _note(row_id, text, refs, **fields):
    note = rows.note(row_id, text, refs)
    note.update(fields)
    return note


def _meets(measure: Decimal, limit: Decimal, direction: str) -> bool:
    if direction == "max":
        return measure <= limit + _TOL
    return measure >= limit - _TOL


def _sizing_reason(index: dict, mode: str, ids: dict) -> str | None:
    annualization = index.get(ids["annualization"])
    text = annualization.get("text") if isinstance(annualization, dict) else None
    if not isinstance(text, str) or not text.startswith("annual"):
        if isinstance(text, str) and text.startswith("period"):
            return _PERIOD_REASON
        return "annualization unclear"

    if mode != "property":
        balance = _number(index, ids["balance"])
        row = index.get(ids["balance"])
        if balance is None:
            text = row.get("text") if isinstance(row, dict) else None
            if isinstance(text, str) and text.startswith("not computed ("):
                return text[len("not computed ("):-1]
            return "whole-loan balance not usable"

    noi = _number(index, ids["noi"])
    if noi is None:
        return "NOI not computed"
    if noi <= 0:
        return "NOI not positive"

    valuation = _number(index, ids["valuation"])
    if valuation is None:
        return "valuation not computed"
    if valuation <= 0:
        return "valuation not positive"

    rate = _number(index, ids["rate"])
    if rate is None:
        return "current rate missing"
    if rate < 0 or rate > 1:
        return "rate is not a decimal fraction"
    return None


def _policy_checks(index: dict, policy: dict, ids: dict) -> list[dict]:
    balance = _number(index, ids["balance"])
    valuation = _number(index, ids["valuation"])
    noi = _number(index, ids["noi"])
    ds = _number(index, ids["ds"])
    dscr = _number(index, ids["dscr"])

    ltv = (balance / valuation
           if balance is not None and valuation not in (None, 0) else None)
    if dscr is None and noi is not None and ds not in (None, 0):
        dscr = noi / ds
    debt_yield = (noi / balance
                  if noi is not None and balance not in (None, 0) else None)
    measures = {"ltv": ltv, "dscr": dscr, "debt_yield": debt_yield}
    refs = {
        "ltv": [ids["balance"], ids["valuation"]],
        "dscr": [ids["noi"], ids["ds"]],
        "debt_yield": [ids["noi"], ids["balance"]],
    }

    result = []
    for line, key, direction, measure_key in _LIMITS:
        entry = policy[key]
        limit = _decimal(entry.get("value"))
        row_id = ids["prefix"] + "_" + line + "_check"
        measure = measures[measure_key]
        if limit is None or measure is None:
            result.append(_note(
                row_id, "not computed (figure missing)", refs[measure_key],
                policy_line=line, status="not computed", measure=None,
                limit=limit, ok=False,
            ))
            continue
        ok = _meets(measure, limit, direction)
        text = "{0}: {1} {2} {3} limit {4}".format(
            "met" if ok else "not met", rows.fmt_decimal(measure),
            "within" if ok else "outside", line, rows.fmt_decimal(limit),
        )
        result.append(_note(
            row_id, text, refs[measure_key], policy_line=line,
            status="met" if ok else "not met", measure=measure,
            limit=limit, ok=ok,
        ))
    return result


def structures(prefix: str, rows_input, policy: dict, mode: str) -> list[dict]:
    """Return the S1/S2 sizing rows and the P1/P3/P4/P5 checks."""
    with localcontext() as ctx:
        ctx.prec = 28
        return _build(prefix, rows_input, policy, mode)


def _build(prefix: str, rows_input, policy: dict, mode: str) -> list[dict]:
    index = _index(rows_input)
    ids = {
        "prefix": prefix,
        "noi": prefix + "_noi",
        "ds": prefix + "_ds",
        "dscr": prefix + "_dscr",
        "balance": prefix + "_balance",
        "valuation": prefix + "_valuation",
        "rate": prefix + "_rate",
        "annualization": prefix + "_annualization",
    }
    reason = _sizing_reason(index, mode, ids)
    current_rate = _number(index, ids["rate"])
    payment_constant = None

    result = []
    for structure in _STRUCTURES:
        terms = policy["structures"][structure]
        rate_add = _decimal(terms["rate_add"])
        amortization = _decimal(terms["amortization_years"])
        covenant = _decimal(terms["dscr_covenant"])
        rate_id = prefix + "_" + structure + "_rate"
        constant_id = prefix + "_" + structure + "_constant"

        if current_rate is None:
            result.append(_note(
                rate_id, "not computed (current rate missing)",
                [ids["rate"]], policy_line=structure,
            ))
            result.append(_note(
                constant_id, "not computed (current rate missing)",
                [ids["rate"]], policy_line=structure,
            ))
            sized = False
        elif current_rate < 0 or current_rate > 1 or rate_add is None:
            result.append(_note(
                rate_id, "rate is not a decimal fraction",
                [ids["rate"]], policy_line=structure,
            ))
            result.append(_note(
                constant_id, "rate is not a decimal fraction",
                [ids["rate"]], policy_line=structure,
            ))
            sized = False
        else:
            rate = current_rate + rate_add
            result.append(rows.derived(
                rate_id, rate, [ids["rate"]],
                "{0} + {1}".format(ids["rate"], rows.fmt_decimal(rate_add)),
                policy_line=structure,
            ))
            payment_constant = constant(rate, amortization)
            result.append(rows.derived(
                constant_id, payment_constant, [rate_id],
                "constant({0}, {1})".format(
                    rate_id, rows.fmt_decimal(amortization)),
                policy_line=structure,
            ))
            sized = reason is None

        amount_ids = [
            prefix + "_" + structure + "_" + suffix
            for suffix in ("amount_dscr", "amount_ltv", "amount_dy", "amount")
        ]
        binding_id = prefix + "_" + structure + "_binding"
        dscr_at_id = prefix + "_" + structure + "_dscr_at_amount"
        covenant_id = prefix + "_" + structure + "_covenant_ok"

        if not sized:
            text = "not sized ({0})".format(reason or "current rate missing")
            for row_id in amount_ids:
                result.append(_note(
                    row_id, text, [], policy_line=structure, reason=reason,
                ))
            result.append(_note(
                binding_id, text, [amount_ids[-1]],
                policy_line=structure, binding=None, reason=reason,
            ))
            result.append(_note(
                dscr_at_id, text, [amount_ids[-1]],
                policy_line=structure, reason=reason,
            ))
            result.append(_note(
                covenant_id, text, [dscr_at_id],
                policy_line=structure, status="not computed",
                ok=False, reason=reason,
            ))
            continue

        noi = _number(index, ids["noi"])
        valuation = _number(index, ids["valuation"])
        sizing_dscr = _decimal(policy["sizing"]["dscr"])
        sizing_ltv = _decimal(policy["sizing"]["ltv"])
        sizing_debt_yield = _decimal(policy["sizing"]["debt_yield"])
        amount_dscr = noi / (sizing_dscr * payment_constant)
        amount_ltv = sizing_ltv * valuation
        amount_dy = noi / sizing_debt_yield
        choices = (
            ("dscr", amount_dscr), ("ltv", amount_ltv),
            ("debt_yield", amount_dy),
        )
        binding, amount = min(choices, key=lambda item: item[1])
        dscr_at = noi / (amount * payment_constant)
        ok = dscr_at >= covenant - _TOL

        result.append(rows.derived(
            amount_ids[0], amount_dscr, [ids["noi"], constant_id],
            "{0} / ({1} * {2})".format(
                ids["noi"], rows.fmt_decimal(sizing_dscr), constant_id),
            policy_line=structure,
        ))
        result.append(rows.derived(
            amount_ids[1], amount_ltv, [ids["valuation"]],
            "{0} * {1}".format(
                rows.fmt_decimal(sizing_ltv), ids["valuation"]),
            policy_line=structure,
        ))
        result.append(rows.derived(
            amount_ids[2], amount_dy, [ids["noi"]],
            "{0} / {1}".format(ids["noi"], rows.fmt_decimal(sizing_debt_yield)),
            policy_line=structure,
        ))
        result.append(rows.derived(
            amount_ids[3], amount, amount_ids[:3],
            "min({0}, {1}, {2})".format(*amount_ids[:3]),
            policy_line=structure,
        ))
        result.append(_note(
            binding_id, binding, amount_ids[:3], policy_line=structure,
            binding=binding,
        ))
        result.append(rows.derived(
            dscr_at_id, dscr_at, [ids["noi"], amount_ids[3], constant_id],
            "{0} / ({1} * {2})".format(
                ids["noi"], amount_ids[3], constant_id),
            policy_line=structure,
        ))
        result.append(_note(
            covenant_id, "met" if ok else "not met", [dscr_at_id],
            policy_line=structure, status="met" if ok else "not met",
            ok=ok, measure=dscr_at, limit=covenant,
        ))

    result.extend(_policy_checks(index, policy, ids))
    return result
