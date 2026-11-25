"""Property-mode Markdown renderer (s.4.4)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from . import handoff

_INPUTS = (
    ("property_name", "Property name", None),
    ("city", "City", None),
    ("country", "Country", None),
    ("property_type", "Property type", None),
    ("size", "Size", "size"),
    ("size_unit", "Size unit", None),
    ("annual_gross_rent", "Annual gross rent", "money"),
    ("annual_other_income", "Annual other income", "money"),
    ("annual_operating_expenses", "Annual operating expenses", "money"),
    ("occupancy", "Occupancy", "pct"),
    ("value", "Value", "money"),
    ("value_date", "Value date", None),
    ("loan_amount", "Loan amount", "money"),
    ("rate", "Interest rate", "pct2"),
    ("amortization_years", "Amortization years", "count"),
    ("maturity_date", "Maturity date", None),
    ("interest_only", "Interest only", None),
    ("currency", "Currency", None),
)
_NON_US_NOTE = (
    "Note: 85% LTV ceiling (12 CFR 34 Subpart D App. A, unverified until R0-2) "
    "is a US supervisory reference applied here as a desk limit, not a {0} "
    "regulatory rule."
)


def _index(data_rows, calcs_rows):
    result = {}
    for row in list(data_rows) + list(calcs_rows):
        if isinstance(row.get("id"), str):
            result[row["id"]] = row
    return result


def _number(row):
    if not isinstance(row, dict):
        return None
    value = row.get("value")
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _clean(text):
    return " ".join(str(text).replace("|", "/").splitlines())


def _figure(index, row_id, style, currency="CAD"):
    row = index.get(row_id)
    number = _number(row)
    if number is None:
        text = _clean((row or {}).get("note") or (row or {}).get("quote") or "not reported")
        return handoff.cite(text, row_id) if row else text
    printed = handoff.fmt(style, number, currency) if style == "money" else handoff.fmt(style, number)
    return handoff.cite(printed, row_id)


def _input(index, key, style):
    row_id = "prop_" + key
    row = index.get(row_id)
    if row is None:
        return handoff.user("not provided", row_id)
    number = _number(row)
    if number is not None and style is not None:
        if style == "money":
            printed = handoff.fmt(style, number, str(row.get("unit") or "currency"))
        elif style == "size":
            printed = handoff.fmt("count", number)
        else:
            printed = handoff.fmt(style, number)
        if style == "size":
            printed += " " + str(row.get("unit") or "")
        elif style == "count":
            printed += " years"
    else:
        printed = _clean(row.get("quote") or "not provided")
    return handoff.user(printed, row_id)


def _text(index, row_id):
    row = index.get(row_id)
    if row is None:
        return "not reported"
    return handoff.cite(_clean(row.get("note") or row.get("quote") or "not reported"), row_id)


def _source(index, row_id):
    row = index.get(row_id)
    if row is None:
        return "not reported"
    return handoff.cite(_clean(row.get("locator") or row.get("source") or "not reported"), row_id)


def _status(index, row_id):
    row = index.get(row_id)
    if row is None:
        return "not reported"
    return handoff.cite(_clean(row.get("note") or row.get("quote") or "not reported"), row_id)


def _table(headers, body):
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in body)
    return lines


def _metric_table(index):
    metrics = (
        ("Annual revenue", "prop_annual_revenue", "money"),
        ("NOI", "prop_noi", "money"),
        ("Annual debt service", "prop_ds", "money"),
        ("DSCR", "prop_dscr", "x"),
        ("Balance", "prop_balance", "money"),
        ("Valuation", "prop_valuation", "money"),
        ("LTV", "prop_ltv", "pct"),
        ("Valuation date", "prop_ltv_date", None),
        ("Debt yield", "prop_debt_yield", "pct2"),
        ("Cap rate", "prop_cap_rate", "pct2"),
        ("Break-even occupancy", "prop_breakeven_occupancy", "pct"),
    )
    currency = str((index.get("prop_currency") or {}).get("quote") or "currency")
    return _table(
        ["Metric", "Value"],
        [[label, _text(index, row_id) if style is None else _figure(index, row_id, style, currency)]
         for label, row_id, style in metrics],
    )


def _sensitivity_table(index):
    shocks = (
        ("NOI -10%", "noi_m10"),
        ("NOI -20%", "noi_m20"),
        ("Cap rate +50 bp", "cap_p50"),
        ("Cap rate +100 bp", "cap_p100"),
        ("Rate +100 bp", "rate_p100"),
        ("Rate +200 bp", "rate_p200"),
    )
    return _table(
        ["Shock", "DSCR", "LTV"],
        [[label, _figure(index, "prop_" + tag + "_dscr", "x"),
          _figure(index, "prop_" + tag + "_ltv", "pct")]
         for label, tag in shocks],
    )


def _structure_table(index, currency):
    specifications = (
        ("Rate", lambda s: _figure(index, "prop_" + s + "_rate", "pct2")),
        ("Mortgage constant", lambda s: _figure(index, "prop_" + s + "_constant", "pct2")),
        ("Amortization (years)", lambda s: _figure(index, "policy_structures_" + s + "_amortization_years", "count")),
        ("Term (years)", lambda s: _figure(index, "policy_structures_" + s + "_term_years", "count")),
        ("Reserve (months)", lambda s: _figure(index, "policy_structures_" + s + "_reserve_months", "count")),
        ("Sizing DSCR", lambda s: _figure(index, "policy_sizing_dscr", "x")),
        ("Sized amount", lambda s: _figure(index, "prop_" + s + "_amount", "money", currency)),
        ("Binding constraint", lambda s: _status(index, "prop_" + s + "_binding")),
        ("DSCR at amount", lambda s: _figure(index, "prop_" + s + "_dscr_at_amount", "x")),
        ("Covenant", lambda s: _status(index, "prop_" + s + "_covenant_ok")),
    )
    return _table(
        ["Constraint", "S1", "S2"],
        [[label, render("S1"), render("S2")] for label, render in specifications],
    )


def _latest_flag(index, number):
    prefix = "prop_F{0}_M".format(number)
    ids = [row_id for row_id in index if str(row_id).startswith(prefix)]
    return max(ids) if ids else prefix + "000000"


def _policy_table(index):
    checks = (
        ("P1", "US supervisory LTV ceiling", "prop_ltv", "pct", "policy_ltv_ceiling_improved"),
        ("P3", "Desk LTV limit", "prop_ltv", "pct", "policy_desk_ltv_limit"),
        ("P4", "Desk DSCR minimum", "prop_dscr", "x", "policy_desk_dscr_min"),
        ("P5", "Desk debt-yield minimum", "prop_debt_yield", "pct2", "policy_desk_debt_yield_min"),
    )
    return _table(
        ["Policy check", "Current", "Limit", "Result"],
        [[
            "{0} {1}".format(line, label),
            _figure(index, metric, style),
            _figure(index, limit_id, style),
            _status(index, "prop_" + line + "_check"),
        ] for line, label, metric, style, limit_id in checks],
    )


def _country(index):
    raw = str((index.get("prop_country") or {}).get("quote") or "").strip().casefold()
    if raw in ("ca", "canada"):
        return "Canada"
    if raw in ("us", "usa", "united states", "united states of america"):
        return "US"
    return str((index.get("prop_country") or {}).get("quote") or "").strip() or "unknown"


def _market_context(index, request):
    summary = request.get("_cmhc_summary")
    if summary:
        period = str(summary.get("latest_period") or "")
        return [
            "CMHC Rental Market Survey summary for {0} (synthetic data when the source is a test fixture).".format(period),
            *_table(
                ["Metric", "Value", "Source"],
                [
                    ["1 Bedroom average rent", _figure(index, summary["one_bed_rent"], "money", "CAD"),
                     _source(index, summary["one_bed_rent"])],
                    ["2 Bedroom average rent", _figure(index, summary["two_bed_rent"], "money", "CAD"),
                     _source(index, summary["two_bed_rent"])],
                    ["Total vacancy", _figure(index, summary["total_vacancy"], "pct"),
                     _source(index, summary["total_vacancy"])],
                ],
            ),
        ]
    country = _country(index)
    property_type = str((index.get("prop_property_type") or {}).get("quote") or "")
    city = str((index.get("prop_city") or {}).get("quote") or request.get("city") or "")
    if country == "Canada" and property_type != "multifamily":
        return [
            "CMHC Rental Market Survey covers rental apartments and row houses with "
            "3+ units only; no market data attached for {0}.".format(property_type)
        ]
    return [
        "CMHC data not attached: city '{0}' is not in the CMHC Rental Market Survey index.".format(city)
    ]


def _limits(index, request):
    items = []
    for row_id, row in index.items():
        if row.get("policy_line") == "fallback":
            items.append("- {0}: {1}".format(row_id, _clean(row.get("note") or row.get("text") or "")))
    for item in request.get("_set_aside") or []:
        items.append("- Set aside {0}: {1}".format(item.get("id", ""), _clean(item.get("reason", ""))))
    for key, _, _ in _INPUTS:
        row = index.get("prop_" + key)
        if row is None or _number(row) is None and not str(row.get("quote") or "").strip():
            if key == "annual_other_income":
                items.append(
                    "- annual_other_income not provided: annual revenue, NOI and "
                    "dependent figures not computed."
                )
            else:
                items.append("- {0} not provided.".format(key))
    country = _country(index)
    currency = str((index.get("prop_currency") or {}).get("quote") or "")
    if country != "US" or currency != "USD":
        items.append(
            _NON_US_NOTE.format(country) + " [policy_ltv_ceiling_improved]"
        )
    return items or ["- None."]


def render(data_rows: list[dict], calcs_rows: list[dict], request: dict) -> str:
    index = _index(data_rows, calcs_rows)
    currency = str((index.get("prop_currency") or {}).get("quote") or "currency")
    lines = [
        "# Property Credit Review",
        "",
        "All property and loan inputs are user-stated.",
        "",
        "Property: {0}; city: {1}; country: {2}; type: {3}; currency: {4}; as-of {5}".format(
            _input(index, "property_name", None),
            _input(index, "city", None),
            _input(index, "country", None),
            _input(index, "property_type", None),
            _input(index, "currency", None),
            request.get("as_of") or "not reported",
        ),
        "",
        "## Property & Loan Inputs",
    ]
    lines.extend(_table(
        ["Input", "User-stated value"],
        [[label, _input(index, key, style)] for key, label, style in _INPUTS],
    ))
    lines.extend(["", "## Computed Operating & Credit Measures"])
    lines.extend(_metric_table(index))
    lines.extend(["", "## Sensitivities"])
    lines.extend(_sensitivity_table(index))
    lines.extend(["", "## Refinance Sizing"])
    lines.extend(_structure_table(index, currency))
    lines.extend(["", "## Market Context"])
    lines.extend(_market_context(index, request))
    lines.extend(["", "## Policy Check & Verdict"])
    lines.extend(_table(
        ["Flag", "Status"],
        [
            ["F1 DSCR below floor", _status(index, _latest_flag(index, 1))],
            ["F4 Maturity near", _status(index, _latest_flag(index, 4))],
        ],
    ))
    lines.extend(_policy_table(index))
    outcome = _status(index, "prop_outcome")
    rule_number = _number(index.get("prop_rule_line"))
    lines.append("")
    lines.append("Verdict: {0} (rule line {1})".format(
        outcome, int(rule_number) if rule_number is not None else "not reported"
    ))
    lines.extend(["", "## Limits"])
    lines.extend(_limits(index, request))
    return "\n".join(lines) + "\n"
