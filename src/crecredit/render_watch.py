"""Watch-mode monthly computation and Markdown rendering."""

from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import (
    abs as abs_mod,
    cite,
    cre_book,
    cre_decide,
    cre_measures,
    cre_structures,
    errors,
    finish_steps,
    handoff,
    loans,
    paths,
    rows,
)

_LOCATOR_MONTH = re.compile(r"@(\d{6})$")
_MONTH_SUFFIX = re.compile(r"_M(\d{6})$")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_FLAG_ROW = re.compile(r"_F[1-7]_M(\d{6})$")
_LABEL_ROW = re.compile(r"_label_M(\d{6})$")

_FLAG_LABELS = (
    "DSCR below floor",
    "DSCR drop",
    "occupancy drop",
    "maturity near",
    "payment not current",
    "special servicing",
    "modified",
)


def _decimal(value) -> Decimal | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() else None


def _prefix(asset) -> str:
    text = str(asset or "").strip()
    if text.upper().startswith("L"):
        text = text[1:]
    if re.fullmatch(r"\d+", text) is None:
        raise errors.StepFailed("finish", "invalid watch asset: {0}".format(asset))
    return "L" + text


def _prefixes(request: dict) -> list[str]:
    values = request.get("loans") or [request.get("asset")]
    result = []
    for value in values:
        prefix = _prefix(value)
        if prefix not in result:
            result.append(prefix)
    return result


def _groups(data_rows: list[dict], prefix: str) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for row in data_rows:
        if row.get("kind") != "xml":
            continue
        if not str(row.get("id", "")).startswith(prefix + "_"):
            continue
        match = _LOCATOR_MONTH.search(str(row.get("locator", "")))
        if match is None:
            raise errors.StepFailed(
                "finish", "XML month missing for {0}".format(row.get("id", ""))
            )
        groups.setdefault(match.group(1), []).append(row)
    return groups


def _base_id(row_id: str) -> str:
    return _MONTH_SUFFIX.sub("", row_id)


def _period_end(xml_rows: list[dict]):
    row = next(
        (row for row in xml_rows
         if row.get("element") == "reportingPeriodEndDate"),
        None,
    )
    if row is None:
        return None
    return row.get("raw_text") or row.get("quote") or row.get("value")


def _cached_rows(prefix: str) -> list[dict]:
    relative = "sources/rows/rows_{0}.json".format(prefix)
    try:
        path = cite.case_path(paths.run_dir(), relative)
    except ValueError as exc:
        raise errors.StepFailed("finish", str(exc))
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        raise errors.StepFailed(
            "finish", "malformed {0}".format(Path(relative).name)
        ) from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        raise errors.StepFailed(
            "finish", "malformed {0}".format(Path(relative).name)
        )
    result = []
    seen = set()
    for source in payload["rows"]:
        if not isinstance(source, dict) or not isinstance(source.get("id"), str):
            raise errors.StepFailed(
                "finish", "malformed {0}".format(Path(relative).name)
            )
        row_id = source["id"]
        if row_id in seen or not row_id.startswith(prefix + "_"):
            raise errors.StepFailed(
                "finish", "malformed {0}".format(Path(relative).name)
            )
        seen.add(row_id)
        row = dict(source)
        row["kind"] = "text"
        raw_value = row.get("value")
        number = _decimal(raw_value)
        if raw_value not in (None, "") and number is None:
            raise errors.StepFailed(
                "finish", "malformed {0}".format(Path(relative).name)
            )
        row["value"] = number
        result.append(row)
    return result


def _merge(parts: list[list[dict]]) -> list[dict]:
    result: dict[str, dict] = {}
    for part in parts:
        for row in part:
            result[row["id"]] = row
    return list(result.values())


def _share_fallback(prefix: str, month: str, used_original: bool) -> list[dict]:
    if not used_original:
        return []
    return [rows.note(
        prefix + "_fallback_whole_share_M" + month,
        "fallback: whole_share uses whole_original_balance",
        [prefix + "_whole_original_balance"],
        policy_line="fallback",
    )]


def _month_result(prefix: str, month: str, xml_rows: list[dict],
                  text_rows: list[dict], data_rows: list[dict],
                  pol: dict) -> tuple[list[dict], dict, bool, Decimal | None]:
    normalized = []
    source_ids = {}
    for source in xml_rows:
        row = dict(source)
        base = _base_id(str(row["id"]))
        row["id"] = base
        normalized.append(row)
        source_ids[base] = str(source["id"])
    for source in data_rows:
        if source.get("kind") != "xml" and isinstance(source.get("id"), str):
            source_ids[str(source["id"])] = str(source["id"])

    codes = abs_mod._load_codes()
    aggregate = loans.aggregate(prefix, normalized, codes)
    split_rows = loans.split(
        prefix, normalized, normalized + text_rows, codes,
        _period_end(normalized),
    )
    whole_balance, used_original = loans.whole_share(prefix, normalized + text_rows)
    split_row = next(
        (row for row in split_rows if row["id"] == prefix + "_split"), None
    )
    is_split = bool(split_row and split_row.get("split"))
    share = Decimal(1)
    if is_split:
        trust_id = prefix + "_reportPeriodEndScheduledLoanBalanceAmount"
        trust_row = next(
            (row for row in normalized if row["id"] == trust_id), None
        )
        trust_balance = _decimal(trust_row.get("value")) if trust_row else None
        share = (
            whole_balance / trust_balance
            if whole_balance is not None and trust_balance not in (None, 0)
            else None
        )
    annualization = loans.annualization(
        prefix, normalized + aggregate + split_rows + text_rows, share
    )
    status = loans.status(prefix, normalized, codes)
    rate_rows = []
    rate_id = prefix + "_rate"
    rate_source_id = prefix + "_reportPeriodInterestRatePercentage"
    rate_source = next(
        (row for row in normalized if row["id"] == rate_source_id), None
    )
    rate_value = _decimal(rate_source.get("value")) if rate_source else None
    if rate_value is not None:
        rate_rows.append(rows.derived(
            rate_id, rate_value, [rate_source_id], rate_source_id, "ratio"
        ))
    base = normalized + text_rows
    measures = cre_measures.measures(
        prefix, base + aggregate + split_rows + annualization + status,
        pol, "loan",
    )
    structures = cre_structures.structures(
        prefix,
        base + aggregate + split_rows + annualization + status + rate_rows + measures,
        pol,
        "loan",
    )
    calculated = _merge([
        aggregate,
        split_rows,
        _share_fallback(prefix, month, used_original),
        annualization,
        status,
        rate_rows,
        measures,
        structures,
    ])
    calculated_ids = {
        row["id"]: row["id"] + "_M" + month for row in calculated
    }
    id_map = dict(source_ids)
    id_map.update(calculated_ids)
    cached_values = {
        row["id"]: row.get("value") for row in text_rows
        if isinstance(row.get("id"), str)
    }

    def formula_name(match):
        name = match.group(0)
        if name in cached_values and cached_values[name] is not None:
            return rows.fmt_decimal(cached_values[name])
        return id_map.get(name, name)

    def refs_for(values):
        result = []
        for value in values:
            if value in cached_values:
                continue
            mapped = id_map.get(value, value)
            if mapped not in result:
                result.append(mapped)
        return result

    output = []
    for source in calculated:
        row = dict(source)
        row["id"] = calculated_ids[source["id"]]
        if "inputs" in row:
            row["inputs"] = refs_for(row.get("inputs") or [])
        if "refs" in row:
            row["refs"] = refs_for(row.get("refs") or [])
        if row.get("formula"):
            row["formula"] = _NAME.sub(formula_name, row["formula"])
        output.append(row)
    return output, id_map, is_split, whole_balance


def _decision(prefix: str, latest_rows: list[dict], flags: list[dict],
              id_map: dict, pol: dict) -> list[dict]:
    base_rows = []
    for source in latest_rows:
        row = dict(source)
        row["id"] = _base_id(str(row["id"]))
        base_rows.append(row)
    result = cre_decide.decide(prefix, base_rows + flags, pol, "watch")
    output = []
    for source in result:
        row = dict(source)
        row["inputs"] = [
            id_map.get(value, value) for value in row.get("inputs", [])
        ]
        row["refs"] = [
            id_map.get(value, value) for value in row.get("refs", [])
        ]
        output.append(row)
    return output


def compute(data_rows: list[dict], request: dict, pol: dict) -> list[dict]:
    prefixes = _prefixes(request)
    all_groups = {
        prefix: _groups(data_rows, prefix) for prefix in prefixes
    }
    available = sorted({
        month for groups in all_groups.values() for month in groups
    })
    try:
        requested = int(request.get("months", 3))
    except (TypeError, ValueError):
        requested = 3
    result = []
    if len(available) < requested:
        result.append(rows.note(
            "run_fallback_fewer_filings", "fallback: fewer_filings", [],
            policy_line="fallback",
        ))
    for prefix in prefixes:
        groups = all_groups[prefix]
        text_rows = _cached_rows(prefix)
        by_month = {}
        id_maps = {}
        split_seen = False
        split_month = None
        whole_balance = None
        for month in sorted(groups):
            monthly, id_map, is_split, whole_balance = _month_result(
                prefix, month, groups[month], text_rows, data_rows, pol
            )
            by_month[month] = monthly
            id_maps[month] = id_map
            if is_split and split_month is None:
                split_month = month
            split_seen = split_seen or is_split
            result.extend(monthly)
        if groups and split_seen and whole_balance is None:
            split_id = id_maps[split_month].get(prefix + "_split")
            result.append(rows.note(
                prefix + "_fallback_watch_rows",
                "fallback: watch_rows missing for split loan",
                [split_id] if split_id else [],
                policy_line="fallback",
            ))
        rows_by_month = {
            month: list(groups[month]) + by_month[month]
            for month in sorted(groups)
        }
        flags = cre_book.flags(prefix, rows_by_month, pol, "watch")
        result.extend(flags)
        if groups:
            latest = max(groups)
            result.extend(_decision(
                prefix, by_month[latest], flags, id_maps[latest], pol
            ))
        else:
            result.extend(cre_decide.decide(prefix, [], pol, "watch"))
    return result


def _index(data_rows, calcs_rows):
    result = {}
    for row in list(data_rows) + list(calcs_rows):
        if isinstance(row.get("id"), str):
            result[row["id"]] = row
    return result


def _clean(text) -> str:
    return " ".join(str(text).replace("|", "/").splitlines())


def _status(index, row_id):
    row = index.get(row_id)
    if row is None:
        return "not reported"
    text = row.get("note") or row.get("text") or row.get("quote") or "not reported"
    return handoff.cite(_clean(text), row_id)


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


def _rule(index, prefix):
    row_id = prefix + "_rule_line"
    number = _number(index.get(row_id))
    if number is None:
        return "not reported"
    return handoff.cite(str(int(number)), row_id)


def _months(index, prefix):
    months = set()
    for row_id, row in index.items():
        if not str(row_id).startswith(prefix + "_"):
            continue
        match = _FLAG_ROW.search(str(row_id)) or _LABEL_ROW.search(str(row_id))
        if match:
            months.add(match.group(1))
            continue
        match = _LOCATOR_MONTH.search(str(row.get("locator", "")))
        if match:
            months.add(match.group(1))
    return sorted(months)


def _flag_cell(index, prefix, number, month):
    label_id = prefix + "_label_M" + month
    if label_id in index:
        return _status(index, label_id)
    return _status(index, prefix + "_F{0}_M{1}".format(number, month))


def _note_text(row):
    return str(row.get("note") or row.get("text") or "")


def _changed_cell(index, prefix, month):
    label_id = prefix + "_label_M" + month
    if label_id in index:
        return _status(index, label_id)
    ids = [
        prefix + "_F{0}_changed_M{1}".format(number, month)
        for number in range(1, 8)
    ]
    present = [row_id for row_id in ids if row_id in index]
    if not present:
        return "not reported"
    notes = [_note_text(index[row_id]) for row_id in present]
    citations = "".join("[{0}]".format(row_id) for row_id in present)
    if all(note == "not reported" for note in notes):
        return "not reported " + citations
    changed = [
        "F{0}".format(number) for number in range(1, 8)
        if _note_text(index.get(
            prefix + "_F{0}_changed_M{1}".format(number, month), {}
        )) == "changed"
    ]
    if changed:
        return "changed: {0} [{1}]".format(
            ", ".join(changed),
            "][".join(
                row_id for row_id in present
                if _note_text(index[row_id]) == "changed"
            ),
        )
    return "unchanged " + citations


def _table(headers, body):
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in body)
    return lines


def _limits(index, request):
    items = []
    for row_id, row in index.items():
        if row.get("policy_line") == "fallback":
            items.append("- {0}: {1}".format(
                row_id, _clean(row.get("note") or row.get("text") or "")
            ))
    for item in request.get("_set_aside") or []:
        items.append("- Set aside {0}: {1}".format(
            item.get("id", ""), _clean(item.get("reason", ""))
        ))
    return items or ["- None."]


def render(data_rows: list[dict], calcs_rows: list[dict], request: dict) -> str:
    index = _index(data_rows, calcs_rows)
    prefixes = _prefixes(request)
    lines = [
        "# Watch Monitoring",
        "",
        "As-of: {0}".format(request.get("as_of") or "not reported"),
        "",
        "## Monitoring",
    ]
    headers = ["Loan", "Month"] + [
        "F{0} {1}".format(number, label)
        for number, label in enumerate(_FLAG_LABELS, start=1)
    ] + ["Changed since last month", "Latest outcome", "Rule line"]
    body = []
    for prefix in prefixes:
        for month in _months(index, prefix):
            body.append([
                prefix,
                "M" + month,
                *[
                    _flag_cell(index, prefix, number, month)
                    for number in range(1, 8)
                ],
                _changed_cell(index, prefix, month),
                _status(index, prefix + "_outcome"),
                _rule(index, prefix),
            ])
    lines.extend(_table(headers, body))
    lines.extend(["", "## Flag Legend"])
    lines.extend(
        "- F{0}: {1}.".format(number, label)
        for number, label in enumerate(_FLAG_LABELS, start=1)
    )
    lines.extend(["", "## Limits & Fallbacks"])
    lines.extend(_limits(index, request))
    return "\n".join(lines) + "\n"


finish_steps.register_compute("watch", compute)
finish_steps.register("watch", render)
