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
_REPO = Path(__file__).resolve().parents[2]


def check(evidence_dir: Path, pre_run_hash: str, head_hash: str, manifest: dict) -> dict:
    """Check every evidence part, the fixed commit and the Oct-2026 duplicate."""
    failures = []
    passed = 0
    total = 0
    for name in REQUIRED:
        total += 1
        path = Path(evidence_dir) / (name + ".json")
        payload = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        if payload.get("pass") is True:
            passed += 1
        else:
            failures.append(name + " evidence not passing")

    total += 1
    if head_hash == pre_run_hash:
        passed += 1
    else:
        failures.append("pre-run hash mismatch")

    total += 1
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
    parser.add_argument("evidence_dir", help="directory of evidence JSON parts")
    parser.add_argument("pre_run_hash", help="commit hash recorded before the run")
    parser.add_argument("manifest", help="JSON manifest with duplicates")
    args = parser.parse_args(argv)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=str(_REPO),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    result = check(Path(args.evidence_dir), args.pre_run_hash, head, manifest)
    write_evidence("hold01_gate", result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
