"""s.5.3 sensitivity shocks (NOI, cap rate, refinance rate) on Decimal rows."""

from __future__ import annotations

from decimal import Decimal, DecimalException, localcontext

from . import rows
from .mathx import constant

_NOI_TAGS = ("noi_m10", "noi_m20")
_CAP_TAGS = ("cap_p50", "cap_p100")
_RATE_TAGS = ("rate_p100", "rate_p200")
_PERIOD_REASON = "not computed (statement period under 6 months)"
_UNCLEAR_REASON = "not computed (annualization unclear)"
_NOI_REASON = "not computed (NOI not positive)"
_DS_REASON = "not computed (debt service is zero or missing)"
_CAP_REASON = "not computed (cap rate not computed)"


def as_decimal(value) -> Decimal | None:
    if isinstance(value, Decimal):
        return value
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (DecimalException, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def index_rows(rows_input) -> dict:
    if isinstance(rows_input, dict):
        return rows_input
    return {
        row["id"]: row for row in rows_input or []
        if isinstance(row, dict) and row.get("id") is not None
    }


def row_number(index: dict, row_id: str) -> Decimal | None:
    row = index.get(row_id)
    if not isinstance(row, dict) or row.get("kind") == "note":
        return None
    return as_decimal(row.get("value"))


def _reason(row, fallback: str) -> str:
    if isinstance(row, dict):
        text = row.get("text")
        if isinstance(text, str) and text.startswith("not computed"):
            return text
    return "not computed ({0})".format(fallback)


def _annualization_reason(index: dict, row_id: str) -> str | None:
    row = index.get(row_id)
    text = row.get("text") if isinstance(row, dict) else None
    if isinstance(text, str):
        if text.startswith("annual"):
            return None
        if text.startswith("period"):
            return _PERIOD_REASON
        if text.startswith("not computed"):
            return text
    return _UNCLEAR_REASON


def _noi_dscr(index, prefix, tag, shock, noi_id, ds_id):
    row_id = prefix + "_" + tag + "_dscr"
    noi = row_number(index, noi_id)
    ds = row_number(index, ds_id)
    if noi is None or shock is None:
        return rows.note(
            row_id, _reason(index.get(noi_id), "NOI missing"), [noi_id],
        )
    if ds is None or ds <= 0:
        return rows.note(row_id, _DS_REASON, [noi_id, ds_id])
    shocked = noi * (Decimal(1) + shock)
    return rows.derived(
        row_id, shocked / ds, [noi_id, ds_id],
        "({0} * (1 + {1})) / {2}".format(noi_id, shock, ds_id),
    )


def _noi_ltv(index, prefix, tag, shock, balance_id, noi_id, cap_id):
    row_id = prefix + "_" + tag + "_ltv"
    cap = row_number(index, cap_id)
    if cap is None:
        return rows.note(row_id, _CAP_REASON, [noi_id, cap_id])
    if cap == 0:
        return rows.note(
            row_id, "not computed (cap rate is zero)", [noi_id, cap_id],
        )
    balance = row_number(index, balance_id)
    if balance is None:
        return rows.note(
            row_id, _reason(index.get(balance_id), "balance missing"),
            [balance_id],
        )
    noi = row_number(index, noi_id)
    if noi is None or shock is None:
        return rows.note(
            row_id, _reason(index.get(noi_id), "NOI missing"), [noi_id],
        )
    shocked = noi * (Decimal(1) + shock)
    if shocked == 0:
        reason = "NOI is zero" if noi == 0 else "shocked value is zero"
        return rows.note(
            row_id, "not computed ({0})".format(reason), [noi_id, cap_id],
        )
    value = balance / (shocked / cap)
    return rows.derived(
        row_id, value, [balance_id, noi_id, cap_id],
        "{0} / (({1} * (1 + {2})) / {3})".format(
            balance_id, noi_id, shock, cap_id),
    )


def _cap_ltv(index, prefix, tag, bp, balance_id, noi_id, cap_id):
    row_id = prefix + "_" + tag + "_ltv"
    cap = row_number(index, cap_id)
    if cap is None or bp is None:
        return rows.note(row_id, _CAP_REASON, [noi_id, cap_id])
    balance = row_number(index, balance_id)
    if balance is None:
        return rows.note(
            row_id, _reason(index.get(balance_id), "balance missing"),
            [balance_id],
        )
    noi = row_number(index, noi_id)
    if noi is None:
        return rows.note(
            row_id, _reason(index.get(noi_id), "NOI missing"), [noi_id],
        )
    if noi == 0:
        return rows.note(
            row_id, "not computed (NOI is zero)", [noi_id, cap_id],
        )
    if noi < 0:
        return rows.note(
            row_id, _NOI_REASON, [noi_id, cap_id],
        )
    shocked = cap + bp / Decimal(10000)
    if shocked == 0:
        return rows.note(
            row_id, "not computed (shocked cap rate is zero)",
            [noi_id, cap_id],
        )
    value = balance / (noi / shocked)
    return rows.derived(
        row_id, value, [balance_id, noi_id, cap_id],
        "{0} / ({1} / ({2} + {3} / 10000))".format(
            balance_id, noi_id, cap_id, bp),
    )


def _rate_dscr(index, prefix, tag, bp, years, rate_id, balance_id, noi_id):
    row_id = prefix + "_" + tag + "_dscr"
    refs = [noi_id, balance_id, rate_id]
    balance = row_number(index, balance_id)
    if balance is None:
        return rows.note(
            row_id, _reason(index.get(balance_id), "balance missing"),
            [balance_id],
        )
    noi = row_number(index, noi_id)
    if noi is None:
        return rows.note(
            row_id, _reason(index.get(noi_id), "NOI missing"), [noi_id],
        )
    rate = row_number(index, rate_id)
    if rate is None or bp is None:
        return rows.note(
            row_id, _reason(index.get(rate_id), "interest rate missing"),
            refs,
        )
    if rate < 0 or rate > 1:
        return rows.note(row_id, "rate is not a decimal fraction", refs)
    if balance == 0:
        return rows.note(
            row_id, "not computed (balance is zero)", [noi_id, balance_id],
        )
    if years is None or years <= 0:
        return rows.note(
            row_id, "not computed (amortization years is zero)", refs,
        )
    payment_constant = constant(rate + bp / Decimal(10000), years)
    if payment_constant == 0:
        return rows.note(
            row_id, "not computed (shocked rate is zero)", refs,
        )
    value = noi / (balance * payment_constant)
    return rows.derived(
        row_id, value, refs,
        "{0} / ({1} * constant({2} + {3} / 10000, {4}))".format(
            noi_id, balance_id, rate_id, bp, years),
    )


def _valuation_ltv(index, prefix, tag, balance_id, valuation_id):
    row_id = prefix + "_" + tag + "_ltv"
    balance = row_number(index, balance_id)
    if balance is None:
        return rows.note(
            row_id, _reason(index.get(balance_id), "balance missing"),
            [balance_id],
        )
    valuation = row_number(index, valuation_id)
    if valuation is None:
        return rows.note(
            row_id, _reason(index.get(valuation_id), "valuation missing"),
            [balance_id, valuation_id],
        )
    if valuation == 0:
        return rows.note(
            row_id, "not computed (valuation is zero)",
            [balance_id, valuation_id],
        )
    return rows.derived(
        row_id, balance / valuation, [balance_id, valuation_id],
        "{0} / {1}".format(balance_id, valuation_id),
    )


def sensitivity(prefix: str, rows_input, policy: dict) -> list[dict]:
    """Return the NOI, cap-rate and rate shock rows for one prefix."""
    index = index_rows(rows_input)
    annualization_id = prefix + "_annualization"
    reason = _annualization_reason(index, annualization_id)
    if reason is not None:
        refs = [annualization_id] if annualization_id in index else []
        balance_id = prefix + "_balance"
        valuation_id = prefix + "_valuation"
        result = []
        for tag in _NOI_TAGS + _CAP_TAGS:
            result.append(rows.note(prefix + "_" + tag + "_dscr", reason, refs))
            result.append(rows.note(prefix + "_" + tag + "_ltv", reason, refs))
        for tag in _RATE_TAGS:
            result.append(rows.note(prefix + "_" + tag + "_dscr", reason, refs))
            result.append(_valuation_ltv(index, prefix, tag, balance_id, valuation_id))
        return result

    noi_id = prefix + "_noi"

    sens = policy["sensitivity"]
    noi_shocks = [as_decimal(shock) for shock in sens["noi"]]
    cap_shocks = [as_decimal(shock) for shock in sens["cap_rate_bp"]]
    rate_shocks = [as_decimal(shock) for shock in sens["rate_bp"]]
    years = as_decimal(sens["refinance_amortization_years"])

    ds_id = prefix + "_ds"
    dscr_id = prefix + "_dscr"
    balance_id = prefix + "_balance"
    valuation_id = prefix + "_valuation"
    cap_id = prefix + "_cap_rate"
    rate_id = prefix + "_rate"

    with localcontext() as ctx:
        ctx.prec = 28
        result = []
        for tag, shock in zip(_NOI_TAGS, noi_shocks):
            result.append(_noi_dscr(
                index, prefix, tag, shock, noi_id, ds_id,
            ))
            result.append(_noi_ltv(
                index, prefix, tag, shock, balance_id, noi_id, cap_id,
            ))
        for tag, bp in zip(_CAP_TAGS, cap_shocks):
            dscr = row_number(index, dscr_id)
            dscr_row_id = prefix + "_" + tag + "_dscr"
            if dscr is None:
                result.append(rows.note(
                    dscr_row_id, _reason(index.get(dscr_id), "DSCR missing"),
                    [dscr_id],
                ))
            else:
                result.append(rows.derived(
                    dscr_row_id, dscr, [dscr_id], dscr_id,
                ))
            result.append(_cap_ltv(
                index, prefix, tag, bp, balance_id, noi_id, cap_id,
            ))
        for tag, bp in zip(_RATE_TAGS, rate_shocks):
            result.append(_rate_dscr(
                index, prefix, tag, bp, years, rate_id, balance_id, noi_id,
            ))
            result.append(_valuation_ltv(
                index, prefix, tag, balance_id, valuation_id,
            ))
    return result
