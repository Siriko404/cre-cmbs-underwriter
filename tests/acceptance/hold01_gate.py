"""HOLD-01 gate: all lane evidence parts, fixed hash and manifest duplicate."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from tests.evidence import write_evidence

REQUIRED = (
    "fetch01", "ai01", "num01", "num02", "num03", "num04", "num05",
    "vrd01", "flg01", "wch01",
)


def check(spec, head=None):
    failures = []
    passed = 0
    total = 0
    for name in REQUIRED:
        total += 1
        path = spec.get("evidence", {}).get(name)
        payload = (
            json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
        )
        if payload.get("pass") is True:
            passed += 1
        else:
            failures.append(name + " evidence not passing")

    total += 1
    actual = head
    if actual is None:
        actual = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(spec.get("repo", ".")),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    if actual == spec.get("pre_run_hash"):
        passed += 1
    else:
        failures.append("pre-run hash mismatch")

    total += 1
    manifest = json.loads(Path(spec["manifest"]).read_text(encoding="utf-8"))
    duplicate_ok = any(
        entry.get("duplicate_of")
        and str(entry.get("filing_date", "")).startswith("2026-10")
        for entry in manifest.get("duplicates", [])
    )
    if duplicate_ok:
        passed += 1
    else:
        failures.append("missing duplicate_of for Oct-2026 filings")

    return {
        "case": "hold01",
        "checks": total,
        "passed": passed,
        "failures": failures,
        "pass": passed == total,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", help="JSON spec with evidence/manifest/pre_run_hash")
    args = parser.parse_args(argv)
    result = check(json.loads(Path(args.spec).read_text(encoding="utf-8")))
    write_evidence("hold01_gate", result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
