#!/usr/bin/env python3
"""Build the offline cache. Maintainer-only; the online form needs a SEC contact."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from crecredit import abs as abs_mod  # noqa: E402
from crecredit import contact, fetch_steps, paths, prospectus, sec_http, trusts  # noqa: E402
from crecredit.errors import StepFailed, UserStop  # noqa: E402

MARKET_NAME = "Synthetic City"
MARKET_SLUG = "synthetic-city"
WORKBOOK_NAME = "cmhc_sample.xlsx"


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise StepFailed("build_cache", "file missing: " + str(path))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise StepFailed("build_cache", "invalid JSON in " + str(path))


def _write_json(path, payload):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _as_json(response):
    try:
        return fetch_steps._as_json(response)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        raise StepFailed("build_cache", "invalid JSON response from SEC") from exc


def _index_url(cik, accession):
    """SEC publishes the directory manifest at index.json, not <accession>-index.json."""
    return "{0}/index.json".format(fetch_steps._edgar_base(cik, accession))


def _reporting_period_end(data):
    text = data.decode("utf-8", errors="replace")
    match = re.search(
        r"<reportingPeriodEndDate>\s*([^<\s]+)\s*</reportingPeriodEndDate>",
        text, re.IGNORECASE,
    )
    if match is None:
        raise StepFailed("build_cache", "reportingPeriodEndDate missing from ABS-EE XML")
    raw = match.group(1).strip()
    try:
        return date.fromisoformat(raw).isoformat()
    except ValueError:
        pass
    try:
        return datetime.strptime(raw, "%m-%d-%Y").date().isoformat()
    except ValueError as exc:
        raise StepFailed(
            "build_cache", "unparseable reportingPeriodEndDate: " + raw
        ) from exc


def _primary_424b2(index):
    """Pick the prospectus document, not the fee exhibit or index pages."""
    items = index.get("directory", {}).get("item", [])
    for item in items:
        if "424b2" in str(item.get("name", "")).lower():
            return str(item["name"])
    return fetch_steps._primary_document(index)


def _select_prospectus(client, cik, name, submissions, when, latest_accession):
    """Select the latest 424B2 under the trust or its depositor, using SEC's manifest."""
    candidates = []
    for entry in fetch_steps._forms_424b2(submissions, when):
        candidates.append((entry["filing_date"], entry["accession"], cik, None))
    depositor = trusts.depositor_cik(client, cik, latest_accession)
    if depositor is not None:
        other = _as_json(client.get(fetch_steps._submissions_url(depositor)))
        token = str(name).strip().split()[-1] if str(name).strip() else ""
        for entry in fetch_steps._forms_424b2(other, when):
            index = _as_json(client.get(_index_url(depositor, entry["accession"])))
            directory = index.get("directory", {})
            title = str(directory.get("title", ""))
            names = " ".join(
                str(item.get("name", "")) for item in directory.get("item", [])
            )
            if token and token.lower() in (title + " " + names).lower():
                candidates.append((
                    entry["filing_date"], entry["accession"], depositor, index,
                ))
    if not candidates:
        return None
    best = max(candidates, key=lambda candidate: (candidate[0], candidate[1]))
    return best[2], best[1], best[3], best[0]


def _cache_dir(value):
    chosen = Path(value) if value else _ROOT / "cache"
    return chosen.resolve()


def _index_path(cache_dir):
    return cache_dir / "index.json"


def _repo_relative(path):
    try:
        return Path(path).resolve().relative_to(_ROOT).as_posix()
    except ValueError:
        return Path(path).name


def _cache_relative(cache_dir, path):
    try:
        return Path(path).resolve().relative_to(cache_dir).as_posix()
    except ValueError:
        return _repo_relative(path)


def _alias_cik(alias):
    aliases = _read_json(paths.data_dir() / "trust_aliases.json")
    wanted = re.sub(r"[\s-]+", "-", str(alias).strip().upper())
    for name, entry in aliases.items():
        if re.sub(r"[\s-]+", "-", str(name).strip().upper()) == wanted:
            return str(int(str(entry["cik"])))
    raise UserStop("Give the trust's SEC name or CIK")


def _rehash(index, cache_dir, extra=None):
    result = {}
    for relative in index.get("sha256", {}):
        actual = cache_dir / relative
        if not actual.is_file():
            actual = _ROOT / relative
        result[relative] = _sha256(actual)
    for relative, actual in (extra or {}).items():
        result[relative] = _sha256(actual)
    index["sha256"] = result
    return index


def _copy_fixtures(cache_dir):
    """Return logical paths for the property answers and the synthetic workbook."""
    logical = {}
    property_dir = cache_dir / "property"
    source_dir = _ROOT / "tests" / "fixtures" / "property" / "int01"
    if source_dir.is_dir():
        property_dir.mkdir(parents=True, exist_ok=True)
        for source in sorted(source_dir.glob("*.json")):
            shutil.copyfile(source, property_dir / source.name)
    for source in sorted(property_dir.glob("*.json")):
        relative = _repo_relative(source) if cache_dir == _ROOT / "cache" \
            else _cache_relative(cache_dir, source)
        logical[relative] = source

    source = _ROOT / "tests" / "fixtures" / "synthetic" / WORKBOOK_NAME
    if source.is_file():
        destination_dir = cache_dir / "market" / "synthetic"
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination = destination_dir / WORKBOOK_NAME
        shutil.copyfile(source, destination)
        relative = _repo_relative(destination) if cache_dir == _ROOT / "cache" \
            else _cache_relative(cache_dir, destination)
        logical[relative] = destination
    return logical


def build_online(alias, as_of, cache_dir):
    """Fetch the three latest ABS-EE files and the latest prospectus from SEC.

    The cache's ``as_of`` is the snapshot date of the reported data: a filing
    is cached when its reportingPeriodEndDate is on or before that date, and
    ``filing_date`` records that period end (with the SEC filing date kept in
    ``sec_filing_date``).  This is what lets offline FETCH select all three
    monthly files at the snapshot date.
    """
    cik = _alias_cik(alias)
    when = date.fromisoformat(as_of)
    client = sec_http.Client(contact.resolve())
    submissions, recent, _ = fetch_steps._online_filings(
        client, cik, date.max.isoformat(), 6
    )
    name = str(submissions.get("name", alias))
    sec_dir = cache_dir / "sec" / cik
    sec_dir.mkdir(parents=True, exist_ok=True)

    downloaded = []
    for filing in recent:
        accession = str(filing["accession"])
        index = _as_json(client.get(_index_url(cik, accession)))
        document = abs_mod.loan_file_name(index)
        data = fetch_steps._as_bytes(
            client.get(fetch_steps._doc_url(cik, accession, document))
        )
        downloaded.append({
            "accession": accession,
            "sec_filing_date": filing["filing_date"].isoformat(),
            "period_end": _reporting_period_end(data),
            "data": data,
        })

    by_period = {}
    for filing in downloaded:
        if filing["period_end"] <= as_of:
            by_period.setdefault(filing["period_end"], []).append(filing)
    selected = []
    duplicates = []
    for period_end in sorted(by_period, reverse=True):
        group = sorted(
            by_period[period_end], key=lambda filing: filing["accession"],
            reverse=True,
        )
        selected.append(group[0])
        for duplicate in group[1:]:
            duplicates.append({
                "accession": duplicate["accession"],
                "duplicate_of": group[0]["accession"],
                "filing_date": period_end,
            })
        if len(selected) == 3:
            break
    if not selected:
        raise StepFailed("build_cache", "no ABS-EE filings for " + as_of)

    filings = []
    written = {}
    for filing in selected:
        relative = "sec/{0}/{1}.xml".format(cik, filing["accession"])
        target = cache_dir / relative
        target.write_bytes(filing["data"])
        written[relative] = target
        filings.append({
            "accession": filing["accession"],
            "filing_date": filing["period_end"],
            "sec_filing_date": filing["sec_filing_date"],
            "file": relative,
        })

    prospectus_path = None
    lines_path = None
    prospectus_filing_date = None
    chosen = _select_prospectus(
        client, cik, name, submissions, when, str(selected[0]["accession"])
    )
    if chosen is not None:
        owner, accession, index, filed = chosen
        if index is None:
            index = _as_json(client.get(_index_url(owner, accession)))
        document = _primary_424b2(index)
        html = fetch_steps._as_bytes(
            client.get(fetch_steps._doc_url(owner, accession, document))
        )
        prospectus_path = "sec/{0}/prospectus.html".format(cik)
        lines_path = "sec/{0}/lines.txt".format(cik)
        (cache_dir / prospectus_path).write_bytes(html)
        lines = prospectus.flatten(html)
        (cache_dir / lines_path).write_text(
            "".join(line + "\n" for line in lines), encoding="utf-8"
        )
        written[prospectus_path] = cache_dir / prospectus_path
        written[lines_path] = cache_dir / lines_path
        prospectus_filing_date = (
            filed.isoformat() if hasattr(filed, "isoformat") else str(filed)
        )

    copied = _copy_fixtures(cache_dir)
    written.update(copied)
    properties = {}
    for relative in copied:
        if "property" in Path(relative).parts:
            properties[Path(relative).stem] = relative

    previous = None
    if _index_path(cache_dir).is_file():
        previous = _read_json(_index_path(cache_dir))
    rows = {}
    if previous is not None:
        rows = dict(previous.get("trusts", {}).get(cik, {}).get("rows", {}))

    index = {
        "cache_date": as_of,
        "trusts": {
            cik: {
                "name": name,
                "filings": filings,
                "duplicates": fetch_steps._normalize_duplicates(duplicates),
                "prospectus": prospectus_path,
                "prospectus_lines": lines_path,
                "prospectus_filing_date": prospectus_filing_date,
                "rows": rows,
            }
        },
        "properties": properties,
        "markets": {},
        "sha256": {},
    }
    def _synthetic_workbook(relative):
        parts = Path(relative).parts
        return "market" in parts and "synthetic" in parts and parts[-1] == WORKBOOK_NAME

    workbook = next(
        (relative for relative in copied if _synthetic_workbook(relative)), None
    )
    if workbook is not None:
        index["markets"][MARKET_SLUG] = {
            "name": MARKET_NAME,
            "workbook": workbook,
            "synthetic": True,
            "country": "Canada",
        }

    if previous is not None:
        for slug, entry in previous.get("markets", {}).items():
            if slug != MARKET_SLUG:
                index["markets"][slug] = entry
        for key, relative in previous.get("properties", {}).items():
            index["properties"].setdefault(key, relative)

    _rehash(index, cache_dir, written)
    _write_json(_index_path(cache_dir), index)
    return index


def add_rows(archive, cache_dir):
    """Add an archive's kept loan rows under the archive trust's cache entry."""
    archive = Path(archive)
    request = _read_json(archive / "request.json")
    rows_payload = _read_json(archive / "rows.json")
    checked = _read_json(archive / "checked.json")
    cik = str(int(str(request["cik"])))
    asset = str(request["asset"])
    kept = set(checked.get("kept", []))
    rows = [row for row in rows_payload.get("rows", []) if row.get("id") in kept]

    index_path = _index_path(cache_dir)
    index = _read_json(index_path)
    entry = index.get("trusts", {}).get(cik)
    if entry is None:
        raise StepFailed("build_cache", "cache trust missing: " + cik)
    relative = "sec/{0}/rows_L{1}.json".format(cik, asset)
    target = cache_dir / relative
    payload = dict(rows_payload)
    payload["rows"] = rows
    _write_json(target, payload)
    entry.setdefault("rows", {})[asset] = relative
    _rehash(index, cache_dir, {relative: target})
    _write_json(index_path, index)
    return index


def _parse_args(argv):
    parser = argparse.ArgumentParser(prog="build_cache.py")
    parser.add_argument("--trust")
    parser.add_argument("--as-of")
    parser.add_argument("--cache-dir")
    parser.add_argument("--add-rows")
    return parser.parse_args(list(argv))


def main(argv=None):
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    cache_dir = _cache_dir(args.cache_dir)
    try:
        if args.add_rows:
            add_rows(args.add_rows, cache_dir)
        else:
            if not args.trust:
                raise UserStop("Give the trust's SEC name or CIK")
            try:
                date.fromisoformat(str(args.as_of))
            except (TypeError, ValueError):
                raise UserStop("--as-of must be a valid YYYY-MM-DD date")
            build_online(args.trust, str(args.as_of), cache_dir)
    except UserStop as exc:
        print(exc.message)
        return 2
    except StepFailed as exc:
        print("FAILED: " + exc.reason, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
