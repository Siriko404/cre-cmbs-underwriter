"""s.5.4 refinance sizing, structures and policy checks on Decimal rows."""

from __future__ import annotations

from decimal import Decimal, localcontext

from . import rows
from .cre_sensitivity import as_decimal, index_rows, row_number
from .mathx import constant

_TOL = Decimal("1e-9")
_STRUCTURES = ("S1", "S2")
_LIMITS = (
    ("P1", "ltv_ceiling_improved", "max", "ltv"),
    ("P3", "desk_ltv_limit", "max", "ltv"),
    ("P4", "desk_dscr_min", "min", "dscr"),
    ("P5", "desk_debt_yield_min", "min", "debt_yield"),
)
_PERIOD_REASON = "statement period under 6 months"
_STRUCTURE_IDS = (
    "rate", "constant", "amount_dscr", "amount_ltv", "amount_dy",
    "amount", "binding", "dscr_at_amount", "covenant_ok",
)


def _note(row_id, text, refs, **fields):
    note = rows.note(row_id, text, refs)
    note.update(fields)
    return note


def _meets(measure: Decimal, limit: Decimal, direction: str) -> bool:
    if direction == "max":
        return measure <= limit + _TOL
    return measure >= limit - _TOL


def binding_constraint(amount_dscr, amount_ltv, amount_dy) -> str:
    """Smallest amount wins; ties resolve dscr, then ltv, then debt yield."""
    choices = (
        ("dscr", amount_dscr), ("ltv", amount_ltv),
        ("debt_yield", amount_dy),
    )
    return min(choices, key=lambda item: item[1])[0]


def _sizing_reason(index: dict, mode: str, ids: dict) -> str | None:
    annualization = index.get(ids["annualization"])
    text = annualization.get("text") if isinstance(annualization, dict) else None
    if not isinstance(text, str) or not text.startswith("annual"):
        if isinstance(text, str) and text.startswith("period"):
            return _PERIOD_REASON
        if (isinstance(text, str)
                and text.startswith("not computed (")
                and text.endswith(")")):
            return text[len("not computed ("):-1]
        return "annualization unclear"

    if mode != "property":
        balance = row_number(index, ids["balance"])
        row = index.get(ids["balance"])
        if balance is None:
            text = row.get("text") if isinstance(row, dict) else None
            if isinstance(text, str) and text.startswith("not computed ("):
                return text[len("not computed ("):-1]
            return "whole-loan balance not usable"

    noi = row_number(index, ids["noi"])
    if noi is None:
        return "NOI not computed"
    if noi <= 0:
        return "NOI not positive"

    valuation = row_number(index, ids["valuation"])
    if valuation is None:
        return "valuation not computed"
    if valuation <= 0:
        return "valuation not positive"

    rate = row_number(index, ids["rate"])
    if rate is None:
        return "current rate missing"
    if rate < 0 or rate > 1:
        return "rate is not a decimal fraction"
    return None


def _policy_checks(index: dict, policy: dict, ids: dict) -> list[dict]:
    balance = row_number(index, ids["balance"])
    valuation = row_number(index, ids["valuation"])
    noi = row_number(index, ids["noi"])
    ds = row_number(index, ids["ds"])

    ltv = row_number(index, ids["ltv"])
    if (ltv is None and ids["ltv"] not in index
            and balance is not None and valuation not in (None, 0)):
        ltv = balance / valuation
    dscr = row_number(index, ids["dscr"])
    if (dscr is None and ids["dscr"] not in index
            and noi is not None and ds not in (None, 0)):
        dscr = noi / ds
    debt_yield = row_number(index, ids["debt_yield"])
    if (debt_yield is None and ids["debt_yield"] not in index
            and noi is not None and balance not in (None, 0)):
        debt_yield = noi / balance
    measures = {"ltv": ltv, "dscr": dscr, "debt_yield": debt_yield}

    result = []
    for line, key, direction, metric in _LIMITS:
        entry = policy[key]
        limit = as_decimal(entry.get("value"))
        row_id = ids["prefix"] + "_" + line + "_check"
        measure = measures[metric]
        if limit is None or measure is None:
            ok = None
            text = "not checked ({0} not computed)".format(metric)
        else:
            ok = _meets(measure, limit, direction)
            text = "pass" if ok else "fail"
        result.append(_note(
            row_id, text, [ids["prefix"] + "_" + metric],
            policy_line=line, ok=ok, measure=measure, limit=limit,
        ))
    return result


def structures(prefix: str, rows_input, policy: dict, mode: str) -> list[dict]:
    """Return the S1/S2 sizing rows and the P1/P3/P4/P5 checks."""
    with localcontext() as ctx:
        ctx.prec = 28
        return _build(prefix, rows_input, policy, mode)


def _build(prefix: str, rows_input, policy: dict, mode: str) -> list[dict]:
    index = index_rows(rows_input)
    ids = {
        "prefix": prefix,
        "noi": prefix + "_noi",
        "ds": prefix + "_ds",
        "dscr": prefix + "_dscr",
        "ltv": prefix + "_ltv",
        "debt_yield": prefix + "_debt_yield",
        "balance": prefix + "_balance",
        "valuation": prefix + "_valuation",
        "rate": prefix + "_rate",
        "annualization": prefix + "_annualization",
    }
    reason = _sizing_reason(index, mode, ids)
    current_rate = row_number(index, ids["rate"])
    payment_constant = None

    result = []
    if reason is not None:
        text = "not sized ({0})".format(reason)
        for structure in _STRUCTURES:
            for suffix in _STRUCTURE_IDS:
                result.append(_note(
                    prefix + "_" + structure + "_" + suffix, text, [],
                    policy_line=structure,
                ))
        result.extend(_policy_checks(index, policy, ids))
        return result
    for structure in _STRUCTURES:
        terms = policy["structures"][structure]
        rate_add = as_decimal(terms["rate_add"])
        amortization = as_decimal(terms["amortization_years"])
        covenant = as_decimal(terms["dscr_covenant"])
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
            if amortization is None or amortization <= 0:
                result.append(_note(
                    constant_id, "not computed (amortization years is zero)",
                    [rate_id], policy_line=structure,
                ))
                sized = False
                reason = "amortization years is zero"
            else:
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
                covenant_id, "fail", [dscr_at_id],
                policy_line=structure, ok=False, reason=reason,
            ))
            continue

        noi = row_number(index, ids["noi"])
        valuation = row_number(index, ids["valuation"])
        sizing_dscr = as_decimal(policy["sizing"]["dscr"])
        sizing_ltv = as_decimal(policy["sizing"]["ltv"])
        sizing_debt_yield = as_decimal(policy["sizing"]["debt_yield"])
        if (sizing_dscr is None or sizing_dscr <= 0
                or sizing_debt_yield is None or sizing_debt_yield <= 0
                or payment_constant is None or payment_constant <= 0):
            zero_reason = (
                "sizing DSCR is zero" if (sizing_dscr is None or sizing_dscr <= 0)
                else "sizing debt yield is zero" if (sizing_debt_yield is None or sizing_debt_yield <= 0)
                else "mortgage constant is zero"
            )
            text = "not computed ({0})".format(zero_reason)
            for row_id in amount_ids:
                result.append(_note(row_id, text, [], policy_line=structure, reason=zero_reason))
            result.append(_note(binding_id, text, [amount_ids[-1]], policy_line=structure, binding=None, reason=zero_reason))
            result.append(_note(dscr_at_id, text, [amount_ids[-1]], policy_line=structure, reason=zero_reason))
            result.append(_note(covenant_id, "fail", [dscr_at_id], policy_line=structure, ok=False, reason=zero_reason))
            continue
        amount_dscr = noi / (sizing_dscr * payment_constant)
        amount_ltv = sizing_ltv * valuation
        amount_dy = noi / sizing_debt_yield
        amounts = {
            "dscr": amount_dscr, "ltv": amount_ltv,
            "debt_yield": amount_dy,
        }
        binding = binding_constraint(amount_dscr, amount_ltv, amount_dy)
        amount = amounts[binding]
        if amount == 0:
            text = "not computed (sized amount is zero)"
            result.append(rows.derived(amount_ids[0], amount_dscr, [ids["noi"], constant_id], "{0} / ({1} * {2})".format(ids["noi"], rows.fmt_decimal(sizing_dscr), constant_id), policy_line=structure))
            result.append(rows.derived(amount_ids[1], amount_ltv, [ids["valuation"]], "{0} * {1}".format(rows.fmt_decimal(sizing_ltv), ids["valuation"]), policy_line=structure))
            result.append(rows.derived(amount_ids[2], amount_dy, [ids["noi"]], "{0} / {1}".format(ids["noi"], rows.fmt_decimal(sizing_debt_yield)), policy_line=structure))
            result.append(rows.derived(amount_ids[3], amount, amount_ids[:3], "min({0}, {1}, {2})".format(*amount_ids[:3]), policy_line=structure))
            result.append(_note(binding_id, binding, amount_ids[:3], policy_line=structure, binding=binding))
            result.append(_note(dscr_at_id, text, [ids["noi"], amount_ids[3], constant_id], policy_line=structure))
            result.append(_note(covenant_id, "fail", [dscr_at_id], policy_line=structure, ok=False))
            continue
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
            covenant_id, "pass" if ok else "fail", [dscr_at_id],
            policy_line=structure, ok=ok, measure=dscr_at, limit=covenant,
        ))

    result.extend(_policy_checks(index, policy, ids))
    return result
