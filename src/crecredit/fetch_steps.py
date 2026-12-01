"""FETCH step: resolve arguments, fetch sources and write the current run tree."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
from datetime import date, datetime, timezone
from pathlib import Path

from . import abs as abs_mod
from . import contact, loans, paths, prospectus, property_mode, sec_http, trusts
from .errors import StepFailed, UserStop

FALLBACK_DUPLICATE = "duplicate_accession"
FALLBACK_FEWER = "fewer_filings"
FALLBACK_NO_PROSPECTUS = "no_prospectus"

REQUEST_KEYS = (
    "mode", "trust_input", "trust_name", "cik", "asset", "loans", "months",
    "as_of", "offline", "city", "workbook", "answers",
)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UserStop(message)


def _parse_asset(raw):
    text = str(raw).strip()
    if text[:1] in ("L", "l"):
        text = text[1:]
    if not text:
        raise UserStop("Missing asset number.")
    return text


def _parse_loans(raw):
    parts = [part.strip() for part in str(raw).split(",")]
    items = []
    for part in parts:
        if not part:
            continue
        asset = _parse_asset(part)
        if asset not in items:
            items.append(asset)
    if not items or len(items) > 50:
        raise UserStop("--loans must contain 1 to 50 assets")
    return items


def _parse_months(raw):
    try:
        months = int(str(raw).strip())
    except (TypeError, ValueError):
        raise UserStop("--months must be an integer from 1 to 12")
    if not 1 <= months <= 12:
        raise UserStop("--months must be an integer from 1 to 12")
    return months


def _parse_args(argv):
    parser = _Parser(prog="fetch.py", add_help=True)
    commands = parser.add_subparsers(dest="mode", required=True)

    loan = commands.add_parser("loan")
    loan.add_argument("trust")
    loan.add_argument("asset")
    loan.add_argument("--as-of")
    loan.add_argument("--offline", action="store_true")

    prop = commands.add_parser("property")
    prop.add_argument("--answers")
    prop.add_argument("--workbook")
    prop.add_argument("--as-of")
    prop.add_argument("--offline", action="store_true")

    watch = commands.add_parser("watch")
    watch.add_argument("trust")
    watch.add_argument("--loans", required=True)
    watch.add_argument("--months", default="3")
    watch.add_argument("--as-of")
    watch.add_argument("--offline", action="store_true")

    market = commands.add_parser("market")
    market.add_argument("city")
    market.add_argument("--workbook")
    market.add_argument("--offline", action="store_true")

    args = parser.parse_args(list(argv))
    if args.mode == "loan":
        args.asset = _parse_asset(args.asset)
    if args.mode == "watch":
        args.loans = _parse_loans(args.loans)
        args.months = _parse_months(args.months)
    return args


def _as_utc(now):
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def _stamp(now):
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(path, reason):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise StepFailed("fetch", reason)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise StepFailed("fetch", "invalid JSON in " + str(path))


def _load_cache(required=True):
    index = paths.cache_dir() / "index.json"
    if not required and not index.is_file():
        return None
    return _read_json(index, "cache index missing: index.json")


def _cache_date(cache):
    value = str(cache.get("cache_date", ""))
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise StepFailed("fetch", "invalid cache date: " + value)


def _resolve_as_of(raw, offline, cache, now):
    if raw is None:
        if offline and cache is not None:
            return _cache_date(cache).isoformat()
        return now.date().isoformat()
    try:
        parsed = date.fromisoformat(str(raw))
    except ValueError:
        raise UserStop("--as-of must be a valid YYYY-MM-DD date")
    if offline and cache is not None and parsed > _cache_date(cache):
        raise UserStop(
            "--as-of {0} is later than offline cache date {1}.".format(
                parsed.isoformat(), _cache_date(cache).isoformat()
            )
        )
    return parsed.isoformat()


def _preserve_run(args):
    run = paths.run_dir()
    preserved = {}
    if args.mode == "property" and getattr(args, "answers", None) is None:
        rows_file = run / "rows.json"
        if not rows_file.is_file():
            raise UserStop(
                "No interview answers found: run the property interview first "
                "(rows.json missing)."
            )
        preserved["run/rows.json"] = rows_file.read_bytes()
    elif args.mode == "watch":
        rows_dir = run / "sources" / "rows"
        if rows_dir.is_dir():
            for path in sorted(rows_dir.glob("*.json")):
                preserved["run/sources/rows/" + path.name] = path.read_bytes()
    if run.exists():
        shutil.rmtree(run)
    run.mkdir(parents=True, exist_ok=True)
    for relative, data in preserved.items():
        _write_relative(relative, data)


def _write_relative(relative, data):
    path = paths.workdir() / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _write_text(relative, text):
    return _write_relative(relative, text.encode("utf-8"))


def _write_json(relative, payload):
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    return _write_text(relative, text)


def _request(args, as_of, resolved):
    payload = {key: None for key in REQUEST_KEYS}
    payload["mode"] = args.mode
    payload["as_of"] = as_of
    payload["offline"] = bool(args.offline)
    payload["workbook"] = getattr(args, "workbook", None)
    payload["answers"] = getattr(args, "answers", None)
    if args.mode in ("loan", "watch"):
        payload["trust_input"] = args.trust
    if args.mode == "loan":
        payload["asset"] = args.asset
    if args.mode == "watch":
        payload["loans"] = list(args.loans)
        payload["months"] = args.months
    if args.mode == "market":
        payload["city"] = args.city
    if args.mode == "property":
        answers_path = args.answers or paths.run_dir() / "rows.json"
        reason = (
            "answers file missing: " + str(answers_path)
            if args.answers else "rows.json missing"
        )
        payload["city"] = _answers_of(_read_json(answers_path, reason)).get("city")
    if resolved is not None:
        payload["trust_name"], payload["cik"] = resolved
    return payload


def _answers_of(payload):
    if isinstance(payload, dict) and isinstance(payload.get("answers"), dict):
        return payload["answers"]
    return payload if isinstance(payload, dict) else {}


def _normalize_key(text):
    return re.sub(r"[\s-]+", "-", str(text).strip().upper())


def _offline_cik(text, cache):
    raw = str(text).strip()
    if "=" in raw:
        name_part, cik_part = raw.split("=", 1)
        if name_part.strip() and cik_part.strip().isdigit() and 1 <= len(cik_part.strip()) <= 10:
            return str(int(cik_part.strip()))
    if raw.isdigit() and 1 <= len(raw) <= 10:
        return str(int(raw))
    aliases = _read_json(paths.data_dir() / "trust_aliases.json", "trust aliases missing")
    key = _normalize_key(raw)
    for alias, entry in aliases.items():
        if _normalize_key(alias) == key:
            return str(int(str(entry["cik"])))
    if " " not in raw:
        raise UserStop("Give the trust's SEC name or CIK")
    names = cache.get("trusts", {})
    exact = [
        cik for cik, entry in names.items()
        if str(entry.get("name", "")).lower() == raw.lower()
    ]
    if len(exact) == 1:
        return exact[0]
    partial = [
        cik for cik, entry in names.items()
        if raw.lower() in str(entry.get("name", "")).lower()
    ]
    if len(partial) == 1:
        return partial[0]
    if len(partial) > 1:
        lines = ["Multiple SEC trusts match '{0}':".format(raw)]
        lines.extend(
            "{0} (CIK {1})".format(names[cik].get("name", ""), cik)
            for cik in partial
        )
        lines.append("Rerun with the exact CIK or NAME=CIK.")
        raise UserStop("\n".join(lines))
    raise UserStop(
        "No SEC entity matched '{0}'. Provide the trust's SEC CIK or exact "
        "SEC name.".format(raw)
    )


def _cached_trust(text, cache):
    trusts_map = cache.get("trusts", {})
    cik = _offline_cik(text, cache)
    if cik not in trusts_map:
        raise UserStop(
            "Offline cache does not contain '{0}'. Cached cases: {1}.".format(
                text, ", ".join(sorted(trusts_map))
            )
        )
    return trusts_map[cik]


def _resolve_trust(text, client, cache):
    if cache is not None:
        name = str(_cached_trust(text, cache).get("name", ""))
        cik = _offline_cik(text, cache)
        print("trust: {0} = {1}, CIK {2}".format(text, name, cik))
        return name, cik
    return trusts.resolve(text, client)


def _cache_entry(cache, cik):
    if cache is None:
        return None
    return cache.get("trusts", {}).get(cik)


def _as_json(response, url):
    try:
        if isinstance(response, (bytes, bytearray)):
            return json.loads(response.decode("utf-8"))
        if isinstance(response, str):
            return json.loads(response)
        if hasattr(response, "read"):
            raw = response.read()
            if isinstance(raw, (bytes, bytearray)):
                return json.loads(raw.decode("utf-8"))
            return json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise StepFailed("fetch", "SEC returned non-JSON for " + url)
    return response


def _as_bytes(response):
    if isinstance(response, (bytes, bytearray)):
        return bytes(response)
    if isinstance(response, str):
        return response.encode("utf-8")
    if hasattr(response, "read"):
        raw = response.read()
        return raw if isinstance(raw, bytes) else str(raw).encode("utf-8")
    raise StepFailed("fetch", "unexpected HTTP response")


def _submissions_url(cik):
    return "https://data.sec.gov/submissions/CIK{0}.json".format(str(cik).zfill(10))


def _shard_url(name):
    return "https://data.sec.gov/submissions/" + str(name)


def _edgar_base(cik, accession):
    return "https://www.sec.gov/Archives/edgar/data/{0}/{1}".format(
        int(cik), str(accession).replace("-", "")
    )


def _index_url(cik, accession):
    return "{0}/index.json".format(_edgar_base(cik, accession))


def _doc_url(cik, accession, name):
    return "{0}/{1}".format(_edgar_base(cik, accession), name)


def _new_manifest(now):
    return {
        "files": [],
        "fetched_utc": _stamp(now),
        "duplicates": [],
        "fallbacks": [],
        "prospectus": None,
        "prospectus_filing_date": None,
    }


def _add_file(manifest, relative, url, data):
    _write_relative(relative, data)
    manifest["files"].append({
        "path": relative,
        "url": url,
        "sha256": hashlib.sha256(data).hexdigest(),
    })
    return paths.workdir() / relative


def _resolve_cache_file(relative):
    if ".." in Path(relative).parts:
        raise StepFailed("fetch", "cache path not allowed: " + relative)
    direct = (paths.cache_dir() / relative).resolve()
    if direct.is_file():
        return direct
    alternate = (paths.skill_root() / relative).resolve()
    if alternate.is_file():
        return alternate
    raise StepFailed("fetch", "cache file missing: " + relative)


def _cached_bytes(cache, relative):
    data = _resolve_cache_file(relative).read_bytes()
    expected = cache.get("sha256", {}).get(relative)
    if expected is not None and hashlib.sha256(data).hexdigest() != str(expected):
        raise StepFailed("fetch", "cache file corrupted: " + relative)
    return data


def _as_of_date(as_of):
    return date.fromisoformat(str(as_of))


def _normalize_duplicates(raw):
    result = []
    for item in raw:
        entry = dict(item)
        filed = entry.get("filing_date")
        if hasattr(filed, "isoformat"):
            entry["filing_date"] = filed.isoformat()
        result.append(entry)
    return result


def _offline_filings(entry, as_of, months):
    filings = entry.get("filings", [])
    submissions = {"filings": {"recent": {
        "accessionNumber": [item["accession"] for item in filings],
        "form": ["ABS-EE"] * len(filings),
        "filingDate": [item["filing_date"] for item in filings],
    }}}
    selected, duplicates = abs_mod.loan_filings(
        submissions, _as_of_date(as_of), months
    )
    return selected, duplicates


def _online_filings(client, cik, as_of, months):
    url = _submissions_url(cik)
    submissions = _as_json(client.get(url), url)

    def load_shard(name):
        shard = _shard_url(name)
        return _as_json(client.get(shard), shard)

    selected, duplicates = abs_mod.loan_filings(
        submissions, _as_of_date(as_of), months, load_shard=load_shard,
    )
    return submissions, selected, duplicates


def _fetch_abs(manifest, selected, cik, client, cache, entry):
    cached = {item["accession"]: item for item in entry.get("filings", [])} if entry else {}
    latest = None
    for filing in selected:
        accession = filing["accession"]
        relative = "run/sources/abs/{0}.xml".format(accession)
        if cache is not None:
            source = cached[accession]["file"]
            data = _cached_bytes(cache, source)
            url = "cache:" + source
        else:
            current = _index_url(cik, accession)
            index = _as_json(client.get(current), current)
            name = abs_mod.loan_file_name(index)
            url = _doc_url(cik, accession, name)
            data = _as_bytes(client.get(url))
        path = _add_file(manifest, relative, url, data)
        filed = filing.get("filing_date")
        manifest.setdefault("abs_filing_dates", {})[accession] = (
            filed.isoformat() if hasattr(filed, "isoformat")
            else str(filed) if filed is not None else None
        )
        if latest is None:
            latest = path
    return latest


def _check_assets(path, assets, accession, filing_date):
    available = sorted(str(key) for key in loans.parse(path))
    for asset in assets:
        if asset not in available:
            raise UserStop(
                "Asset '{0}' not found in latest ABS-EE filing ({1}, {2}). "
                "Available assets: {3}.".format(
                    asset, accession,
                    filing_date.isoformat() if hasattr(filing_date, "isoformat")
                    else str(filing_date),
                    ", ".join(available),
                )
            )
    return available


def _collect_424b_section(section, as_of, wanted_forms):
    if not isinstance(section, dict):
        return []
    accessions = section.get("accessionNumber", []) or []
    forms = section.get("form", []) or []
    dates = section.get("filingDate", []) or []
    primaries = section.get("primaryDocument", []) or []
    result = []
    for idx, (accession, form, filed) in enumerate(zip(accessions, forms, dates)):
        if form not in wanted_forms:
            continue
        filed_date = loans.parse_date(str(filed))
        if filed_date is None or filed_date > as_of:
            continue
        primary = primaries[idx] if idx < len(primaries) else None
        result.append({
            "accession": accession,
            "filing_date": filed_date,
            "form": form,
            "primary_document": str(primary).strip() if primary else None,
        })
    return result


def _forms_424b2(submissions, as_of, load_shard=None):
    filings_root = submissions.get("filings", {}) if isinstance(submissions, dict) else {}
    recent = filings_root.get("recent", {})
    found = _collect_424b_section(recent, as_of, ("424B2",))
    if not found and load_shard is not None:
        for shard in filings_root.get("files", []) or []:
            shard_name = shard.get("name") if isinstance(shard, dict) else None
            if not shard_name:
                continue
            found.extend(_collect_424b_section(load_shard(shard_name), as_of, ("424B2",)))
            if found:
                break
    if not found:
        found = _collect_424b_section(recent, as_of, ("424B5",))
        if not found and load_shard is not None:
            for shard in filings_root.get("files", []) or []:
                shard_name = shard.get("name") if isinstance(shard, dict) else None
                if not shard_name:
                    continue
                found.extend(_collect_424b_section(load_shard(shard_name), as_of, ("424B5",)))
                if found:
                    break
    return found


def _primary_document(index, preferred=None):
    items = index.get("directory", {}).get("item", [])
    html_items = [
        item for item in items
        if re.search(r"\.html?$", str(item.get("name", "")), re.IGNORECASE)
        and "-index" not in str(item.get("name", "")).lower()
    ]
    if not html_items:
        raise StepFailed("fetch", "no primary document in 424B2 filing")
    if preferred:
        pref_low = str(preferred).strip().lower()
        for item in html_items:
            if str(item.get("name", "")).lower() == pref_low:
                return str(item["name"])
    # Skip XBRL viewer summaries / R*.htm fragments when real HTML docs exist
    non_xbrl = [
        item for item in html_items
        if str(item.get("name", "")).lower() != "filingsummary.htm"
        and not re.fullmatch(r"r\d+\.html?", str(item.get("name", "")), re.IGNORECASE)
    ]
    pool = non_xbrl or html_items
    sized = []
    for pos, item in enumerate(pool):
        raw_size = item.get("size")
        try:
            sz = int(str(raw_size).strip()) if raw_size not in (None, "") else None
        except (TypeError, ValueError):
            sz = None
        if sz is not None:
            sized.append((sz, -pos, str(item["name"])))
    if sized:
        return max(sized)[2]
    return str(pool[0]["name"])


def _select_424b2(client, cik, name, submissions, as_of, latest_accession):
    def load_shard(shard_name):
        shard = _shard_url(shard_name)
        return _as_json(client.get(shard), shard)

    candidates = []
    for entry in _forms_424b2(submissions, as_of, load_shard=load_shard):
        candidates.append((
            entry["filing_date"], entry["accession"], cik, None,
            entry.get("primary_document"),
        ))
    depositor = trusts.depositor_cik(client, cik, latest_accession)
    if depositor is not None:
        other_url = _submissions_url(depositor)
        other = _as_json(client.get(other_url), other_url)
        token = str(name).strip().split()[-1] if str(name).strip() else ""
        for entry in _forms_424b2(other, as_of, load_shard=load_shard):
            current = _index_url(depositor, entry["accession"])
            index = _as_json(client.get(current), current)
            directory = index.get("directory", {})
            title = str(directory.get("title", ""))
            names = " ".join(
                str(item.get("name", "")) for item in directory.get("item", [])
            )
            if token and token.lower() in (title + " " + names).lower():
                candidates.append((
                    entry["filing_date"], entry["accession"], depositor, index,
                    entry.get("primary_document"),
                ))
    if not candidates:
        return None
    best = max(candidates, key=lambda candidate: (candidate[0], candidate[1]))
    return best[2], best[1], best[3], best[0], best[4]


def _write_prospectus(manifest, html, asset, url, filing_date):
    _add_file(manifest, "run/sources/prospectus/prospectus.html", url, html)
    lines = prospectus.flatten(html)
    _write_text(
        "run/sources/prospectus/lines.txt",
        "".join(line + "\n" for line in lines),
    )
    manifest["prospectus"] = "run/sources/prospectus/prospectus.html"
    manifest["prospectus_filing_date"] = (
        filing_date.isoformat() if hasattr(filing_date, "isoformat")
        else str(filing_date) if filing_date is not None else None
    )
    return prospectus.cut(lines, asset, file="sources/prospectus/lines.txt")


def _copy_cached_rows(manifest, cache, entry, assets):
    rows_map = entry.get("rows", {}) if entry else {}
    for asset in assets:
        source = rows_map.get(asset)
        if source is None:
            continue
        data = _cached_bytes(cache, source)
        _add_file(
            manifest, "run/sources/rows/rows_L{0}.json".format(asset),
            "cache:" + source, data,
        )


def _no_filings(name, cik, as_of):
    raise UserStop(
        "No Form ABS-EE filings found for {0} (CIK {1}) on or before {2}. "
        "Form ABS-EE applies to registered CMBS offerings first offered on or "
        "after 2016-11-23 (unverified until R0-3).".format(name, cik, as_of)
    )


def _update_request_parent(effective_asset, drawn_asset, drawn_property):
    req_path = paths.run_dir() / "request.json"
    if not req_path.is_file():
        return
    try:
        req = json.loads(req_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, json.JSONDecodeError):
        return
    req["asset"] = effective_asset
    req["drawn_asset"] = drawn_asset
    if drawn_property:
        req["drawn_property"] = drawn_property
    _write_json("run/request.json", req)


def _walk_statement_window(
    manifest, selected, effective_asset, cik, client, cache, entry,
    submissions, offline, as_of,
):
    """B-BAR C12: if the latest filing lacks a valid operating statement and
    the loan is not in an end state, walk back up to 12 monthly ABS-EE filings
    stopping as soon as a valid statement is found.
    """
    abs_dir = paths.run_dir() / "sources" / "abs"
    fetched_accessions = [f["accession"] for f in selected]
    for idx, acc in enumerate(fetched_accessions):
        xml_path = abs_dir / "{0}.xml".format(acc)
        if not xml_path.is_file():
            continue
        parsed = loans.parse(xml_path)
        obj = parsed.get(effective_asset)
        if obj is None:
            continue
        if idx == 0 and loans.is_end_state(obj):
            return
        if loans.has_valid_statement(obj):
            return

    if offline:
        window, _ = _offline_filings(entry, as_of, 12)
    else:
        def load_shard(shard_name):
            shard = _shard_url(shard_name)
            return _as_json(client.get(shard), shard)
        window, _ = abs_mod.loan_filings(
            submissions, _as_of_date(as_of), 14, load_shard=load_shard,
        )

    seen = set(fetched_accessions)
    valid_count = 0
    for acc in fetched_accessions:
        xp = abs_dir / "{0}.xml".format(acc)
        if xp.is_file() and loans.parse(xp).get(effective_asset) is not None:
            valid_count += 1
    for extra in window:
        if valid_count >= 12:
            break
        acc = extra["accession"]
        if acc in seen:
            continue
        seen.add(acc)
        extra_path = _fetch_abs(manifest, [extra], cik, client, cache, entry)
        if extra_path is None or not extra_path.is_file():
            continue
        parsed = loans.parse(extra_path)
        obj = parsed.get(effective_asset)
        if obj is not None:
            valid_count += 1
            if loans.has_valid_statement(obj):
                return


def loan_mode(args, manifest, client, cache, offline, as_of, resolved):
    name, cik = resolved
    entry = _cache_entry(cache, cik) if offline else None
    if offline:
        selected, duplicates = _offline_filings(entry, as_of, 3)
        submissions = None
    else:
        submissions, selected, duplicates = _online_filings(client, cik, as_of, 3)
    if not selected:
        _no_filings(name, cik, as_of)
    manifest["duplicates"] = _normalize_duplicates(duplicates)
    if duplicates:
        manifest["fallbacks"].append(FALLBACK_DUPLICATE)
    if len(selected) < 3:
        manifest["fallbacks"].append(FALLBACK_FEWER)
    latest = _fetch_abs(manifest, selected, cik, client, cache, entry)
    filing = selected[0]
    _check_assets(latest, [args.asset], filing["accession"], filing["filing_date"])

    # B-BAR C5: resolve portfolio child row 'P-k' through parent 'P'
    parsed_latest = loans.parse(latest)
    effective_asset, drawn_property = loans.resolve_parent_asset(parsed_latest, args.asset)
    if effective_asset != args.asset:
        _update_request_parent(effective_asset, args.asset, drawn_property)

    # B-BAR C12: walk back up to 12 filings if latest lacks a valid statement
    _walk_statement_window(
        manifest, selected, effective_asset, cik, client, cache, entry,
        submissions, offline, as_of,
    )

    if offline:
        source = entry.get("prospectus")
        if source:
            text = _write_prospectus(
                manifest, _cached_bytes(cache, source), effective_asset, "cache:" + source,
                entry.get("prospectus_filing_date"),
            )
        else:
            manifest["fallbacks"].append(FALLBACK_NO_PROSPECTUS)
            text = "no prospectus found\n"
        copy_list = [effective_asset]
        if effective_asset != args.asset and effective_asset not in (entry.get("rows") or {}):
            copy_list.append(args.asset)
        _copy_cached_rows(manifest, cache, entry, copy_list)
    else:
        chosen = _select_424b2(
            client, cik, name, submissions, _as_of_date(as_of),
            filing["accession"],
        )
        if chosen is None:
            manifest["fallbacks"].append(FALLBACK_NO_PROSPECTUS)
            text = "no prospectus found\n"
        else:
            owner, accession, index, filed, preferred_doc = chosen
            if index is None:
                current = _index_url(owner, accession)
                index = _as_json(client.get(current), current)
            document = _primary_document(index, preferred=preferred_doc)
            url = _doc_url(owner, accession, document)
            text = _write_prospectus(
                manifest, _as_bytes(client.get(url)), effective_asset, url, filed
            )
    _write_text("run/passages.md", text)


def watch_mode(args, manifest, client, cache, offline, as_of, resolved):
    name, cik = resolved
    entry = _cache_entry(cache, cik)
    fetch_cache = None
    if offline:
        selected, duplicates = _offline_filings(entry, as_of, args.months)
        fetch_cache = cache
    else:
        _, selected, duplicates = _online_filings(client, cik, as_of, args.months)
    if not selected:
        _no_filings(name, cik, as_of)
    manifest["duplicates"] = _normalize_duplicates(duplicates)
    if duplicates:
        manifest["fallbacks"].append(FALLBACK_DUPLICATE)
    if len(selected) < args.months:
        manifest["fallbacks"].append(FALLBACK_FEWER)
    latest = _fetch_abs(
        manifest, selected, cik, client, fetch_cache, entry if offline else None
    )
    filing = selected[0]
    _check_assets(latest, args.loans, filing["accession"], filing["filing_date"])
    if entry is not None:
        _copy_cached_rows(manifest, cache, entry, args.loans)


def _market_names(cache):
    if cache is not None:
        markets = cache.get("markets", {})
        return [entry.get("name") for entry in markets.values()]
    data = _read_json(
        paths.data_dir() / "cmhc_cities.json", "CMHC city index missing"
    )
    if isinstance(data, list):
        return data
    return data.get("cities", [])


def _find_city(text, entries):
    wanted = str(text).strip().lower()
    if isinstance(entries, dict):
        for slug, entry in entries.items():
            if wanted in (str(slug).lower(), str(entry.get("name", "")).lower()):
                return slug, entry
        return None, None
    for entry in entries:
        name = entry if isinstance(entry, str) else entry.get("name", "")
        if wanted == str(name).lower():
            return None, entry
    return None, None


def _city_message(text, names):
    return (
        "City '{0}' is not in the CMHC Rental Market Survey index. "
        "Covered cities: {1}.".format(text, ", ".join(str(n) for n in names))
    )


def _workbook_copy(manifest, workbook, url, data):
    basename = Path(workbook).name
    return _add_file(
        manifest, "run/sources/cmhc/" + basename, url, data
    )


def property_mode_step(args, manifest, client, cache, as_of):
    answers_path = args.answers or paths.run_dir() / "rows.json"
    reason = (
        "answers file missing: " + str(answers_path)
        if args.answers else "rows.json missing"
    )
    data = _read_json(answers_path, reason)
    answers = _answers_of(data)
    if not isinstance(data, dict):
        raise StepFailed("fetch", "invalid answers: " + str(answers_path))
    if args.answers:
        _write_relative("run/rows.json", Path(answers_path).read_bytes())
    cities = _market_names(cache)
    if not property_mode.cmhc_applies(answers, set(cities)):
        return
    if args.workbook:
        source = Path(args.workbook)
        try:
            content = source.read_bytes()
        except OSError:
            raise StepFailed("fetch", "workbook unreadable: " + args.workbook)
        _workbook_copy(manifest, args.workbook, args.workbook, content)
        return
    city_index = cache.get("markets", {}) if cache is not None else cities
    _, entry = _find_city(answers.get("city"), city_index)
    if entry is None:
        return
    workbook = entry.get("workbook") if isinstance(entry, dict) else None
    if not workbook:
        return
    if cache is not None:
        content = _cached_bytes(cache, workbook)
        url = "cache:" + workbook
    else:
        url = str(entry.get("url", ""))
        content = _as_bytes(client.get(url))
    _workbook_copy(manifest, workbook, url, content)


def market_mode(args, manifest, client, cache, as_of):
    if cache is not None:
        markets = cache.get("markets", {})
        _, entry = _find_city(args.city, markets)
        if entry is None:
            raise UserStop(
                "Offline cache does not contain '{0}'. Cached cases: {1}.".format(
                    args.city, ", ".join(
                        str(item.get("name", "")) for item in markets.values()
                    )
                )
            )
    else:
        cities = _market_names(cache)
        _, entry = _find_city(args.city, cities)
        if entry is None:
            raise UserStop(_city_message(args.city, cities))
    if args.workbook:
        source = Path(args.workbook)
        try:
            content = source.read_bytes()
        except OSError:
            raise StepFailed("fetch", "workbook unreadable: " + args.workbook)
        _workbook_copy(manifest, args.workbook, args.workbook, content)
        return
    workbook = entry.get("workbook") if isinstance(entry, dict) else None
    if not workbook:
        return
    if cache is not None:
        content = _cached_bytes(cache, workbook)
        url = "cache:" + workbook
    else:
        url = str(entry.get("url", ""))
        content = _as_bytes(client.get(url))
    _workbook_copy(manifest, workbook, url, content)


def run(argv, client=None, now=None):
    """Execute the FETCH step; raises UserStop (exit 2) or StepFailed (exit 1)."""
    args = _parse_args(argv)
    instant = _as_utc(now)
    if args.offline:
        cache = _load_cache()
    elif args.mode == "watch":
        cache = _load_cache(required=False)
    else:
        cache = None
    as_of = _resolve_as_of(getattr(args, "as_of", None), args.offline, cache, instant)
    _preserve_run(args)

    effective_client = client
    if effective_client is None:
        if os.environ.get(sec_http.REPLAY_ENV) and not args.offline:
            effective_client = sec_http.client_from_env(None)
        elif args.mode in ("loan", "watch") and not args.offline:
            effective_client = sec_http.Client(contact.resolve())
        else:
            effective_client = sec_http.Client(None)

    resolved = None
    if args.mode in ("loan", "watch"):
        resolved = _resolve_trust(
            args.trust, effective_client, cache if args.offline else None
        )
    _write_json("run/request.json", _request(args, as_of, resolved))

    manifest = _new_manifest(instant)
    if args.mode == "loan":
        loan_mode(
            args, manifest, effective_client, cache, args.offline, as_of, resolved
        )
    elif args.mode == "watch":
        watch_mode(
            args, manifest, effective_client, cache, args.offline, as_of, resolved
        )
    elif args.mode == "property":
        property_mode_step(args, manifest, effective_client, cache, as_of)
    elif args.mode == "market":
        market_mode(args, manifest, effective_client, cache, as_of)
    _write_json("run/sources/manifest.json", manifest)
