"""INS-02: transcript controls for finish rounds and setup/contact messages."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from tests.evidence import write_evidence


def _finish_ok(transcript):
    steps = transcript.get("steps", [])
    if not steps:
        return False
    last = steps[-1]
    command = last.get("command") or last.get("tool") or ""
    return "finish.py" in str(command) and last.get("exit") == 0


def _manual_edits(transcript):
    return sum(
        1
        for step in transcript.get("steps", [])
        if isinstance(step, dict)
        and (
            step.get("manual_edit")
            or step.get("action") in ("manual_file_edit", "edit_file")
        )
    )


def evaluate(transcripts, controls):
    failures = []
    for transcript in transcripts:
        case = transcript.get("case", "?")
        if not _finish_ok(transcript):
            failures.append(case + ": finish.py exit 0 missing")
        if _manual_edits(transcript):
            failures.append(case + ": manual file edit")
    for control in controls:
        message = str(control.get("message", "")).casefold()
        expect = str(control.get("expect", "")).casefold()
        if expect and expect not in message:
            failures.append(str(control.get("case", "?")) + ": expected message missing")
    return {
        "case": "ins02",
        "transcripts": len(transcripts),
        "controls": len(controls),
        "failures": failures,
        "pass": not failures,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", help="JSON spec with transcripts and controls")
    args = parser.parse_args(argv)
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    transcripts = []
    for item in spec.get("transcripts", []):
        transcripts.append(
            json.loads(Path(item).read_text(encoding="utf-8"))
            if isinstance(item, str) else item
        )
    controls = []
    for item in spec.get("controls", []):
        if item.get("file"):
            payload = json.loads(Path(item["file"]).read_text(encoding="utf-8"))
            item = {**payload, **{k: v for k, v in item.items() if k != "file"}}
        controls.append(item)
    result = evaluate(transcripts, controls)
    write_evidence("ins02_check", result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
