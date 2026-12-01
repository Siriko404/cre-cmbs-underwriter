"""FINISH step: calculate, render, audit and archive one completed run."""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable

from . import (
    abs as abs_mod,
    cite,
    cmhc,
    cre_book,
    cre_decide,
    cre_measures,
    cre_sensitivity,
    cre_structures,
    csv_writer,
    errors,
    handoff,
    loans,
    paths,
    policy,
    property_mode,
    rows,
    units,
)
from . import render_loan, render_property

Renderer = Callable[[list[dict], list[dict], dict], str]
Compute = Callable[[list[dict], dict, dict], list[dict]]

RENDERERS: dict[str, Renderer] = {}
COMPUTE: dict[str, Compute] = {}

_PROSPECTUS_FIELDS = (
    "whole_cutoff_balance",
    "whole_original_balance",
    "dscr_uw_ps",
    "appraised_value",
    "appraisal_date",
    "phase1",
    "phase2",
    "pca",
    "sponsor",
    "largest_tenant_ps",
)
_MONTH_SUFFIX = re.compile(r"_M(\d{6})$")
_LOCATOR = re.compile(
    r"^asset=([^/]+)/(loan|P(\d+))/([^@]+)(?:@(\d{6}))?$"
)
_CELL_LOCATOR = re.compile(
    r"^(.*?)!([A-Za-z]+\d+) \((rel:[a-d]|suppressed:\*\*)\)$"
)
_ABS_SOURCE = re.compile(r"(?:^|/)abs/([^/]+)\.xml$")
_FORMULA_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+)*")
_EARLIER_MONTH_SUFFIXES = (
    "noi",
    "ds",
    "ds_period",
    "noi_uw",
    "dscr",
    "dscr_uw",
    "occupancy",
    "occupancy_uw",
    "liquidated",
    "defeased",
    "special_servicing",
    "modified",
)


def register(mode: str, fn: Renderer) -> None:
    RENDERERS[mode] = fn


def register_compute(mode: str, fn: Compute) -> None:
    COMPUTE[mode] = fn


def _decimal(value) -> Decimal | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def load_rows(data_csv: Path) -> list[dict]:
    """Load data.csv into the in-memory row shapes used by calc modules."""
    result = []
    for source_row in csv_writer.read_data(Path(data_csv)):
        row = dict(source_row)
        raw_value = row.get("value")
        value = _decimal(raw_value)
        if raw_value not in (None, "") and value is None:
            raise errors.StepFailed(
                "finish", "invalid value for {0}".format(row.get("id", ""))
            )
        row["value"] = value
        cls = row.get("class")
        locator = str(row.get("locator") or "")
        if cls == "filed" and locator.startswith("lines.txt:"):
            try:
                lines_ref = int(locator.split(":", 1)[1])
            except ValueError:
                lines_ref = None
            row.update({
                "kind": "text",
                "file": row.get("source"),
                "lines_ref": lines_ref,
                "quote": row.get("quote", ""),
                "printed": None,
                "scale": None,
                "column": None,
                "passage_id": None,
            })
        elif cls == "filed":
            match = _LOCATOR.match(locator.rstrip("@"))
            if match is None:
                raise errors.StepFailed(
                    "finish", "invalid XML locator for {0}".format(row.get("id", ""))
                )
            asset, _, property_index, element, _ = match.groups()
            row.update({
                "kind": "xml",
                "file": row.get("source"),
                "asset_number": asset,
                "level": "property" if property_index is not None else "loan",
                "element": element,
                "raw_text": row.get("quote", ""),
                "scale": 1,
            })
            if property_index is not None:
                row["property_index"] = int(property_index)
        elif cls == "market":
            match = _CELL_LOCATOR.match(locator)
            if match is None:
                raise errors.StepFailed(
                    "finish", "invalid CMHC locator for {0}".format(row.get("id", ""))
                )
            sheet, cell, reliability = match.groups()
            suppressed = reliability == "suppressed:**"
            row.update({
                "kind": "cell",
                "file": row.get("source"),
                "sheet": sheet,
                "cell": cell,
                "printed": row.get("quote", ""),
                "scale": Decimal("0.01") if row.get("unit") == "ratio" else Decimal(1),
                "suppressed": suppressed,
                "reliability": None if suppressed else reliability.split(":", 1)[1],
                "reliability_cell": None,
            })
        elif cls in ("user", "assumption"):
            row["kind"] = "input"
        else:
            raise errors.StepFailed(
                "finish", "invalid class for {0}".format(row.get("id", ""))
            )
        result.append(row)
    return result


def _load_json(path: Path, missing_reason: str):
    if not path.is_file():
        raise errors.StepFailed("finish", missing_reason)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError):
        raise errors.StepFailed("finish", "malformed {0}".format(path.name))


def _prefix(request: dict) -> str:
    asset = str(request.get("asset") or "")
    if asset.upper().startswith("L"):
        asset = asset[1:]
    return "L" + asset


def _merge_rows(parts: list[list[dict]]) -> list[dict]:
    ordered: dict[str, dict] = {}
    for part in parts:
        for row in part:
            row_id = row.get("id")
            if not isinstance(row_id, str):
                raise errors.StepFailed("finish", "calculated row id missing")
            ordered[row_id] = row
    return list(ordered.values())


def _fallback_rows(request: dict, manifest: dict) -> list[dict]:
    fallbacks = set(manifest.get("fallbacks") or [])
    fallbacks.update(request.get("_fallbacks") or [])
    result = []
    for kind in ("duplicate_accession", "fewer_filings", "watch_rows"):
        if kind in fallbacks:
            result.append(rows.note(
                "run_fallback_" + kind,
                "fallback: " + kind,
                [],
                policy_line="fallback",
            ))
    no_prospectus = (
        request.get("mode") == "loan"
        and (
            "no_prospectus" in fallbacks
            or manifest.get("prospectus") is None
        )
    )
    if no_prospectus:
        result.append(rows.note(
            "run_fallback_no_prospectus",
            "fallback: no prospectus found",
            [],
            policy_line="fallback",
        ))
    return result


def _xml_by_month(data_rows: list[dict], prefix: str) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for row in data_rows:
        if row.get("kind") != "xml" or not str(row.get("id", "")).startswith(prefix + "_"):
            continue
        match = _MONTH_SUFFIX.search(str(row.get("id", "")))
        locator = re.search(r"@(\d{6})$", str(row.get("locator", "")))
        month = match.group(1) if match else locator.group(1) if locator else ""
        if month:
            grouped.setdefault(month, []).append(row)
    return grouped


def _latest_xml(data_rows: list[dict], prefix: str) -> list[dict]:
    latest = [
        row for row in data_rows
        if row.get("kind") == "xml"
        and str(row.get("id", "")).startswith(prefix + "_")
        and _MONTH_SUFFIX.search(str(row.get("id", ""))) is None
    ]
    if latest:
        return latest
    grouped = _xml_by_month(data_rows, prefix)
    if not grouped:
        return []
    month = max(grouped)
    copied = []
    for row in grouped[month]:
        item = dict(row)
        item["id"] = _MONTH_SUFFIX.sub("", str(item["id"]))
        copied.append(item)
    return copied


def _month(request: dict, source_rows: list[dict]) -> str:
    for row in source_rows:
        match = re.search(r"@(\d{6})$", str(row.get("locator", "")))
        if match:
            return match.group(1)
        if row.get("element") == "reportingPeriodEndDate":
            raw = str(row.get("raw_text") or row.get("quote") or "")
            digits = re.sub(r"\D", "", raw)
            if len(digits) >= 6:
                return digits[:6]
    raw = str(request.get("as_of") or "")
    digits = re.sub(r"\D", "", raw)
    return digits[:6] if len(digits) >= 6 else "000000"


def _file_date(request: dict, source_rows: list[dict]):
    """Spec 5.1 file_date: filingDate of the ABS-EE filing the rows come from; None if unknown."""
    dates = request.get("_abs_file_dates") or {}
    for row in source_rows:
        match = _ABS_SOURCE.search(str(row.get("source") or ""))
        if match and dates.get(match.group(1)):
            return dates[match.group(1)]
    return None


def _earlier_month_measures(
    prefix: str, month: str, month_xml: list[dict], text_rows: list[dict],
    pol: dict, codes: dict, as_of,
) -> list[dict]:
    """Compute spec 5.1/5.2 flag measures for one earlier month in loan mode."""
    normalized = []
    source_ids = {}
    for source in month_xml:
        row = dict(source)
        base = _MONTH_SUFFIX.sub("", str(row["id"]))
        row["id"] = base
        normalized.append(row)
        source_ids[base] = str(source["id"])
    for source in text_rows:
        if isinstance(source.get("id"), str):
            source_ids[str(source["id"])] = str(source["id"])

    aggregate = loans.aggregate(prefix, normalized, codes)
    split_rows = loans.split(
        prefix, normalized, normalized + text_rows, codes, as_of
    )
    split_row = next((r for r in split_rows if r["id"] == prefix + "_split"), None)
    whole_balance, _ = loans.whole_share(prefix, normalized + text_rows)
    if split_row is not None and split_row.get("split") is None:
        share = None
    elif split_row and split_row.get("split"):
        trust_id = prefix + "_reportPeriodEndScheduledLoanBalanceAmount"
        trust_row = next((r for r in normalized if r["id"] == trust_id), None)
        trust_balance = _decimal(trust_row.get("value")) if trust_row else None
        share = (
            whole_balance / trust_balance
            if whole_balance is not None and trust_balance not in (None, 0)
            else None
        )
    else:
        share = Decimal(1)
    annualization = loans.annualization(
        prefix, normalized + aggregate + split_rows + text_rows, share
    )
    status = loans.status(prefix, normalized, codes)
    measures = cre_measures.measures(
        prefix,
        normalized + text_rows + aggregate + split_rows + annualization + status,
        pol,
        "loan",
    )
    combined = _merge_rows([aggregate, split_rows, annualization, status, measures])
    keep = {prefix + "_" + suffix for suffix in _EARLIER_MONTH_SUFFIXES}
    id_map = dict(source_ids)
    for row in combined:
        if row["id"] in keep:
            id_map[row["id"]] = row["id"] + "_M" + month

    output = []
    for source in combined:
        if source["id"] not in keep:
            continue
        row = dict(source)
        row["id"] = id_map[source["id"]]
        if "inputs" in row:
            row["inputs"] = [id_map.get(v, v) for v in (row.get("inputs") or [])]
        if "refs" in row:
            row["refs"] = [id_map.get(v, v) for v in (row.get("refs") or [])]
        if row.get("formula"):
            row["formula"] = _FORMULA_NAME.sub(
                lambda m: id_map.get(m.group(0), m.group(0)), row["formula"]
            )
        output.append(row)
    return output


def _no_prospectus_rows(prefix: str, result: list[dict], split: bool) -> list[dict]:
    reason = "not computed (no prospectus found)"
    seeds = {prefix + "_" + field for field in _PROSPECTUS_FIELDS}
    seeds.add(prefix + "_dscr_uw")
    if split:
        seeds.update({
            prefix + "_balance",
            prefix + "_annualization_ratio",
            prefix + "_annualization",
        })
    by_id = {row["id"]: row for row in result}
    dependencies = {}
    for row in result:
        dependencies[row["id"]] = set(row.get("inputs") or []) | set(row.get("refs") or [])
    changed = True
    while changed:
        changed = False
        for row_id, deps in dependencies.items():
            if row_id not in seeds and deps & seeds:
                seeds.add(row_id)
                changed = True
    for row in result:
        row_id = row["id"]
        dependent_note = row.get("kind") == "note" and (
            row_id in seeds
            or (
                split
                and (
                    row_id.endswith("_ltv")
                    or "_S1_" in row_id
                    or "_S2_" in row_id
                )
            )
        )
        if dependent_note and not (
            row_id.endswith("_noi_basis") or row_id.endswith("_valuation_basis")
        ):
            row["text"] = reason
    missing = []
    for field in _PROSPECTUS_FIELDS:
        row_id = prefix + "_" + field
        if row_id in by_id:
            continue
        unit = "USD" if field in (
            "whole_cutoff_balance", "whole_original_balance", "appraised_value"
        ) else "x" if field == "dscr_uw_ps" else ""
        missing.append(rows.note(row_id, reason, [], unit))
    return missing + result


def rate_row(prefix: str, xml_rows: list[dict]) -> list[dict]:
    """Identity row for the latest filing's current rate (with B-BAR C14 >1 as /100)."""
    source_id = prefix + "_reportPeriodInterestRatePercentage"
    source = next((row for row in xml_rows if row.get("id") == source_id), None)
    value = _decimal(source.get("value")) if source else None
    if value is None:
        return [rows.note(
            prefix + "_rate",
            "not computed (reportPeriodInterestRatePercentage not filed)",
            [],
            "ratio",
        )]
    if value > Decimal(1):
        scaled = value / Decimal(100)
        label = "filed in percent ({0}), read as {1}".format(
            rows.fmt_decimal(value), rows.fmt_decimal(scaled),
        )
        r = rows.derived(
            prefix + "_rate", scaled, [source_id], "{0} / 100".format(source_id), "ratio"
        )
        r["note"] = label
        fb = rows.note(
            prefix + "_fallback_rate_pct_scale",
            "fallback: rate {0}".format(label),
            [source_id],
            policy_line="fallback",
        )
        return [r, fb]
    return [rows.derived(
        prefix + "_rate", value, [source_id], source_id, "ratio"
    )]


_STATEMENT_ELEMENTS = frozenset({
    "mostRecentNetOperatingIncomeAmount",
    "mostRecentDebtServiceAmount",
    "mostRecentFinancialsStartDate",
    "mostRecentFinancialsEndDate",
    "mostRecentDebtServiceCoverageCode",
    # occupancy is not a statement field (JUDGE-RULES line 22): it stays from the latest filing
    "mostRecentRevenueAmount",
    "operatingExpensesAmount",
    "mostRecentOperatingExpensesAmount",
})


def _rows_have_statement(xml_rows: list[dict], codes: dict) -> bool:
    _, properties = loans._index(xml_rows)
    indices = sorted(properties.keys())
    first, last, months, used, _ = loans._statement_period(properties, indices, codes)
    return first is not None and last is not None and months is not None and bool(used)


def _merge_older_statement(
    latest_xml: list[dict], older_xml: list[dict]
) -> list[dict]:
    """Keep loan-level and valuation/UW rows from latest_xml; take statement
    property rows from older_xml (preserving their real data.csv IDs).
    """
    kept = [
        r for r in latest_xml
        if not (r.get("level") == "property" and r.get("element") in _STATEMENT_ELEMENTS)
    ]
    borrowed = [
        r for r in older_xml
        if r.get("level") == "property" and r.get("element") in _STATEMENT_ELEMENTS
    ]
    return kept + borrowed


def _compute_loan(data_rows: list[dict], request: dict, pol: dict) -> list[dict]:
    prefix = _prefix(request)
    xml_rows = _latest_xml(data_rows, prefix)
    text_rows = [row for row in data_rows if row.get("kind") == "text"]
    codes = abs_mod._load_codes()

    # B-BAR C12: if latest filing lacks a valid statement, search older fetched filings
    month = _month(request, xml_rows)
    xml_by_month = _xml_by_month(data_rows, prefix)
    statement_xml = xml_rows
    statement_filing_end_date = None
    window_fallback = []
    if not _rows_have_statement(xml_rows, codes):
        for other_month in sorted(xml_by_month, reverse=True):
            if other_month == month:
                continue
            cand = xml_by_month[other_month]
            if _rows_have_statement(cand, codes):
                statement_xml = _merge_older_statement(xml_rows, cand)
                end_as_of = next(
                    (str(r.get("as_of")) for r in cand if r.get("as_of")), None
                )
                statement_filing_end_date = end_as_of
                window_fallback.append(rows.note(
                    prefix + "_fallback_statement_window",
                    "fallback: statement from the filing for period ending {0}".format(
                        end_as_of or other_month
                    ),
                    [],
                    policy_line="fallback",
                ))
                break

    # V3-2 / C5: child P-k valuation dates apply only when a child row P-k was drawn and resolved to parent P
    drawn_asset = request.get("drawn_asset")
    is_child_drawn = (
        drawn_asset is not None
        and str(drawn_asset).strip() != ""
        and str(drawn_asset).strip() != str(request.get("asset") or "").strip()
    )
    agg_xml = statement_xml if is_child_drawn else [
        r for r in statement_xml if "_child_" not in str(r.get("id") or "")
    ]
    aggregate = loans.aggregate(prefix, agg_xml, codes)

    # Task 79: if loanStructureCode is absent from latest filing, borrow from latest earlier fetched filing
    split_xml = list(xml_rows)
    structure_fallback = []
    has_struct = any(
        r.get("level") == "loan" and r.get("element") == "loanStructureCode"
        for r in xml_rows
    )
    if not has_struct:
        for other_month in sorted(xml_by_month, reverse=True):
            if other_month == month:
                continue
            cand = xml_by_month[other_month]
            borrowed_struct = next(
                (
                    r for r in cand
                    if r.get("level") == "loan" and r.get("element") == "loanStructureCode"
                ),
                None,
            )
            if borrowed_struct is not None:
                split_xml.append(borrowed_struct)
                end_as_of = str(borrowed_struct.get("as_of") or other_month)
                structure_fallback.append(rows.note(
                    prefix + "_fallback_loan_structure_code",
                    "fallback: loanStructureCode from the filing for period ending {0}".format(end_as_of),
                    [borrowed_struct["id"]],
                    policy_line="fallback",
                ))
                break

    # Task 82: if latest filing lacks all scheduled P&I fields (or paymentFrequencyCode), borrow from earlier fetched filing
    pi_elements = (
        "totalScheduledPrincipalInterestDueAmount",
        "periodicPrincipalAndInterestPaymentSecuritizationAmount",
        "scheduledInterestAmount",
    )
    pi_fallback = []
    has_pi = any(
        r.get("level") == "loan"
        and r.get("element") in pi_elements
        and _decimal(r.get("value")) not in (None, 0)
        for r in statement_xml
    )
    if not has_pi:
        for other_month in sorted(xml_by_month, reverse=True):
            if other_month == month:
                continue
            cand = xml_by_month[other_month]
            borrowed_pi = [
                r for r in cand
                if r.get("level") == "loan"
                and r.get("element") in (
                    "totalScheduledPrincipalInterestDueAmount",
                    "periodicPrincipalAndInterestPaymentSecuritizationAmount",
                    "scheduledInterestAmount",
                    "scheduledPrincipalAmount",
                )
                and _decimal(r.get("value")) is not None
            ]
            if any(
                r.get("element") in pi_elements and _decimal(r.get("value")) > 0
                for r in borrowed_pi
            ):
                statement_xml = list(statement_xml) + borrowed_pi
                end_as_of = str(borrowed_pi[0].get("as_of") or other_month)
                pi_fallback.append(rows.note(
                    prefix + "_fallback_scheduled_pi_window",
                    "fallback: scheduled P&I from the filing for period ending {0}".format(end_as_of),
                    [r["id"] for r in borrowed_pi],
                    policy_line="fallback",
                ))
                break

    split_rows = loans.split(
        prefix, split_xml, xml_rows + text_rows, codes, _file_date(request, xml_rows)
    )
    split_row = next((row for row in split_rows if row["id"] == prefix + "_split"), None)
    whole_balance, used_original = loans.whole_share(prefix, xml_rows + text_rows)
    is_split_or_unknown = (
        split_row is not None
        and (split_row.get("split") is True or split_row.get("split") is None)
    )
    if is_split_or_unknown:
        trust_id = prefix + "_reportPeriodEndScheduledLoanBalanceAmount"
        trust_row = next((row for row in xml_rows if row.get("id") == trust_id), None)
        trust_balance = _decimal(trust_row.get("value")) if trust_row else None
        share = (
            whole_balance / trust_balance
            if whole_balance is not None and trust_balance not in (None, 0)
            else None
        )
    else:
        share = Decimal(1)
    share_fallback = []
    if used_original:
        share_fallback.append(rows.note(
            prefix + "_fallback_whole_share",
            "fallback: whole_share uses whole_original_balance",
            [prefix + "_whole_original_balance"],
            policy_line="fallback",
        ))
    annualization = loans.annualization(
        prefix,
        statement_xml + aggregate + split_rows + text_rows,
        share,
        codes=codes,
        statement_filing_end_date=statement_filing_end_date,
    )
    status = loans.status(prefix, xml_rows, codes)
    rate_rows = rate_row(prefix, xml_rows)
    base = data_rows
    pre_measures = _merge_rows([
        base, aggregate, split_rows, annualization, status,
    ])
    measures = cre_measures.measures(prefix, pre_measures, pol, "loan")
    pre_sens = _merge_rows([pre_measures, rate_rows, measures])
    sensitivity = cre_sensitivity.sensitivity(prefix, pre_sens, pol)
    pre_struct = _merge_rows([pre_sens, sensitivity])
    structures = cre_structures.structures(prefix, pre_struct, pol, "loan")
    drawn_rows = []
    if request.get("drawn_asset"):
        drawn_prop = str(request.get("drawn_property") or "portfolio collateral property")
        drawn_rows.append(rows.note(
            prefix + "_drawn_property",
            "{0} (asset L{1}; reviewed under parent loan asset L{2})".format(
                drawn_prop, request.get("drawn_asset"), prefix[1:]
            ),
            [],
        ))
    result = _merge_rows([
        aggregate, split_rows, share_fallback, window_fallback,
        structure_fallback, pi_fallback, drawn_rows,
        annualization, status, rate_rows, measures, sensitivity, structures,
    ])
    no_prospectus = bool(request.get("_no_prospectus"))
    if no_prospectus:
        result = _no_prospectus_rows(prefix, result, bool(split_row and split_row.get("split")))

    rows_by_month = {}
    earlier_calcs = []
    for other_month in sorted(xml_by_month):
        if other_month == month:
            continue
        monthly = _earlier_month_measures(
            prefix, other_month, xml_by_month[other_month], text_rows,
            pol, codes, _file_date(request, xml_by_month[other_month]),
        )
        earlier_calcs.extend(monthly)
        rows_by_month[other_month] = list(xml_by_month[other_month]) + monthly
    latest_xml = xml_by_month.get(month, xml_rows)
    rows_by_month[month] = list(latest_xml) + list(text_rows) + list(result)
    flags = cre_book.flags(
        prefix, rows_by_month, pol, "loan", request.get("as_of")
    )
    decision = cre_decide.decide(prefix, base + result + flags, pol, "loan")
    return _merge_rows([result, earlier_calcs, flags, decision])


class _InputNumber(float):
    def __new__(cls, text: str):
        value = float.__new__(cls, text)
        value.text = text
        return value

    def __str__(self) -> str:
        return self.text


def _answers_from_rows(data_rows: list[dict]) -> dict:
    answers = {}
    for row in data_rows:
        row_id = str(row.get("id") or "")
        if row.get("kind") != "input" or not row_id.startswith("prop_"):
            continue
        key = row_id[len("prop_"):]
        value = row.get("value")
        if value is not None:
            number = _decimal(value)
            answers[key] = (
                int(number)
                if number == number.to_integral_value()
                else _InputNumber(rows.fmt_decimal(number))
            )
        else:
            text = str(row.get("quote") or "")
            if key == "interest_only" and text in ("true", "false"):
                answers[key] = text == "true"
            else:
                answers[key] = text or None
    return answers


def _compute_property(data_rows: list[dict], request: dict, pol: dict) -> list[dict]:
    answers = _answers_from_rows(data_rows)
    base = property_mode.base_rows(answers)
    measures = cre_measures.measures("prop", data_rows + base, pol, "property")
    sensitivity = cre_sensitivity.sensitivity(
        "prop", data_rows + base + measures, pol
    )
    structures = cre_structures.structures(
        "prop", data_rows + base + measures + sensitivity, pol, "property"
    )
    result = _merge_rows([base, measures, sensitivity, structures])
    month = _month(request, data_rows)
    flags = cre_book.flags(
        "prop", {month: data_rows + result}, pol, "property", request.get("as_of")
    )
    decision = cre_decide.decide("prop", data_rows + result + flags, pol, "property")
    return _merge_rows([result, flags, decision])


def compute(mode: str, data_rows: list[dict], request: dict, pol: dict) -> list[dict]:
    fn = COMPUTE.get(mode)
    if fn is None:
        raise errors.StepFailed("finish", "unknown mode: {0}".format(mode))
    return fn(data_rows, request, pol)


def _recheck_prospectus(run_dir: Path, data_rows: list[dict]) -> None:
    prospectus_rows = [
        row for row in data_rows
        if row.get("class") == "filed"
        and str(row.get("locator", "")).startswith("lines.txt:")
    ]
    if not prospectus_rows:
        return
    payload = _load_json(run_dir / "rows.json", "rows.json missing")
    if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        raise errors.StepFailed("finish", "malformed rows.json")
    metadata = {}
    for row in payload["rows"]:
        if isinstance(row, dict) and isinstance(row.get("id"), str):
            metadata[row["id"]] = row
    for csv_row in prospectus_rows:
        row_id = str(csv_row.get("id"))
        source = metadata.get(row_id)
        if source is None:
            raise errors.StepFailed(
                "finish", "prospectus row {0} missing from rows.json".format(row_id)
            )
        try:
            lines_ref = int(str(csv_row["locator"]).split(":", 1)[1])
        except (KeyError, ValueError):
            raise errors.StepFailed(
                "finish", "prospectus row {0} has invalid locator".format(row_id)
            )
        checked_row = {
            "id": row_id,
            "kind": "text",
            "file": csv_row.get("source"),
            "lines_ref": lines_ref,
            "quote": csv_row.get("quote"),
            "printed": source.get("printed"),
            "scale": source.get("scale"),
            "value": csv_row.get("value"),
            "column": source.get("column"),
            "passage_id": source.get("passage_id"),
        }
        ok, reason = cite.check_text(checked_row, run_dir)
        if not ok:
            raise errors.StepFailed(
                "finish", "prospectus row {0}: {1}".format(row_id, reason)
            )


def _cmhc_request(run_dir: Path, data_rows: list[dict], request: dict) -> dict:
    market_rows = [row for row in data_rows if row.get("kind") == "cell"]
    if not market_rows:
        return dict(request, _cmhc_applies=False)
    source = market_rows[0].get("source")
    try:
        workbook = cite.case_path(run_dir, source)
        summary = cmhc.summary(cmhc.cells(workbook, run_dir))
    except (OSError, ValueError, KeyError) as exc:
        raise errors.StepFailed("finish", str(exc))
    payload = {"latest_period": summary["latest_period"], "_cmhc_applies": True}
    for key in ("one_bed_rent", "two_bed_rent", "total_vacancy"):
        payload[key] = summary[key]["id"]
    return dict(request, _cmhc_summary=payload)


def _utc(now) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _city_slug(city: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", str(city)).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")


def _safe_component(value) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(value)) or "unknown"


def _archive_id(mode: str, request: dict, data_rows: list[dict]) -> str:
    if mode == "loan":
        asset = str(request.get("asset") or "")
        if asset.upper().startswith("L"):
            asset = asset[1:]
        return "{0}_L{1}".format(
            _safe_component(request.get("cik") or "unknown"), _safe_component(asset)
        )
    if mode == "property":
        city = request.get("city")
        if not city:
            row = next((row for row in data_rows if row.get("id") == "prop_city"), None)
            city = row.get("quote") if row else ""
        return "property_" + (_city_slug(city or "") or "unknown")
    if mode == "watch":
        return "watch_{0}".format(_safe_component(request.get("cik") or "unknown"))
    return "market_" + (_city_slug(request.get("city") or "") or "unknown")


def _archive_target(request: dict, data_rows: list[dict], now) -> Path:
    mode = str(request.get("mode") or "")
    stamp = _utc(now).strftime("%Y-%m-%d_%H%M%SZ")
    base = "{0}_{1}".format(stamp, _archive_id(mode, request, data_rows))
    runs_dir = paths.runs_dir()
    runs_dir.mkdir(parents=True, exist_ok=True)
    target = runs_dir / base
    suffix = 2
    while target.exists():
        target = runs_dir / "{0}-{1}".format(base, suffix)
        suffix += 1
    return target


def _archive(run_dir: Path, target: Path) -> Path:
    shutil.copytree(run_dir, target)
    return target


def _summary(mode: str, checked: dict, calcs_rows: list[dict], archive: Path, prefix: str) -> list[str]:
    by_id = {row.get("id"): row for row in calcs_rows}
    fallback_count = sum(
        1 for row in calcs_rows if str(row.get("policy_line") or "") == "fallback"
    )
    lines = [
        "outputs: run/data.csv, run/calcs.csv, run/handoff.md",
        "archive: runs/{0}/".format(archive.name),
        "rows kept: {0}, set aside: {1}".format(
            len(checked.get("kept") or []), len(checked.get("set_aside") or [])
        ),
        "fallbacks: {0}".format(fallback_count),
    ]
    if mode in ("loan", "property"):
        outcome_id = prefix + "_outcome"
        rule_id = prefix + "_rule_line"
        outcome = by_id.get(outcome_id, {}).get("note")
        rule_line = by_id.get(rule_id, {}).get("value")
        if not outcome or rule_line in (None, ""):
            raise errors.StepFailed("finish", "verdict missing")
        lines.append("verdict: {0} (rule line {1})".format(outcome, rule_line))
    elif mode == "watch":
        prefixes = sorted({
            row_id[:-len("_outcome")]
            for row_id in by_id
            if isinstance(row_id, str) and row_id.endswith("_outcome")
        })
        for prefix in prefixes:
            outcome = by_id.get(prefix + "_outcome", {}).get("note")
            rule_line = by_id.get(prefix + "_rule_line", {}).get("value")
            if not outcome or rule_line in (None, ""):
                raise errors.StepFailed("finish", "verdict missing")
            lines.append("verdict {0}: {1} (rule line {2})".format(
                prefix, outcome, rule_line
            ))
    elif mode == "market":
        lines.append("verdict: none (market exhibit)")
    else:
        raise errors.StepFailed("finish", "unknown mode: {0}".format(mode))
    return lines


def _calc_currency(mode: str, data_rows: list[dict]) -> str:
    if mode == "property":
        row = next((item for item in data_rows if item.get("id") == "prop_currency"), None)
        return str(row.get("quote") or "") if row else ""
    return "USD"


def _set_calc_units(calcs: list[dict], currency: str) -> None:
    for row in calcs:
        value = row.get("value")
        row["unit"] = (
            units.calc_unit(str(row.get("id", "")), currency)
            if value is not None and value != ""
            else ""
        )


def run(now=None) -> None:
    run_dir = paths.run_dir()
    request = _load_json(run_dir / "request.json", "request.json missing")
    manifest = _load_json(run_dir / "sources" / "manifest.json", "manifest.json missing")
    checked = _load_json(run_dir / "checked.json", "checked.json missing")
    if not isinstance(request, dict) or not isinstance(manifest, dict) or not isinstance(checked, dict):
        raise errors.StepFailed("finish", "malformed run metadata")
    mode = str(request.get("mode") or "")
    if mode not in COMPUTE or mode not in RENDERERS:
        raise errors.StepFailed("finish", "unknown mode: {0}".format(mode))
    if not (run_dir / "data.csv").is_file():
        raise errors.StepFailed("finish", "data.csv missing")
    data_rows = load_rows(run_dir / "data.csv")
    _recheck_prospectus(run_dir, data_rows)
    pol = policy.load()
    request = dict(request)
    request["_set_aside"] = list(checked.get("set_aside") or [])
    request["_fallbacks"] = list(manifest.get("fallbacks") or [])
    request["_abs_file_dates"] = dict(manifest.get("abs_filing_dates") or {})
    request["_no_prospectus"] = (
        mode == "loan"
        and (
            manifest.get("prospectus") is None
            or "no_prospectus" in set(manifest.get("fallbacks") or [])
        )
    )
    if mode == "property":
        request = _cmhc_request(run_dir, data_rows, request)
    calcs = compute(mode, data_rows, request, pol)
    prefix = _prefix(request) if mode == "loan" else "prop"
    calcs = _merge_rows([calcs, _fallback_rows(request, manifest)])
    _set_calc_units(calcs, _calc_currency(mode, data_rows))
    csv_writer.write_calcs(run_dir / "calcs.csv", calcs)
    data_csv_rows = csv_writer.read_data(run_dir / "data.csv")
    calcs_csv_rows = csv_writer.read_calcs(run_dir / "calcs.csv")
    page = RENDERERS[mode](data_csv_rows, calcs_csv_rows, request)
    (run_dir / "handoff.md").write_text(page, encoding="utf-8")
    problems = handoff.audit(page, data_csv_rows, calcs_csv_rows)
    if problems:
        raise errors.StepFailed("finish", "; ".join(problems))
    (run_dir / "FAILED.md").unlink(missing_ok=True)
    archive = _archive_target(request, data_rows, now)
    summary = _summary(mode, checked, calcs_csv_rows, archive, prefix)
    _archive(run_dir, archive)
    for line in summary:
        print(line)


register_compute("loan", _compute_loan)
register_compute("property", _compute_property)
register("loan", render_loan.render)
register("property", render_property.render)

from . import render_market
from . import render_watch
