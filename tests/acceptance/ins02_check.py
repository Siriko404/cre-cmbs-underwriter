"""INS-02: finish-run and control-message evaluator."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tests.evidence import write_evidence

_SETUP_MARKERS = ("skill.md", "install.py", "setup")
_CONTACT_MARKERS = ("sec_contact", "contact.txt", "cre-credit/contact")


def check(runs: list[dict], controls: list[dict]) -> dict:
    """Check three clean finish runs and the two control messages."""
    failures = []
    if len(runs) != 3:
        failures.append("expected 3 runs")
    for run in runs:
        name = str(run.get("name", "?"))
        if run.get("exit_code") != 0:
            failures.append(name + ": exit_code not 0")
        if run.get("manual_edits", 0) != 0:
            failures.append(name + ": manual edits present")
    if len(controls) != 2:
        failures.append("expected 2 controls")
    if controls:
        setup = str(controls[0].get("stdout", "")).casefold()
        if not any(marker in setup for marker in _SETUP_MARKERS):
            failures.append("control 1 setup message missing")
    if len(controls) > 1:
        contact = str(controls[1].get("stdout", "")).casefold()
        if not any(marker in contact for marker in _CONTACT_MARKERS):
            failures.append("control 2 s.4.5 contact message missing")
    return {
        "case": "ins02",
        "runs": len(runs),
        "controls": len(controls),
        "failures": failures,
        "pass": not failures,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs=3, help="three run JSON files")
    parser.add_argument("controls", nargs=2, help="two control JSON files")
    args = parser.parse_args(argv)
    runs = [
        json.loads(Path(path).read_text(encoding="utf-8")) for path in args.runs
    ]
    controls = [
        json.loads(Path(path).read_text(encoding="utf-8"))
        for path in args.controls
    ]
    result = check(runs, controls)
    write_evidence("ins02_check", result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
