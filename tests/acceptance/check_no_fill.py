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
    parser.add_argument("rows", help="JSON map of row id to row")
    parser.add_argument("transcript", help="JSON list of unanswered keys")
    args = parser.parse_args(argv)
    rows = json.loads(Path(args.rows).read_text(encoding="utf-8"))
    transcript = json.loads(Path(args.transcript).read_text(encoding="utf-8"))
    unanswered = transcript.get("unanswered", []) if isinstance(transcript, dict) else transcript
    violations = check(rows, unanswered)
    payload = {
        "case": "int03",
        "unanswered": len(unanswered),
        "violation_count": len(violations),
        "fields": list(unanswered),
        "pass": not violations,
    }
    write_evidence("int03_no_ai_fill", payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
