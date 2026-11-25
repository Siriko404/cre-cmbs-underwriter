"""INS-02: finish-run and control-message evaluator."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tests.evidence import evidence_path, write_evidence

try:
    from crecredit.contact import MESSAGE as CONTACT_MESSAGE
except ImportError:
    CONTACT_MESSAGE = (
        'SEC EDGAR requires a contact header (name and e-mail). '
        'Set SEC_CONTACT or run python3 install.py --contact "Name <email>", '
        'or rerun with --offline.'
    )

_SETUP_MARKERS = ("skill.md", "not installed", "install.py")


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
        if CONTACT_MESSAGE not in str(controls[1].get("stdout", "")):
            failures.append("control 2 s.4.5 contact message missing")
    return {
        "case": "ins02",
        "runs": len(runs),
        "controls": len(controls),
        "failures": failures,
        "pass": not failures,
    }


def write_markdown(result: dict, path: Path) -> None:
    payload = json.dumps(result, sort_keys=True, indent=2)
    path.write_text(
        "# INS-02: Claude Code live runs\n\n"
        "Result: {0}\n\n"
        "Runs: {1}; controls: {2}\n\n"
        "```json\n{3}\n```\n".format(
            "PASS" if result["pass"] else "FAIL",
            result["runs"], result["controls"], payload,
        ),
        encoding="utf-8",
    )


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
    write_markdown(result, evidence_path("ins02_claude_live").with_suffix(".md"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
