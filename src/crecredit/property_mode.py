"""Property-mode answers: validation, data rows, base rows, echo table, CMHC gate."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from . import rows

KEYS = [
    "property_name",
    "city",
    "country",
    "property_type",
    "size",
    "size_unit",
    "annual_gross_rent",
    "annual_other_income",
    "annual_operating_expenses",
    "occupancy",
    "value",
    "value_date",
    "loan_amount",
    "rate",
    "amortization_years",
    "maturity_date",
    "interest_only",
    "currency",
]

QUESTIONS = [
    ("property_name", "What is the property name?"),
    ("city", "What city is the property in?"),
    ("country", "What country is the property in?"),
    ("property_type", "What is the property type? (office, retail, industrial, multifamily, hotel, self storage, mixed use, other)"),
    ("size", "What is the property size (units or sqft)?"),
    ("size_unit", "Size unit (units or sqft)?"),
    ("annual_gross_rent", "Annual gross rent?"),
    ("annual_other_income", "Annual other income (or 0 / none)?"),
    ("annual_operating_expenses", "Annual operating expenses?"),
    ("occupancy", "Occupancy (decimal, e.g. 0.95)?"),
    ("value", "Property value?"),
    ("value_date", "Value date (YYYY-MM-DD)?"),
    ("loan_amount", "Loan amount?"),
    ("rate", "Interest rate (decimal, e.g. 0.055)?"),
    ("amortization_years", "Amortization years?"),
    ("maturity_date", "Maturity date (YYYY-MM-DD)?"),
    ("interest_only", "Interest only? (true/false)"),
    ("currency", "Currency (3-letter ISO code)?"),
]

_REQUIRED = {"city", "country", "property_type", "currency"}
_NUMBER_KEYS = {
    "size", "annual_gross_rent", "annual_other_income", "annual_operating_expenses",
    "occupancy", "value", "loan_amount", "rate", "amortization_years",
}
_STRING_KEYS = {
    "property_name", "city", "country", "property_type", "size_unit",
    "value_date", "maturity_date", "currency",
}
_BOOLEAN_KEYS = {"interest_only"}
_DATE_KEYS = {"value_date", "maturity_date"}
_RANGE = {
    "occupancy": "0.0 to 1.0",
    "rate": "0.0 to 0.25",
    "amortization_years": "> 0 and <= 40",
    "annual_gross_rent": ">= 0",
    "annual_other_income": ">= 0",
    "annual_operating_expenses": ">= 0",
    "size": "> 0",
    "value": "> 0",
    "loan_amount": "> 0",
}
_PROPERTY_ORDER = [
    "office", "retail", "industrial", "multifamily", "hotel",
    "self storage", "mixed use", "other",
]
_PROPERTY_TYPES = set(_PROPERTY_ORDER)
_SIZE_UNITS = {"units", "sqft"}
_MONEY_KEYS = {
    "annual_gross_rent", "annual_other_income", "annual_operating_expenses",
    "value", "loan_amount",
}


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _to_decimal(v):
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _fmt_val(v):
    return str(v)


def validate(answers, as_of):
    errors = []
    warnings = []
    if not isinstance(answers, dict):
        return errors, warnings

    # unknown keys
    unknown = [k for k in answers.keys() if k not in KEYS]

    # iterate known keys in KEYS order for required/type/range
    for key in KEYS:
        if key not in answers:
            val = None
        else:
            val = answers.get(key)

        # required
        required = key in _REQUIRED
        if key == "size_unit":
            size_val = answers.get("size") if isinstance(answers, dict) else None
            if size_val is not None:
                required = True
        if required and val is None:
            errors.append("Missing required answer: {0}.".format(key))
            continue
        if val is None:
            # optional null ok
            pass
        else:
            # type check
            if key in _NUMBER_KEYS:
                if not _is_number(val):
                    errors.append("Invalid answer: {0} = {1} (expected number).".format(key, _fmt_val(val)))
                    continue
            elif key in _BOOLEAN_KEYS:
                if not isinstance(val, bool):
                    errors.append("Invalid answer: {0} = {1} (expected boolean).".format(key, _fmt_val(val)))
                    continue
            elif key in _STRING_KEYS:
                if not isinstance(val, str):
                    errors.append("Invalid answer: {0} = {1} (expected string).".format(key, _fmt_val(val)))
                    continue

            # range / enum / date checks (only if type ok)
            if key in _DATE_KEYS and val is not None:
                if not isinstance(val, str):
                    pass
                else:
                    try:
                        datetime.strptime(val, "%Y-%m-%d").date()
                    except ValueError:
                        errors.append("Invalid answer: {0} = {1} (allowed: YYYY-MM-DD date).".format(key, _fmt_val(val)))
                        continue
            if key == "property_type" and val is not None and isinstance(val, str):
                if val not in _PROPERTY_TYPES:
                    errors.append("Invalid answer: {0} = {1} (allowed: {2}).".format(
                        key, _fmt_val(val), ", ".join(_PROPERTY_ORDER))
                    )
                    continue
            if key == "size_unit" and val is not None and isinstance(val, str):
                if val not in _SIZE_UNITS:
                    errors.append("Invalid answer: {0} = {1} (allowed: {2}).".format(
                        key, _fmt_val(val), ", ".join(sorted(_SIZE_UNITS))))
                    continue
            if key == "currency" and val is not None and isinstance(val, str):
                if len(val) != 3:
                    errors.append("Invalid answer: {0} = {1} (allowed: 3-letter ISO 4217 code).".format(key, _fmt_val(val)))
                    continue
            if key in _RANGE and val is not None and _is_number(val):
                rng = _RANGE[key]
                num = _to_decimal(val)
                ok = True
                if rng == "0.0 to 1.0":
                    ok = num is not None and Decimal("0.0") <= num <= Decimal("1.0")
                elif rng == "0.0 to 0.25":
                    ok = num is not None and Decimal("0.0") <= num <= Decimal("0.25")
                elif rng == "> 0 and <= 40":
                    ok = num is not None and num > 0 and num <= 40
                elif rng == ">= 0":
                    ok = num is not None and num >= 0
                elif rng == "> 0":
                    ok = num is not None and num > 0
                if not ok:
                    errors.append("Invalid answer: {0} = {1} (allowed: {2}).".format(key, _fmt_val(val), rng))
                    continue
            # string length checks
            if key == "property_name" and val is not None and isinstance(val, str):
                if val == "" or len(val) > 120:
                    errors.append("Invalid answer: {0} = {1} (allowed: <= 120 characters).".format(key, _fmt_val(val)))
                    continue
            if key == "city" and val is not None and isinstance(val, str):
                if val == "" or len(val) > 80:
                    errors.append("Invalid answer: {0} = {1} (allowed: <= 80 characters).".format(key, _fmt_val(val)))
                    continue

    for key in unknown:
        errors.append("Unknown answer key: {0}.".format(key))

    # warnings (contradictions)
    if isinstance(answers, dict):
        gross = answers.get("annual_gross_rent")
        other = answers.get("annual_other_income")
        expenses = answers.get("annual_operating_expenses")
        revenue = None
        revenue_known = False
        if _is_number(gross):
            # Q5: other income null -> revenue not computed (no numeric revenue)
            if other is None:
                revenue = None
                revenue_known = False
            elif _is_number(other):
                revenue = _to_decimal(gross) + _to_decimal(other)
                revenue_known = True
            else:
                revenue = None
                revenue_known = False
        if revenue_known and _is_number(expenses):
            if _to_decimal(expenses) >= revenue:
                warnings.append("Warning: annual_operating_expenses ({0}) >= annual_revenue ({1}); NOI is zero or negative.".format(
                    _fmt_val(expenses), _fmt_val(gross + (other if _is_number(other) else 0))
                ))
        loan_amount = answers.get("loan_amount")
        value = answers.get("value")
        if _is_number(loan_amount) and _is_number(value):
            if _to_decimal(loan_amount) > _to_decimal(value):
                warnings.append("Warning: loan_amount ({0}) exceeds value ({1}); LTV is above 100%.".format(
                    _fmt_val(loan_amount), _fmt_val(value)))
        io = answers.get("interest_only")
        amort = answers.get("amortization_years")
        if io is False and amort is None:
            warnings.append("Warning: interest_only is false and amortization_years is missing; debt service not computed.")
        maturity = answers.get("maturity_date")
        if isinstance(maturity, str):
            try:
                mdate = datetime.strptime(maturity, "%Y-%m-%d").date()
                if mdate <= as_of:
                    warnings.append("Warning: maturity_date ({0}) is on or before as-of date ({1}).".format(
                        maturity, as_of.isoformat() if hasattr(as_of, "isoformat") else str(as_of)))
            except ValueError:
                pass

    return errors, warnings


def data_rows(answers, as_of):
    result = []
    if not isinstance(answers, dict):
        answers = {}
    for key in KEYS:
        val = answers.get(key) if key in answers else None
        if _is_number(val):
            value = Decimal(str(val))
            quote = ""
        elif isinstance(val, bool):
            value = ""
            quote = "true" if val else "false"
        elif isinstance(val, str):
            value = ""
            quote = val
        else:
            value = ""
            quote = ""
        if key in _MONEY_KEYS:
            unit = str(answers.get("currency") or "")
        elif key in ("occupancy", "rate"):
            unit = "ratio"
        elif key == "amortization_years":
            unit = "years"
        elif key == "size":
            unit = str(answers.get("size_unit") or "")
        else:
            unit = ""
        result.append(rows.data_row(
            "prop_" + key, value, unit, "user", "user-stated",
            "interview:" + key, quote, as_of,
        ))
    return result


def _dec_or_none(v):
    if _is_number(v):
        return Decimal(str(v))
    return None


def base_rows(answers):
    if not isinstance(answers, dict):
        answers = {}
    result = []

    gross = answers.get("annual_gross_rent")
    other = answers.get("annual_other_income")
    expenses = answers.get("annual_operating_expenses")
    loan_amount = answers.get("loan_amount")
    value = answers.get("value")
    rate = answers.get("rate")
    amort = answers.get("amortization_years")
    io = answers.get("interest_only")

    # annual_revenue
    revenue = None
    revenue_note = None
    if not _is_number(gross):
        revenue_note = "not computed (gross rent missing)"
    elif other is None:
        revenue_note = "not computed (other income unknown)"
    else:
        other_num = other if _is_number(other) else 0
        revenue = _to_decimal(gross) + _to_decimal(other_num)

    if revenue is None:
        result.append(rows.note("prop_annual_revenue", revenue_note or "not computed (revenue missing)", [], "", ""))
    else:
        result.append(rows.derived(
            "prop_annual_revenue", revenue,
            ["prop_annual_gross_rent", "prop_annual_other_income"],
            "prop_annual_gross_rent + prop_annual_other_income", "", "",
        ))

    # noi
    noi = None
    if revenue is None:
        result.append(rows.note("prop_noi", revenue_note or "not computed (revenue missing)", ["prop_annual_revenue"], "", ""))
    elif not _is_number(expenses):
        result.append(rows.note("prop_noi", "not computed (expenses missing)", ["prop_annual_revenue"], "", ""))
    else:
        noi = revenue - _to_decimal(expenses)
        result.append(rows.derived(
            "prop_noi", noi, ["prop_annual_revenue", "prop_annual_operating_expenses"],
            "prop_annual_revenue - prop_annual_operating_expenses", "", "",
        ))

    # annual_debt_service
    ds = None
    if not _is_number(loan_amount):
        result.append(rows.note("prop_ds", "not computed (loan amount missing)", [], "", ""))
    elif io is True:
        if not _is_number(rate):
            result.append(rows.note("prop_ds", "not computed (rate missing)", [], "", ""))
        else:
            ds = _to_decimal(loan_amount) * _to_decimal(rate)
            result.append(rows.derived(
                "prop_ds", ds,
                ["prop_loan_amount", "prop_rate"], "prop_loan_amount * prop_rate", "", "",
            ))
    elif io is False:
        if amort is None:
            result.append(rows.note("prop_ds", "not computed (amortization missing)", [], "", ""))
        elif not _is_number(rate):
            result.append(rows.note("prop_ds", "not computed (rate missing)", [], "", ""))
        else:
            from . import mathx
            const = mathx.constant(_to_decimal(rate), _to_decimal(amort))
            ds = _to_decimal(loan_amount) * const
            result.append(rows.derived(
                "prop_ds", ds,
                ["prop_loan_amount", "prop_rate", "prop_amortization_years"],
                "prop_loan_amount * constant(prop_rate, prop_amortization_years)", "", "",
            ))
    else:
        result.append(rows.note("prop_ds", "not computed (interest_only missing)", [], "", ""))

    # dscr
    if noi is None:
        result.append(rows.note("prop_dscr", "not computed (NOI missing)", ["prop_noi"], "", ""))
    elif ds is None:
        result.append(rows.note("prop_dscr", "not computed (debt service is zero or missing)", ["prop_noi", "prop_ds"], "", ""))
    else:
        if ds == 0:
            result.append(rows.note("prop_dscr", "not computed (debt service is zero or missing)", ["prop_noi", "prop_ds"], "", ""))
        else:
            dscr = noi / ds
            result.append(rows.derived(
                "prop_dscr", dscr, ["prop_noi", "prop_ds"],
                "prop_noi / prop_ds", "", "",
            ))

    # balance
    if _is_number(loan_amount):
        result.append(rows.derived(
            "prop_balance", _to_decimal(loan_amount), ["prop_loan_amount"],
            "prop_loan_amount", "", "",
        ))
    else:
        result.append(rows.note("prop_balance", "not computed (loan amount missing)", [], "", ""))

    # valuation
    if _is_number(value):
        result.append(rows.derived(
            "prop_valuation", _to_decimal(value), ["prop_value"], "prop_value", "", "",
        ))
    else:
        result.append(rows.note("prop_valuation", "not computed (value missing)", [], "", ""))

    # annualization
    result.append(rows.note("prop_annualization", "annual (user-stated annual inputs)", [], "", ""))

    return result


def echo_table(answers):
    if not isinstance(answers, dict):
        answers = {}
    lines = []
    for key in KEYS:
        val = answers.get(key) if key in answers else None
        lines.append("{0}: {1}".format(
            key, "(not provided)" if val is None else val
        ))
    return "\n".join(lines)


def cmhc_applies(answers, covered: set[str]) -> bool:
    if not isinstance(answers, dict):
        return False
    country = str(answers.get("country") or "").strip().casefold()
    if country in ("ca", "canada"):
        country = "canada"
    if country != "canada":
        return False
    if answers.get("property_type") != "multifamily":
        return False
    city = answers.get("city")
    if not isinstance(city, str):
        return False
    return city.casefold() in {str(name).casefold() for name in covered}
