"""AI-02: detect rows that differ across repeated lane runs."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from tests.evidence import write_evidence


def _row_map(run):
    return {row.get("id"): row for row in run if isinstance(row, dict)}


def _canonical(row):
    return json.dumps(row, sort_keys=True, default=str)


def diff(runs):
    """Return human-readable differences between runs of row dicts."""
    maps = [_row_map(run) for run in runs]
    all_ids = set()
    for row_map in maps:
        all_ids.update(row_map)
    diffs = []
    for row_id in sorted(all_ids, key=lambda value: "" if value is None else str(value)):
        present = [index for index, row_map in enumerate(maps) if row_id in row_map]
        if len(present) != len(maps):
            missing = [index + 1 for index in range(len(maps)) if index not in present]
            diffs.append(
                "{0} missing from run(s): {1}".format(
                    row_id, ",".join(str(number) for number in missing)
                )
            )
            continue
        forms = [_canonical(row_map[row_id]) for row_map in maps]
        if len(set(forms)) > 1:
            diffs.append("{0} differs across runs: {1}".format(row_id, forms))
    return diffs


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", help="JSON list of rows per run")
    args = parser.parse_args(argv)
    runs = [json.loads(Path(path).read_text(encoding="utf-8")) for path in args.runs]
    diffs = diff(runs)
    loans = set()
    for run in runs:
        for row in run:
            match = re.search(r"(?:^|_)(L\d+)_", str(row.get("id")))
            if match:
                loans.add(match.group(1))
    payload = {
        "case": "ai02",
        "runs": len(runs),
        "loans": len(loans),
        "diff_count": len(diffs),
        "fields": [item.split(" ", 1)[0] for item in diffs],
        "pass": not diffs and len(runs) == 3 and len(loans) == 3,
    }
    write_evidence("ai02_repeatability", payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
