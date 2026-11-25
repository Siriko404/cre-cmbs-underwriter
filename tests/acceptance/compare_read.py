"""AI-01 / AI-04: score an agent's prospectus read against the kept rows."""

from __future__ import annotations

import argparse
import json
from decimal import Decimal, DecimalException
from pathlib import Path

from tests.evidence import write_evidence

PASS_RATE = Decimal("0.95")


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _numeric(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (DecimalException, TypeError, ValueError):
        return None


def values_match(left, right):
    a, b = _numeric(left), _numeric(right)
    if a is not None and b is not None:
        return a == b
    if a is None and b is None:
        return left == right
    return False


def score(kept_rows, read):
    """Return match_rate/invented/fields/pass for one agent's read."""
    fields = 0
    matches = 0
    kept_ids = set()
    for row in kept_rows:
        row_id = row.get("id")
        kept_ids.add(row_id)
        fields += 1
        if row_id in read and values_match(row.get("value"), read[row_id]):
            matches += 1
    invented = sum(1 for key in read if key not in kept_ids)
    rate = Decimal(matches) / Decimal(fields) if fields else Decimal(0)
    return {
        "match_rate": float(rate),
        "invented": invented,
        "fields": fields,
        "pass": rate >= PASS_RATE and invented == 0,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kept", help="JSON list of kept rows")
    parser.add_argument("read", help="JSON map of row id to read value")
    parser.add_argument("--agent", default=None, help="AI-04 agent id")
    args = parser.parse_args(argv)
    result = score(_load(args.kept), _load(args.read))
    name = "ai04_model_parity" if args.agent else "ai01_prospectus_read"
    payload = {
        "case": name,
        "fields": result["fields"],
        "match_rate": result["match_rate"],
        "invented": result["invented"],
        "pass": result["pass"],
    }
    if args.agent:
        payload["agent"] = args.agent
    write_evidence(name, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
