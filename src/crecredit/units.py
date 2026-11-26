"""Units for every numeric calcs.csv row (s.4.4; one pinned table)."""

from __future__ import annotations

import re

_PREFIX = re.compile(r"^(?:L[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*_|prop_)")
_MONTH = re.compile(r"_M\d{6}$")

_UNIT_BY_SUFFIX = {
    "balance": "currency",
    "valuation": "currency",
    "valuation_uw": "currency",
    "noi": "currency",
    "noi_uw": "currency",
    "ds": "currency",
    "ds_period": "currency",
    "annual_revenue": "currency",
    "annual_debt_service": "currency",
    "amount": "currency",
    "amount_dscr": "currency",
    "amount_ltv": "currency",
    "amount_dy": "currency",
    "dscr": "x",
    "dscr_uw": "x",
    "_dscr": "x",
    "dscr_at_amount": "x",
    "ltv": "ratio",
    "_ltv": "ratio",
    "debt_yield": "ratio",
    "cap_rate": "ratio",
    "occupancy": "ratio",
    "occupancy_uw": "ratio",
    "breakeven_occupancy": "ratio",
    "noi_vs_uw": "ratio",
    "rate": "ratio",
    "S1_rate": "ratio",
    "S2_rate": "ratio",
    "constant": "ratio",
    "annualization_ratio": "ratio",
    "rule_line": "",
}

_MATCHES = sorted(_UNIT_BY_SUFFIX, key=len, reverse=True)


def calc_unit(row_id: str, currency: str) -> str:
    """Return the calcs.csv unit for a numeric row id.

    The id is matched after removing its ``L<a>_`` or ``prop_`` prefix and a
    trailing ``_M<YYYYMM>``; the longest listed suffix wins. An unmapped
    numeric row is an error, never a silent empty unit.
    """
    key = _MONTH.sub("", _PREFIX.sub("", str(row_id)))
    for suffix in _MATCHES:
        if key == suffix or key.endswith("_" + suffix) or (
            suffix.startswith("_") and key.endswith(suffix)
        ):
            unit = _UNIT_BY_SUFFIX[suffix]
            return currency if unit == "currency" else unit
    raise ValueError("unknown calcs row id: " + str(row_id))
