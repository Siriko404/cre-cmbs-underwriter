"""FETCH-01: verify passages.md files each asset under the correct section."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from tests.evidence import write_evidence


def _loan_token(asset):
    match = re.match(r"^\d+_(L\d+)$", str(asset))
    return match.group(1) if match else str(asset)


def _citation_lines(passages_md, loan):
    pattern = re.compile(r"\[?" + re.escape(loan) + r"_")
    return [
        number
        for number, line in enumerate(passages_md.splitlines(), start=1)
        if pattern.search(line)
    ]


def _in_ranges(number, sections):
    return any(
        int(section["start"]) <= number <= int(section["end"])
        for section in sections
    )


def compare(passages_md, truth):
    """Return assets found and assets whose citations left their sections."""
    found = 0
    wrong = []
    missing = []
    expected_count = 0
    for asset, entry in truth.items():
        expect_found = bool(entry.get("asset_found", True))
        if expect_found:
            expected_count += 1
        lines = _citation_lines(passages_md, _loan_token(asset))
        if not lines:
            if expect_found:
                missing.append(str(asset))
            continue
        found += 1
        sections = entry.get("sections", [])
        if any(not _in_ranges(number, sections) for number in lines):
            wrong.append(str(asset))
    return {
        "assets_found": found,
        "assets_expected": expected_count,
        "wrong_sections": wrong,
        "missing": missing,
        "pass": found == expected_count and not wrong and not missing,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("passages", help="path to passages.md")
    parser.add_argument("truth", help="JSON truth keyed by <trust_cik>_L<a>")
    args = parser.parse_args(argv)
    passages = Path(args.passages).read_text(encoding="utf-8")
    truth = json.loads(Path(args.truth).read_text(encoding="utf-8"))
    result = compare(passages, truth)
    payload = {
        "case": "fetch01",
        "assets": result["assets_expected"],
        "found": result["assets_found"],
        "wrong": len(result["wrong_sections"]),
        "fields": result["wrong_sections"] + result["missing"],
        "pass": result["pass"] and result["assets_expected"] == 10,
    }
    write_evidence("fetch01_passages", payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
