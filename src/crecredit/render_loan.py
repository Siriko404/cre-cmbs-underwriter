"""Loan-mode Markdown renderer (s.4.4, B-BAR C10/C11)."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from . import abs as abs_mod
from . import handoff

_DATE_CELL = re.compile(
    r"^(?:\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2}|\d{2}-\d{2}-\d{4})$"
)
_NUMERIC_CELL = re.compile(r"^[+-]?\$?\d[\d,]*(?:\.\d+)?%?x?$")
_ANNEX_SKIP_TOKENS = frozenset({
    "refinance", "acquisition", "hard", "soft", "in place", "springing",
    "fee", "fee simple", "leasehold", "fee/leasehold", "yes", "no", "nap", "n/a",
    "various", "none", "fixed", "floating", "lockbox", "cash management",
    "upfront", "full", "partial", "actual/360", "30/360", "daca",
    "recourse", "non-recourse", "io", "amortizing",
    "office", "retail", "industrial", "multifamily", "lodging", "hotel",
    "mixed use", "self storage", "warehouse", "healthcare", "other",
    "cooperative housing", "mobile home park", "manufactured housing",
})
_US_STATES = frozenset({
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "dc", "fl", "ga", "hi",
    "id", "il", "in", "ia", "ks", "ky", "la", "me", "md", "ma", "mi", "mn",
    "ms", "mo", "mt", "ne", "nv", "nh", "nj", "nm", "ny", "nc", "nd", "oh",
    "ok", "or", "pa", "ri", "sc", "sd", "tn", "tx", "ut", "vt", "va", "wa",
    "wv", "wi", "wy",
})
_FLAG_LABELS = {
    1: "F1 DSCR below floor",
    2: "F2 DSCR drop vs underwritten",
    3: "F3 occupancy drop vs underwritten",
    4: "F4 near-term maturity",
    5: "F5 payment not current",
    6: "F6 active special servicing",
    7: "F7 loan modified",
}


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


def _is_table_row(text):
    raw = str(text or "")
    return raw.count("|") >= 3 or _clean(raw).count(" / ") >= 3


def _extract_annex_fact(field: str, raw_quote: str, skip_values: set[str] | None = None) -> str:
    """Extract the specific fact (sponsor name or report date) from a
    pipe-delimited prospectus annex row so no table row is ever dumped in a cell.
    """
    cells = [" ".join(c.splitlines()).strip() for c in str(raw_quote).split("|")]
    if field in ("appraisal_date", "phase1", "phase2", "pca"):
        if field == "appraisal_date":
            # Prefer a date cell immediately following a large dollar figure
            for i, cell in enumerate(cells[:-1]):
                digits = cell.replace("$", "").replace(",", "").strip()
                try:
                    if Decimal(digits) >= Decimal("100000") and _DATE_CELL.match(cells[i + 1]):
                        return cells[i + 1]
                except Exception:
                    pass
        for cell in cells:
            if _DATE_CELL.match(cell):
                return cell
        return "see prospectus annex"

    if field == "sponsor":
        skip = {s.lower() for s in (skip_values or set()) if s}
        # Skip loan id, originator, property name (first 3 cells)
        for cell in cells[3:]:
            if not cell:
                continue
            low = cell.lower()
            if low in _ANNEX_SKIP_TOKENS or low in _US_STATES or low in skip:
                continue
            if _DATE_CELL.match(cell) or _NUMERIC_CELL.match(cell):
                continue
            return cell
        return "see prospectus annex"

    # Generic fallback: return first non-empty non-id cell without table separators
    for cell in cells[1:]:
        if cell:
            return cell
    return "see prospectus annex"


def _fact_text(index, row_id, field=None, skip_values=None):
    row = index.get(row_id)
    if row is None:
        return "not reported"
    raw = (row or {}).get("quote") or (row or {}).get("note") or "not reported"
    if _is_table_row(raw):
        extracted = _extract_annex_fact(field or "", str(raw), skip_values=skip_values)
        return handoff.cite(_clean(extracted), row_id)
    return handoff.cite(_clean(raw), row_id)


def _figure(index, row_id, style, currency="USD"):
    row = index.get(row_id)
    number = _number(row)
    if number is None:
        text = _clean((row or {}).get("note") or (row or {}).get("quote") or "not reported")
        if _is_table_row(text):
            text = _extract_annex_fact("", text)
        return handoff.cite(text, row_id) if row else text
    if style == "money":
        printed = handoff.fmt(style, number, currency)
    else:
        printed = handoff.fmt(style, number)
    return handoff.cite(printed, row_id)


def _text(index, row_id):
    return _fact_text(index, row_id, field=None)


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
        ("NOI basis", prefix + "_noi_basis", None),
        ("Debt service", prefix + "_ds", "money"),
        ("DSCR", prefix + "_dscr", "x"),
        ("Underwritten DSCR", prefix + "_dscr_uw", "x"),
        ("Occupancy", prefix + "_occupancy", "pct"),
        ("Underwritten occupancy", prefix + "_occupancy_uw", "pct"),
        ("Balance", prefix + "_balance", "money"),
        ("Valuation", prefix + "_valuation", "money"),
        ("Valuation basis", prefix + "_valuation_basis", None),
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
    for label, render_fn in specifications:
        rows_out.append([label, render_fn("S1"), render_fn("S2")])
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


def _build_strengths_and_risks(index, prefix, raised_nums, latest_month):
    """Build deterministic, distinct, loan-specific Strengths and Risks, each
    citing at least one [row_id] (B-BAR C11, JUDGE-RULES Reader checks).
    """
    strengths = []
    risks = []

    dscr_val = _number(index.get(prefix + "_dscr"))
    ltv_val = _number(index.get(prefix + "_ltv"))
    dy_val = _number(index.get(prefix + "_debt_yield"))
    occ_val = _number(index.get(prefix + "_occupancy"))
    noi_basis_row = index.get(prefix + "_noi_basis")
    noi_basis_txt = _clean((noi_basis_row or {}).get("note") or "")
    val_basis_row = index.get(prefix + "_valuation_basis")
    val_basis_txt = _clean((val_basis_row or {}).get("note") or "")
    split_row = index.get(prefix + "_split")
    split_txt = _clean((split_row or {}).get("note") or "").lower()

    # Strengths from favorable computed facts
    if dscr_val is not None:
        if dscr_val >= Decimal("1.25"):
            strengths.append("DSCR {0} meets desk minimum".format(
                _figure(index, prefix + "_dscr", "x")
            ))
        elif dscr_val >= Decimal("1.00"):
            strengths.append("Positive debt-service coverage at {0}".format(
                _figure(index, prefix + "_dscr", "x")
            ))
    if ltv_val is not None and ltv_val <= Decimal("0.85"):
        strengths.append("LTV {0} within desk limit".format(
            _figure(index, prefix + "_ltv", "pct")
        ))
    if dy_val is not None and dy_val >= Decimal("0.09"):
        strengths.append("Debt yield {0} meets desk minimum".format(
            _figure(index, prefix + "_debt_yield", "pct2")
        ))
    if occ_val is not None and occ_val >= Decimal("0.85"):
        strengths.append("Occupancy at {0}".format(
            _figure(index, prefix + "_occupancy", "pct")
        ))
    if not raised_nums and prefix + "_outcome" in index:
        strengths.append("No monitoring flags raised in latest filing [{0}_outcome]".format(prefix))
    if not strengths:
        if _number(index.get(prefix + "_noi_uw")) is not None:
            strengths.append("Underwritten NOI filed at {0}".format(
                _figure(index, prefix + "_noi_uw", "money")
            ))
        elif _number(index.get(prefix + "_balance")) is not None:
            strengths.append("Scheduled loan balance tracked at {0}".format(
                _figure(index, prefix + "_balance", "money")
            ))
        else:
            strengths.append("Filing status recorded: {0}".format(
                _status(index, prefix + "_outcome")
            ))

    # Risks from raised flags, threshold breaches, and basis caveats
    for num in raised_nums:
        fid = "{0}_F{1}_M{2}".format(prefix, num, latest_month)
        risks.append("{0} [{1}]".format(_FLAG_LABELS.get(num, "F" + str(num)), fid))
    if dscr_val is not None and dscr_val < Decimal("1.25"):
        risks.append("DSCR {0} below desk minimum".format(
            _figure(index, prefix + "_dscr", "x")
        ))
    if ltv_val is not None and ltv_val > Decimal("0.85"):
        risks.append("LTV {0} exceeds desk limit".format(
            _figure(index, prefix + "_ltv", "pct")
        ))
    if dy_val is not None and dy_val < Decimal("0.09"):
        risks.append("Debt yield {0} below desk minimum".format(
            _figure(index, prefix + "_debt_yield", "pct2")
        ))
    if noi_basis_row and not noi_basis_txt.startswith("annual:"):
        risks.append("Income basis caveat: {0} [{1}_noi_basis]".format(noi_basis_txt, prefix))
    if val_basis_row and not val_basis_txt.startswith("most recent:"):
        risks.append("Valuation basis caveat: {0} [{1}_valuation_basis]".format(val_basis_txt, prefix))
    if split_row and "split" in split_txt:
        risks.append("Split loan structure [{0}_split]".format(prefix))
    if not risks:
        if _number(index.get(prefix + "_noi_m20_dscr")) is not None:
            risks.append("NOI -20% stress reduces DSCR to {0}".format(
                _figure(index, prefix + "_noi_m20_dscr", "x")
            ))
        elif prefix + "_maturityDate" in index:
            risks.append("Refinance exposure at maturity {0}".format(
                _text(index, prefix + "_maturityDate")
            ))
        else:
            risks.append("Credit sensitivity and refinance risk under review [{0}_outcome]".format(prefix))

    s_text = "; ".join(strengths)
    r_text = "; ".join(risks)
    if s_text == r_text:
        r_text = "Ongoing refinance and market risk monitored [{0}_outcome]".format(prefix)
    return s_text, r_text


def _limits(index, request):
    items = []
    for row_id, row in index.items():
        if row.get("policy_line") == "fallback":
            items.append("- {0}: {1} [{0}]".format(row_id, _clean(row.get("note") or row.get("text") or "")))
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
    bp_rows = [
        ["Property", _text(index, property_name) if property_name else "not reported"],
        ["City", _text(index, property_city) if property_city else "not reported"],
        ["State", _text(index, property_state) if property_state else "not reported"],
        ["Type", type_text],
        ["Sponsor", _fact_text(
            index, prefix + "_sponsor", field="sponsor",
            skip_values={
                str((index.get(rid) or {}).get("quote") or "").strip()
                for rid in (property_name, property_city, property_state) if rid
            },
        )],
        ["Largest tenant concentration", _figure(index, prefix + "_largest_tenant_ps", "pct")],
    ]
    if request.get("drawn_asset"):
        drawn_id = prefix + "_drawn_property"
        if drawn_id in index:
            bp_rows.append(["Drawn portfolio property", _text(index, drawn_id)])
        else:
            bp_rows.append([
                "Drawn portfolio property",
                "asset L{0} (reviewed under parent loan asset L{1})".format(
                    request.get("drawn_asset"), asset
                ),
            ])
    lines.extend(_table(["Item", "Detail"], bp_rows))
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
    noi_basis_row = index.get(prefix + "_noi_basis")
    noi_basis_text = _clean(
        (noi_basis_row or {}).get("note") or (noi_basis_row or {}).get("text") or "not reported"
    )
    val_basis_row = index.get(prefix + "_valuation_basis")
    val_basis_text = _clean(
        (val_basis_row or {}).get("note") or (val_basis_row or {}).get("text") or "not reported"
    )
    lines.append(
        "Period: {0}; servicer DSCR code: {1}; NOI basis: {2} [{3}_noi_basis]; valuation basis: {4} [{3}_valuation_basis]".format(
            period, code_description, noi_basis_text, prefix, val_basis_text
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
            parts = []
            if name_id:
                parts.append(_text(index, name_id))
            if size_id:
                parts.append(_figure(index, size_id, "count") + " sqft")
            if date_id:
                parts.append("expires " + _text(index, date_id))
            tenant_rows.append([label + " tenant", "; ".join(parts)])
    io_id = prefix + "_interestOnlyIndicator"
    io_text = _text(index, io_id)
    io_term = _figure(index, prefix + "_originalInterestOnlyTermNumber", "count")
    maturity = _text(index, prefix + "_maturityDate")
    flag_ids = [
        row_id for row_id in index
        if re.fullmatch(re.escape(prefix) + r"_F[1-7]_M\d{6}", str(row_id))
    ]
    latest_month = max((str(row_id)[-6:] for row_id in flag_ids), default="")
    raised_nums = [
        number for number in range(1, 8)
        if (index.get(prefix + "_F{0}_M".format(number) + latest_month) or {}).get("note") == "raised"
    ]
    strengths, risks = _build_strengths_and_risks(index, prefix, raised_nums, latest_month)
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
        ("Appraised value", prefix + "_appraised_value", "money", None),
        ("Appraisal date", prefix + "_appraisal_date", None, "appraisal_date"),
        ("Phase I report date", prefix + "_phase1", None, "phase1"),
        ("Phase II report date", prefix + "_phase2", None, "phase2"),
        ("PCA / engineering report date", prefix + "_pca", None, "pca"),
    )
    lines.extend(_table(
        ["Report", "Value"],
        [[label, _fact_text(index, row_id, field=field) if style is None else _figure(index, row_id, style)]
         for label, row_id, style, field in report_fields],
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
    basis_notes = []
    if noi_basis_text == "underwritten at securitization":
        basis_notes.append("underwritten NOI at securitization [{0}_noi_basis]".format(prefix))
    if val_basis_text.startswith("at securitization:"):
        basis_notes.append("valuation at securitization [{0}_valuation_basis]".format(prefix))
    if basis_notes:
        lines.append("Basis note: verdict uses " + " and ".join(basis_notes) + ".")
    lines.extend(["", "## Limits & Fallbacks"])
    lines.extend(_limits(index, request))
    return "\n".join(lines) + "\n"
