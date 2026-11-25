"""Loan-mode Markdown renderer (s.4.4)."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from . import abs as abs_mod
from . import handoff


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


def _figure(index, row_id, style, currency="USD"):
    row = index.get(row_id)
    number = _number(row)
    if number is None:
        text = _clean((row or {}).get("note") or (row or {}).get("quote") or "not reported")
        return handoff.cite(text, row_id) if row else text
    if style == "money":
        printed = handoff.fmt(style, number, currency)
    else:
        printed = handoff.fmt(style, number)
    return handoff.cite(printed, row_id)


def _text(index, row_id):
    row = index.get(row_id)
    if row is None:
        return "not reported"
    text = (row or {}).get("quote") or (row or {}).get("note") or "not reported"
    return handoff.cite(_clean(text), row_id)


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


def _first_property(index, prefix, element):
    matches = []
    for row_id in index:
        match = re.fullmatch(re.escape(prefix) + r"_P(\d+)_" + re.escape(element), row_id)
        if match:
            matches.append((int(match.group(1)), row_id))
    return min(matches)[1] if matches else None


def _metric_table(index, prefix):
    metrics = (
        ("NOI", prefix + "_noi", "money"),
        ("Debt service", prefix + "_ds", "money"),
        ("DSCR", prefix + "_dscr", "x"),
        ("Underwritten DSCR", prefix + "_dscr_uw", "x"),
        ("Occupancy", prefix + "_occupancy", "pct"),
        ("Underwritten occupancy", prefix + "_occupancy_uw", "pct"),
        ("Balance", prefix + "_balance", "money"),
        ("Valuation", prefix + "_valuation", "money"),
        ("LTV", prefix + "_ltv", "pct"),
        ("Valuation date", prefix + "_ltv_date", None),
        ("Debt yield", prefix + "_debt_yield", "pct2"),
        ("Cap rate", prefix + "_cap_rate", "pct2"),
        ("Break-even occupancy", prefix + "_breakeven_occupancy", "pct"),
        ("NOI vs underwritten", prefix + "_noi_vs_uw", "pct"),
    )
    return _table(
        ["Metric", "Value"],
        [[label, _text(index, row_id) if style is None else _figure(index, row_id, style)]
         for label, row_id, style in metrics],
    )


def _sensitivity_table(index, prefix):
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
        [[label, _figure(index, prefix + "_" + tag + "_dscr", "x"),
          _figure(index, prefix + "_" + tag + "_ltv", "pct")]
         for label, tag in shocks],
    )


def _structure_table(index, prefix):
    rows_out = []
    specifications = (
        ("Rate", lambda s: _figure(index, prefix + "_" + s + "_rate", "pct2")),
        ("Mortgage constant", lambda s: _figure(index, prefix + "_" + s + "_constant", "pct2")),
        ("Amortization (years)", lambda s: _figure(index, "policy_structures_" + s + "_amortization_years", "count")),
        ("Term (years)", lambda s: _figure(index, "policy_structures_" + s + "_term_years", "count")),
        ("Reserve (months)", lambda s: _figure(index, "policy_structures_" + s + "_reserve_months", "count")),
        ("Sizing DSCR", lambda s: _figure(index, "policy_sizing_dscr", "x")),
        ("Sized amount", lambda s: _figure(index, prefix + "_" + s + "_amount", "money")),
        ("Binding constraint", lambda s: _status(index, prefix + "_" + s + "_binding")),
        ("DSCR at amount", lambda s: _figure(index, prefix + "_" + s + "_dscr_at_amount", "x")),
        ("Covenant", lambda s: _status(index, prefix + "_" + s + "_covenant_ok")),
    )
    for label, render in specifications:
        rows_out.append([label, render("S1"), render("S2")])
    return _table(["Constraint", "S1", "S2"], rows_out)


def _policy_table(index, prefix):
    checks = (
        ("P1", "US supervisory LTV ceiling", prefix + "_ltv", "pct", "policy_ltv_ceiling_improved"),
        ("P3", "Desk LTV limit", prefix + "_ltv", "pct", "policy_desk_ltv_limit"),
        ("P4", "Desk DSCR minimum", prefix + "_dscr", "x", "policy_desk_dscr_min"),
        ("P5", "Desk debt-yield minimum", prefix + "_debt_yield", "pct2", "policy_desk_debt_yield_min"),
    )
    body = []
    for line, label, metric, style, limit_id in checks:
        body.append([
            "{0} {1}".format(line, label),
            _figure(index, metric, style),
            _figure(index, limit_id, style),
            _status(index, prefix + "_" + line + "_check"),
        ])
    return _table(["Policy check", "Current", "Limit", "Result"], body)


def _limits(index, request):
    items = []
    for row_id, row in index.items():
        if row.get("policy_line") == "fallback":
            items.append("- {0}: {1}".format(row_id, _clean(row.get("note") or row.get("text") or "")))
    for item in request.get("_set_aside") or []:
        items.append("- Set aside {0}: {1}".format(item.get("id", ""), _clean(item.get("reason", ""))))
    return items or ["- None."]


def render(data_rows: list[dict], calcs_rows: list[dict], request: dict) -> str:
    index = _index(data_rows, calcs_rows)
    asset = str(request.get("asset") or "")
    if asset.upper().startswith("L"):
        asset = asset[1:]
    prefix = "L" + asset
    lines = [
        "# Loan Credit Review",
        "",
        "Trust: {0}; CIK {1}; asset L{2}; as-of {3} [{4}_outcome]".format(
            _clean(request.get("trust_name") or "not reported"),
            request.get("cik") or "not reported",
            asset,
            request.get("as_of") or "not reported",
            prefix,
        ),
        "",
        "## Borrower & Property",
    ]
    property_name = _first_property(index, prefix, "propertyName")
    property_city = _first_property(index, prefix, "propertyCity")
    property_state = _first_property(index, prefix, "propertyState")
    property_type = _first_property(index, prefix, "propertyTypeCode")
    type_text = "not reported"
    if property_type:
        row = index[property_type]
        code = str(row.get("quote") or row.get("value") or "")
        try:
            description = abs_mod.decode("propertyTypeCode", code)
        except Exception:
            description = code
        type_text = handoff.cite(_clean(description or "not reported"), property_type)
    lines.extend(_table(
        ["Item", "Detail"],
        [
            ["Property", _text(index, property_name) if property_name else "not reported"],
            ["City", _text(index, property_city) if property_city else "not reported"],
            ["State", _text(index, property_state) if property_state else "not reported"],
            ["Type", type_text],
            ["Sponsor", _text(index, prefix + "_sponsor")],
            ["Largest tenant concentration", _figure(index, prefix + "_largest_tenant_ps", "pct")],
        ],
    ))
    lines.extend(["", "## Operating History & Basis"])
    start_id = _first_property(index, prefix, "mostRecentFinancialsStartDate")
    end_id = _first_property(index, prefix, "mostRecentFinancialsEndDate")
    code_id = _first_property(index, prefix, "mostRecentDebtServiceCoverageCode")
    period = "{0} to {1}".format(
        _clean(index[start_id].get("quote")) if start_id else "not reported",
        _clean(index[end_id].get("quote")) if end_id else "not reported",
    )
    code_description = "not reported"
    if code_id:
        code = str(index[code_id].get("quote") or index[code_id].get("value") or "")
        try:
            code_description = abs_mod.decode("mostRecentDebtServiceCoverageCode", code)
        except Exception:
            code_description = code
        code_description += " [{0}]".format(code_id)
    annualization = index.get(prefix + "_annualization")
    annualization_text = _clean(
        (annualization or {}).get("note") or (annualization or {}).get("text") or "not reported"
    )
    lines.append(
        "Period: {0}; servicer DSCR code: {1}; annualization basis: {2} [{3}_annualization]".format(
            period, code_description, annualization_text, prefix
        )
    )
    history = []
    balance_rows = [
        row for row in data_rows
        if row.get("id", "").startswith(prefix + "_reportPeriodEndScheduledLoanBalanceAmount")
    ]
    for row in balance_rows:
        history.append([
            str(row.get("as_of") or "not reported"),
            _figure(index, row["id"], "money"),
        ])
    lines.extend(_table(["Reporting period", "Balance"], history or [["not reported", "not reported"]]))
    lines.extend(["", "## Coverage, Leverage & Break-Even"])
    lines.extend(_metric_table(index, prefix))
    lines.extend(["", "## Credit Analysis"])
    tenant_rows = []
    for ordinal, label in ((1, "Largest"), (2, "Second largest"), (3, "Third largest")):
        name_element = "largestTenant" if ordinal == 1 else "{0}LargestTenant".format("second" if ordinal == 2 else "third")
        size_element = "squareFeetLargestTenantNumber" if ordinal == 1 else "squareFeet{0}LargestTenantNumber".format("Second" if ordinal == 2 else "Third")
        date_element = "leaseExpirationLargestTenantDate" if ordinal == 1 else "leaseExpiration{0}LargestTenantDate".format("Second" if ordinal == 2 else "Third")
        name_id = _first_property(index, prefix, name_element)
        size_id = _first_property(index, prefix, size_element)
        date_id = _first_property(index, prefix, date_element)
        if name_id or size_id or date_id:
            tenant_rows.append([
                label,
                _text(index, name_id) if name_id else "not reported",
                _figure(index, size_id, "count") + " sqft" if size_id else "not reported",
                _text(index, date_id) if date_id else "not reported",
            ])
    io_id = prefix + "_interestOnlyIndicator"
    io_text = _text(index, io_id)
    io_term = _figure(index, prefix + "_originalInterestOnlyTermNumber", "count")
    maturity = _text(index, prefix + "_maturityDate")
    flag_ids = [
        row_id for row_id in index
        if re.fullmatch(re.escape(prefix) + r"_F[1-7]_M\d{6}", str(row_id))
    ]
    latest_month = max((str(row_id)[-6:] for row_id in flag_ids), default="")
    raised = [
        "F{0}".format(number) for number in range(1, 8)
        if (index.get(prefix + "_F{0}_M".format(number) + latest_month) or {}).get("note") == "raised"
    ]
    strengths = "No raised monitoring flags in the latest filing." if not raised else "See raised monitoring flags."
    risks = ", ".join(raised) if raised else "No raised monitoring flags in the latest filing."
    lines.extend(_table(
        ["Item", "Detail"],
        tenant_rows + [
            ["Tenant concentration", _figure(index, prefix + "_largest_tenant_ps", "pct")],
            ["Interest-only status", "{0}; original IO term {1} months".format(io_text, io_term)],
            ["Strengths", strengths],
            ["Risks", risks],
            ["Exit at maturity", "Maturity {0}; balance {1}".format(maturity, _figure(index, prefix + "_balance", "money"))],
        ],
    ))
    lines.extend(["", "## Sensitivities"])
    lines.extend(_sensitivity_table(index, prefix))
    lines.extend(["", "## Refinance Sizing"])
    lines.extend(_structure_table(index, prefix))
    lines.extend(["", "## Third-Party Reports"])
    report_fields = (
        ("Appraised value", prefix + "_appraised_value", "money"),
        ("Appraisal date", prefix + "_appraisal_date", None),
        ("Phase I report date", prefix + "_phase1", None),
        ("Phase II report date", prefix + "_phase2", None),
        ("PCA / engineering report date", prefix + "_pca", None),
    )
    lines.extend(_table(
        ["Report", "Value"],
        [[label, _text(index, row_id) if style is None else _figure(index, row_id, style)]
         for label, row_id, style in report_fields],
    ))
    lines.extend(["", "## Policy Check & Verdict"])
    lines.extend(_policy_table(index, prefix))
    outcome = _status(index, prefix + "_outcome")
    rule_row = index.get(prefix + "_rule_line")
    rule_number = _number(rule_row)
    lines.append("")
    lines.append("Verdict: {0} (rule line {1})".format(
        outcome, int(rule_number) if rule_number is not None else "not reported"
    ))
    lines.extend(["", "## Limits & Fallbacks"])
    lines.extend(_limits(index, request))
    return "\n".join(lines) + "\n"
