"""CHECK step: validate fetched rows and write run/data.csv."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from . import abs as abs_mod
from . import cite, csv_writer, errors, loans, paths, policy, property_mode, rows
from . import cmhc


def _xml_rows_for_run(run_dir: Path, request: dict, xml_cache=None, parsed_files=None):
    asset_str = str(request.get("asset"))
    return _xml_rows_for_asset(
        run_dir, asset_str, request.get("as_of"),
        xml_cache=xml_cache, parsed_files=parsed_files,
    )


def _load_json(path: Path, missing_ok: bool = False):
    if not path.is_file():
        if missing_ok:
            return None
        raise errors.StepFailed("check", "{0} missing".format(path.name))
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        raise errors.StepFailed("check", "malformed {0}".format(path.name))


def _as_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return loans.parse_date(value)


def _current_round(run_dir: Path) -> int:
    checked_path = run_dir / "checked.json"
    if not checked_path.is_file():
        return 0
    try:
        data = json.loads(checked_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return 0
    if not isinstance(data, dict):
        return 0
    value = data.get("round", 0)
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value


def _write_checked(run_dir: Path, payload: dict) -> None:
    (run_dir / "checked.json").write_text(
        json.dumps(payload, default=str), encoding="utf-8"
    )


def _month_str(value) -> str:
    parsed = _as_date(value)
    if parsed is None:
        raise errors.StepFailed("check", "reportingPeriodEndDate is not a date")
    return "{0:04d}{1:02d}".format(parsed.year, parsed.month)


def _row_suffix(month) -> str:
    if month is None:
        return ""
    return "_M" + _month_str(month)


def _decode_coded(asset):
    """Decode every coded field and return entries for the missing row ids."""
    loan = asset.get("loan", {}) if isinstance(asset, dict) else {}
    properties = asset.get("properties", []) if isinstance(asset, dict) else []
    fields = abs_mod._load_codes()["fields"]
    result = []
    containers = [("loan", None, loan)] + [
        ("property", index, prop)
        for index, prop in enumerate(properties) if isinstance(prop, dict)
    ]
    for level, index, container in containers:
        for element, raw in list(container.items()):
            if element not in fields:
                continue
            raw_text = str(raw).strip()
            description = abs_mod.decode(element, raw_text)
            if raw_text:
                result.append((level, index, element, raw_text, description))
    return result


def _xml_unit(element: str) -> str:
    low = element.lower()
    if "code" in low:
        return ""
    if "debtservicecoverage" in element.lower():
        return "x"
    if "percentage" in low:
        return "ratio"
    if "date" in low:
        return ""
    if "amount" in low or "balance" in low or "valuation" in low:
        return "USD"
    return ""


def _xml_rows_for_asset(
    run_dir: Path, asset_str: str, as_of=None, xml_cache=None, parsed_files=None
):
    asset_str = str(asset_str)
    if asset_str.upper().startswith("L"):
        asset_str = asset_str[1:]
    abs_dir = run_dir / "sources" / "abs"
    files = sorted(abs_dir.glob("*.xml"))
    if not files:
        raise errors.StepFailed("check", "no ABS-EE xml files found")
    # Parse all XML files once and determine latest filing by reportingPeriodEndDate first
    raw_docs = []
    for path in files:
        key = path.resolve()
        if parsed_files is not None and key in parsed_files:
            parsed = parsed_files[key]
        else:
            root = cite.load_xml_root(path, xml_cache)
            if root is None:
                raise errors.StepFailed("check", "ABS-EE xml file not readable")
            parsed = loans.parse_root(root)
            if parsed_files is not None:
                parsed_files[key] = parsed
        sample_end = None
        for probe_key in (asset_str,) + tuple(parsed.keys()):
            if probe_key not in parsed:
                continue
            cand = parsed[probe_key].get("loan", {}).get("reportingPeriodEndDate")
            if isinstance(cand, dict):
                cand = cand.get("raw_text", cand)
            if isinstance(cand, str):
                cand = cand.strip()
            dt = _as_date(cand)
            if dt is not None:
                sample_end = dt
                break
        raw_docs.append((path, parsed, sample_end))

    # Identify latest filing by reportingPeriodEndDate (tie-break highest filename)
    latest_doc_idx = 0
    for idx in range(1, len(raw_docs)):
        prev_d = raw_docs[latest_doc_idx][2]
        cur_d = raw_docs[idx][2]
        if cur_d is not None and (prev_d is None or cur_d > prev_d or (cur_d == prev_d and raw_docs[idx][0].name > raw_docs[latest_doc_idx][0].name)):
            latest_doc_idx = idx

    latest_path, latest_parsed, _ = raw_docs[latest_doc_idx]
    resolved_asset, _ = loans.resolve_parent_asset(latest_parsed, asset_str)
    if resolved_asset != asset_str:
        asset_str = resolved_asset
    if asset_str not in latest_parsed:
        available = ", ".join(sorted(latest_parsed.keys()))
        accession = latest_path.stem
        date_str = "" if as_of is None else str(as_of)
        raise errors.UserStop(
            "Asset '{0}' not found in latest ABS-EE filing ({1}, {2}). "
            "Available assets: {3}.".format(
                asset_str, accession, date_str, available
            )
        )

    # Collect filings containing asset_str (skip older filings where asset is absent)
    # and deduplicate by YYYYMM keeping latest end_date / highest accession filename
    by_month = {}
    for doc_idx, (path, parsed, _) in enumerate(raw_docs):
        if asset_str not in parsed:
            if doc_idx == latest_doc_idx:
                available = ", ".join(sorted(parsed.keys()))
                date_str = "" if as_of is None else str(as_of)
                raise errors.UserStop(
                    "Asset '{0}' not found in latest ABS-EE filing ({1}, {2}). "
                    "Available assets: {3}.".format(
                        asset_str, path.stem, date_str, available
                    )
                )
            continue
        asset = parsed[asset_str]
        end_raw = asset.get("loan", {}).get("reportingPeriodEndDate")
        if isinstance(end_raw, dict):
            end_raw = end_raw.get("raw_text", end_raw)
        if isinstance(end_raw, str):
            end_raw = end_raw.strip()
        end_date = _as_date(end_raw)
        if end_date is None:
            raise errors.StepFailed(
                "check", "reportingPeriodEndDate is not a date"
            )
        decoded = _decode_coded(asset)
        mkey = _month_str(end_date)
        existing = by_month.get(mkey)
        if existing is None or (end_date, path.name) > (existing[2], existing[0].name):
            by_month[mkey] = (path, asset, end_date, end_raw, decoded, parsed)

    parsed_list = [by_month[k] for k in sorted(by_month.keys())]
    latest_index = len(parsed_list) - 1

    rel_base = run_dir
    all_rows = []
    file_as_of = {}
    for idx, (path, asset, end_date, end_raw, decoded, parsed_doc) in enumerate(parsed_list):
        rel_path = path.relative_to(run_dir).as_posix()
        month = None if idx == latest_index else end_raw
        suffix = _row_suffix(month)
        generated = loans.rows_for(run_dir, rel_path, asset_str, asset)
        if suffix:
            for row in generated:
                row["id"] = row["id"] + suffix
        present = {row["id"] for row in generated}
        for level, index, element, raw_text, description in decoded:
            if level == "property":
                row_id = "L{0}_P{1}_{2}{3}".format(
                    asset_str, index, element, suffix
                )
            else:
                row_id = "L{0}_{1}{2}".format(asset_str, element, suffix)
            if row_id in present:
                continue
            row = {
                "id": row_id,
                "kind": "xml", "file": rel_path, "asset_number": asset_str,
                "level": level, "element": element, "raw_text": raw_text,
                "value": None, "scale": 1, "decoded": description,
            }
            if level == "property":
                row["property_index"] = index
            generated.append(row)
            present.add(row_id)
        # B-BAR C5 addition / V3-2: collect child P-k valuation dates on latest filing
        if idx == latest_index:
            child_prefix = asset_str + "-"
            for child_key in sorted(parsed_doc.keys()):
                if not child_key.startswith(child_prefix):
                    continue
                child_suffix = child_key[len(child_prefix):]
                if not child_suffix or "-" in child_suffix:
                    continue
                # B-BAR C5: only genuine property-only child rows (no loan-level balance)
                child_loan = parsed_doc[child_key].get("loan") or {}
                if "reportPeriodEndScheduledLoanBalanceAmount" in child_loan:
                    continue
                child_props = parsed_doc[child_key].get("properties") or []
                for p_idx, prop in enumerate(child_props):
                    if not isinstance(prop, dict):
                        continue
                    for element in ("mostRecentValuationDate", "valuationSecuritizationDate"):
                        raw_val = prop.get(element)
                        if raw_val is None or not str(raw_val).strip():
                            continue
                        raw_text = str(raw_val).strip()
                        row_id = "L{0}_child_{1}_P{2}_{3}".format(
                            asset_str, child_suffix, p_idx, element
                        )
                        if row_id in present:
                            continue
                        generated.append({
                            "id": row_id,
                            "kind": "xml",
                            "file": rel_path,
                            "asset_number": child_key,
                            "level": "property",
                            "property_index": p_idx,
                            "element": element,
                            "raw_text": raw_text,
                            "value": None,
                            "scale": 1,
                        })
                        present.add(row_id)
        # fix file field to relative path (rows_for uses passed file)
        for r in generated:
            r["file"] = rel_path
        all_rows.extend(generated)
        as_of_iso = end_date.isoformat()
        file_as_of[rel_path] = (as_of_iso, _month_str(end_date))
    # attach as_of month info via closure later; store on rows? We'll handle in conversion using file_as_of
    return all_rows, file_as_of


def _convert_xml_row(row: dict, asset_str, file_as_of: dict) -> dict:
    asset_str = row.get("asset_number", asset_str)
    element = row.get("element")
    level = row.get("level")
    file = row.get("file")
    as_of_iso, month = file_as_of[file]
    if level == "property":
        index = row.get("property_index")
        locator = "asset={0}/P{1}/{2}@{3}".format(asset_str, index, element, month)
    else:
        locator = "asset={0}/loan/{1}@{2}".format(asset_str, element, month)
    return {
        "id": row.get("id"),
        "value": row.get("value"),
        "unit": _xml_unit(element),
        "class": "filed",
        "source": file,
        "locator": locator,
        "quote": row.get("decoded") or row.get("raw_text", ""),
        "as_of": as_of_iso,
    }


def _prospectus_as_of(run_dir: Path, request: dict, manifest) -> str:
    candidates = []
    if isinstance(manifest, dict):
        candidates.append(manifest.get("prospectus_date"))
        candidates.append(manifest.get("prospectus_filing_date"))
        candidates.append(manifest.get("prospectus_as_of"))
        pros = manifest.get("prospectus")
        if isinstance(pros, dict):
            for key in ("filing_date", "date", "as_of", "reporting_date"):
                candidates.append(pros.get(key))
    for key in ("prospectus_date", "prospectus_filing_date", "prospectus_as_of", "filing_date"):
        candidates.append(request.get(key))
    for c in candidates:
        if c is not None and str(c).strip() != "":
            return str(c)
    return ""


def _loan_mode(run_dir: Path, request: dict, now):
    asset_str = str(request.get("asset"))
    if asset_str.upper().startswith("L"):
        asset_str = asset_str[1:]
    manifest = _load_json(run_dir / "sources" / "manifest.json", missing_ok=True)
    prospectus = None
    if isinstance(manifest, dict):
        prospectus = manifest.get("prospectus")

    # XML rows
    xml_cache: dict = {}
    parsed_files: dict = {}
    xml_rows, file_as_of = _xml_rows_for_run(
        run_dir, request, xml_cache=xml_cache, parsed_files=parsed_files
    )

    # AI rows
    rows_path = run_dir / "rows.json"
    ai_rows_raw = []
    if rows_path.is_file():
        data = _load_json(rows_path, missing_ok=False)
        if not isinstance(data, dict):
            raise errors.StepFailed("check", "malformed rows.json")
        raw = data.get("rows", [])
        if not isinstance(raw, list):
            raise errors.StepFailed("check", "malformed rows.json")
        ai_rows_raw = raw
    else:
        if prospectus is None:
            ai_rows_raw = []
        else:
            raise errors.StepFailed("check", "rows.json missing")

    ai_text_rows = []
    for r in ai_rows_raw:
        if not isinstance(r, dict):
            raise errors.StepFailed("check", "malformed rows.json")
        value = r.get("value")
        if isinstance(value, bool):
            pass
        elif isinstance(value, (int, float)):
            value = Decimal(str(value))
        ai_text_rows.append({
            "id": r.get("id"),
            "kind": "text",
            "file": r.get("file"),
            "lines_ref": r.get("lines_ref"),
            "quote": r.get("quote"),
            "printed": r.get("printed"),
            "scale": r.get("scale"),
            "value": value,
            "column": r.get("column"),
            "passage_id": r.get("passage_id"),
        })

    all_rows = xml_rows + ai_text_rows
    # decode coded fields already done; check rows
    kept_rows, rejected = cite.check_rows(all_rows, run_dir, xml_cache=xml_cache)

    # uncovered lines
    lines_path = run_dir / "sources" / "prospectus" / "lines.txt"
    cited = set()
    for r in kept_rows:
        if r.get("kind") == "text":
            lr = r.get("lines_ref")
            if isinstance(lr, int):
                cited.add(lr)
    # passages.md line numbers
    passages_path = run_dir / "passages.md"
    passage_line_nums = set()
    if passages_path.is_file():
        for line in passages_path.read_text(encoding="utf-8").splitlines():
            # lines in passages.md are like "12: text"
            stripped = line.strip()
            # match leading number followed by colon
            if ":" in stripped:
                head = stripped.split(":", 1)[0].strip()
                if head.isdigit():
                    passage_line_nums.add(int(head))
    uncovered = []
    if lines_path.is_file():
        lines = lines_path.read_text(encoding="utf-8").splitlines()
        for num in sorted(passage_line_nums):
            if not (1 <= num <= len(lines)):
                continue
            content = lines[num - 1]
            is_table = " | " in content
            has_digit = any(ch.isdigit() for ch in content)
            if not (is_table or has_digit):
                continue
            if num in cited:
                continue
            uncovered.append(num)

    new_round = _current_round(run_dir) + 1
    if new_round > 2:
        # should have been caught earlier, but guard
        raise errors.UserStop(
            "CHECK refused: maximum of 2 rounds reached. Fix or remove "
            "remaining rejected rows manually, or restart the run."
        )

    rejected_list = [{"id": r.get("id"), "reason": reason} for r, reason in rejected]

    _write_checked(run_dir, {
        "round": new_round,
        "kept": [r.get("id") for r in kept_rows],
        "set_aside": rejected_list,
        "uncovered_lines": uncovered,
        "warnings": [],
    })

    # round 1 with rejections -> no data.csv
    if new_round == 1 and rejected:
        print("CHECK round 1: {0} kept, {1} rejected; fix rows.json and rerun check once".format(
            len(kept_rows), len(rejected)))
        return

    # write data.csv
    as_of_policy = str(request.get("as_of", ""))
    data_rows = []
    for r in kept_rows:
        if r.get("kind") == "xml":
            data_rows.append(_convert_xml_row(r, asset_str, file_as_of))
        elif r.get("kind") == "text":
            # prospectus row
            lr = r.get("lines_ref")
            locator = "lines.txt:{0}".format(lr)
            pros_as_of = _prospectus_as_of(run_dir, request, manifest)
            # unit
            field = None
            rid = str(r.get("id", ""))
            # derive field from id suffix
            for f in ("whole_cutoff_balance", "whole_original_balance", "dscr_uw_ps",
                      "appraised_value", "appraisal_date", "phase1", "phase2", "pca",
                      "sponsor", "largest_tenant_ps"):
                if rid.endswith("_" + f):
                    field = f
                    break
            if field in ("whole_cutoff_balance", "whole_original_balance", "appraised_value"):
                unit = "USD"
            elif field == "dscr_uw_ps":
                unit = "x"
            else:
                unit = ""
            data_rows.append({
                "id": r.get("id"),
                "value": r.get("value"),
                "unit": unit,
                "class": "filed",
                "source": r.get("file"),
                "locator": locator,
                "quote": r.get("quote", ""),
                "as_of": pros_as_of,
            })
    # policy rows
    try:
        pol = policy.load()
    except Exception:
        pol = {}
    data_rows.extend(policy.data_rows(pol, as_of_policy))

    csv_writer.write_data(run_dir / "data.csv", data_rows)


def _property_mode(run_dir: Path, request: dict, now):
    # load rows.json
    rows_path = run_dir / "rows.json"
    if not rows_path.is_file():
        raise errors.UserStop("No interview answers found: run the property interview first (rows.json missing).")
    data = _load_json(rows_path, missing_ok=False)
    if not isinstance(data, dict):
        raise errors.StepFailed("check", "malformed rows.json")
    answers = data.get("answers")
    if not isinstance(answers, dict):
        answers = data
    confirmed = bool(data.get("confirmed", False))

    as_of_raw = request.get("as_of")
    as_of_date = _as_date(as_of_raw)
    if as_of_date is None:
        as_of_date = date.today()
    as_of_str = as_of_raw if isinstance(as_of_raw, str) else as_of_date.isoformat()

    errors_list, warnings = property_mode.validate(answers, as_of_date)

    interactive = request.get("answers") is None

    new_round = _current_round(run_dir) + 1
    if errors_list:
        # counts as round
        if new_round > 2:
            raise errors.UserStop(
                "CHECK refused: maximum of 2 rounds reached. Fix or remove "
                "remaining rejected rows manually, or restart the run."
            )
        _write_checked(run_dir, {
            "round": new_round,
            "kept": [],
            "set_aside": [],
            "uncovered_lines": [],
            "warnings": warnings,
        })
        msg = "\n".join(errors_list)
        if interactive:
            raise errors.UserStop(msg)
        else:
            raise errors.StepFailed("check", msg)

    # no errors
    echo = property_mode.echo_table(answers)
    print(echo)
    for w in warnings:
        print(w)

    if interactive and not confirmed:
        prompt = "Confirm these user-stated inputs (reply 'confirm' to proceed, or list corrections; one correction pass allowed):"
        print(prompt)
        raise errors.UserStop(prompt)

    # confirmed or --answers: count round
    if new_round > 2:
        raise errors.UserStop(
            "CHECK refused: maximum of 2 rounds reached. Fix or remove "
            "remaining rejected rows manually, or restart the run."
        )
    # CMHC
    cmhc_rows = []
    # find workbook
    workbook_path = None
    if request.get("workbook"):
        candidate = run_dir / str(request.get("workbook"))
        if candidate.is_file():
            workbook_path = candidate
    if workbook_path is None:
        cmhc_dir = run_dir / "sources" / "cmhc"
        if cmhc_dir.is_dir():
            xlsx_files = sorted(cmhc_dir.glob("*.xlsx"))
            if xlsx_files:
                workbook_path = xlsx_files[0]
    if workbook_path is not None:
        try:
            cells_list = cmhc.cells(workbook_path, run_dir)
        except Exception as exc:
            raise errors.StepFailed("check", str(exc))
        # check
        kept_cells, rejected_cells = cite.check_rows(cells_list, run_dir)
        for r in rejected_cells:
            # skip rejected
            pass
        for cell in kept_cells:
            suppressed = bool(cell.get("suppressed"))
            if suppressed:
                locator = "{0}!{1} (suppressed:**)".format(cell.get("sheet"), cell.get("cell"))
            else:
                rel = cell.get("reliability")
                locator = "{0}!{1} (rel:{2})".format(cell.get("sheet"), cell.get("cell"), rel)
            cmhc_rows.append({
                "id": cell.get("id"),
                "value": cell.get("value"),
                "unit": cell.get("unit", ""),
                "class": "market",
                "source": cell.get("file"),
                "locator": locator,
                "quote": cell.get("printed", ""),
                "as_of": as_of_str,
            })

    # data rows
    user_rows = property_mode.data_rows(answers, as_of_str)
    # fix units
    currency = answers.get("currency")
    if not isinstance(currency, str):
        currency = ""
    for r in user_rows:
        rid = r.get("id", "")
        key = rid[len("prop_"):] if rid.startswith("prop_") else rid
        if key in ("annual_gross_rent", "annual_other_income", "annual_operating_expenses",
                   "value", "loan_amount"):
            r["unit"] = currency
        elif key in ("occupancy", "rate"):
            r["unit"] = "ratio"
        elif key == "amortization_years":
            r["unit"] = "years"
        elif key == "size":
            r["unit"] = answers.get("size_unit") or ""

    data_rows = list(user_rows) + cmhc_rows

    # policy rows
    try:
        pol = policy.load()
    except Exception:
        pol = {}
    data_rows.extend(policy.data_rows(pol, as_of_str))

    csv_writer.write_data(run_dir / "data.csv", data_rows)

    _write_checked(run_dir, {
        "round": new_round,
        "kept": [r.get("id") for r in data_rows],
        "set_aside": [],
        "uncovered_lines": [],
        "warnings": warnings,
    })


def _simple_mode(run_dir: Path, request: dict, now, mode: str):
    # watch or market
    as_of_policy = str(request.get("as_of", ""))
    data_rows = []

    if mode == "watch":
        loans = request.get("loans")
        if not loans:
            loans = [request.get("asset")]
        xml_cache: dict = {}
        parsed_files: dict = {}
        xml_rows = []
        file_as_of = None
        for a in loans:
            a_str = str(a)
            if a_str.upper().startswith("L"):
                a_str = a_str[1:]
            rows, fao = _xml_rows_for_asset(
                run_dir, a_str, request.get("as_of"),
                xml_cache=xml_cache, parsed_files=parsed_files,
            )
            xml_rows.extend(rows)
            file_as_of = fao
        kept_rows, rejected = cite.check_rows(xml_rows, run_dir, xml_cache=xml_cache)
        rejected_list = [{"id": r.get("id"), "reason": reason} for r, reason in rejected]
        new_round = _current_round(run_dir) + 1
        if new_round > 2:
            raise errors.UserStop(
                "CHECK refused: maximum of 2 rounds reached. Fix or remove "
                "remaining rejected rows manually, or restart the run."
            )
        _write_checked(run_dir, {
            "round": new_round,
            "kept": [r.get("id") for r in kept_rows],
            "set_aside": rejected_list,
            "uncovered_lines": [],
            "warnings": [],
        })
        for r in kept_rows:
            data_rows.append(_convert_xml_row(r, None, file_as_of))
    else:
        # market: cmhc cells
        workbook_path = None
        if request.get("workbook"):
            candidate = run_dir / str(request.get("workbook"))
            if candidate.is_file():
                workbook_path = candidate
        if workbook_path is None:
            cmhc_dir = run_dir / "sources" / "cmhc"
            if cmhc_dir.is_dir():
                xlsx_files = sorted(cmhc_dir.glob("*.xlsx"))
                if xlsx_files:
                    workbook_path = xlsx_files[0]
        if workbook_path is None:
            raise errors.StepFailed("check", "workbook missing")
        cells_list = cmhc.cells(workbook_path, run_dir)
        kept_cells, rejected = cite.check_rows(cells_list, run_dir)
        for cell in kept_cells:
            suppressed = bool(cell.get("suppressed"))
            if suppressed:
                locator = "{0}!{1} (suppressed:**)".format(cell.get("sheet"), cell.get("cell"))
            else:
                locator = "{0}!{1} (rel:{2})".format(cell.get("sheet"), cell.get("cell"), cell.get("reliability"))
            data_rows.append({
                "id": cell.get("id"),
                "value": cell.get("value"),
                "unit": cell.get("unit", ""),
                "class": "market",
                "source": cell.get("file"),
                "locator": locator,
                "quote": cell.get("printed", ""),
                "as_of": as_of_policy,
            })
        new_round = _current_round(run_dir) + 1
        if new_round > 2:
            raise errors.UserStop(
                "CHECK refused: maximum of 2 rounds reached. Fix or remove "
                "remaining rejected rows manually, or restart the run."
            )
        _write_checked(run_dir, {
            "round": new_round,
            "kept": [r.get("id") for r in data_rows],
            "set_aside": [{"id": r.get("id"), "reason": reason} for r, reason in rejected],
            "uncovered_lines": [],
            "warnings": [],
        })

    # policy rows
    try:
        pol = policy.load()
    except Exception:
        pol = {}
    data_rows.extend(policy.data_rows(pol, as_of_policy))
    csv_writer.write_data(run_dir / "data.csv", data_rows)


def run(now=None) -> None:
    run_dir = paths.run_dir()
    run_dir.mkdir(parents=True, exist_ok=True)
    request = _load_json(run_dir / "request.json", missing_ok=True)
    if not isinstance(request, dict):
        request = {}
    mode = request.get("mode", "loan")

    # third round check
    if _current_round(run_dir) >= 2:
        raise errors.UserStop(
            "CHECK refused: maximum of 2 rounds reached. Fix or remove "
            "remaining rejected rows manually, or restart the run."
        )

    if mode == "loan":
        _loan_mode(run_dir, request, now)
    elif mode == "property":
        _property_mode(run_dir, request, now)
    elif mode in ("watch", "market"):
        _simple_mode(run_dir, request, now, mode)
    else:
        raise errors.StepFailed("check", "unknown mode: {0}".format(mode))
