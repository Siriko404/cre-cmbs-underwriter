"""INT-03: verify no value was injected for a question left unanswered."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tests.evidence import write_evidence


def _rows(rows_json):
    if isinstance(rows_json, dict) and isinstance(rows_json.get("rows"), list):
        return {row.get("id"): row for row in rows_json["rows"]}
    return dict(rows_json)


def check(rows_json, transcript_unanswered):
    """Return one violation per non-empty value on an unanswered key."""
    rows = _rows(rows_json)
    violations = []
    for key in transcript_unanswered:
        for row_id in ("prop_" + str(key), str(key)):
            row = rows.get(row_id)
            if not isinstance(row, dict):
                continue
            if row.get("value") is not None:
                violations.append(
                    "value filled for unanswered key {0} ({1})".format(key, row_id)
                )
    return violations


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pairs", nargs="+", help="rows.json and transcript.json per run")
    args = parser.parse_args(argv)
    if len(args.pairs) % 2:
        parser.error("pass rows.json and transcript.json in pairs")
    total_unanswered = 0
    all_violations = []
    for rows_path, transcript_path in zip(args.pairs[::2], args.pairs[1::2]):
        rows = json.loads(Path(rows_path).read_text(encoding="utf-8"))
        transcript = json.loads(Path(transcript_path).read_text(encoding="utf-8"))
        unanswered = (
            transcript.get("unanswered", [])
            if isinstance(transcript, dict) else transcript
        )
        total_unanswered += len(unanswered)
        all_violations.extend(check(rows, unanswered))
    runs = len(args.pairs) // 2
    payload = {
        "case": "int03",
        "runs": runs,
        "expected_runs": 10,
        "unanswered": total_unanswered,
        "violation_count": len(all_violations),
        "fields": [item.split("key ", 1)[-1].split(" ", 1)[0]
                   for item in all_violations],
        "pass": runs == 10 and not all_violations,
    }
    write_evidence("int03_no_ai_fill", payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
