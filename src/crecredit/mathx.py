"""s.5.3 mortgage constant, computed with Decimal at precision 28."""

from __future__ import annotations

from decimal import Decimal, localcontext


def _as_decimal(value) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def constant(rate: Decimal, years: Decimal) -> Decimal:
    """Monthly-payment mortgage constant: 12i / (1 - (1+i)^-n).

    ``i = rate / 12`` and ``n = 12 * years``.  At a zero rate the limit is
    ``1 / years`` (the 0/0 form of the closed-form expression).
    """
    r = _as_decimal(rate)
    n = _as_decimal(years)
    if n <= 0:
        raise ValueError("amortization years must be positive")
    with localcontext() as ctx:
        ctx.prec = 28
        if r == 0:
            return Decimal(1) / n
        monthly = r / Decimal(12)
        periods = Decimal(12) * n
        return Decimal(12) * monthly / (
            Decimal(1) - (Decimal(1) + monthly) ** (-periods)
        )
