"""Fail-closed wrapper: FAILED.md template and step exit codes."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .errors import StepFailed, UserStop

OUTPUTS = ("data.csv", "calcs.csv", "handoff.md")


def fail(run_dir: Path, step: str, reason: str, now: datetime | None = None) -> None:
    if now is None:
        now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "FAILED.md").write_text(
        "# FAILED\n- step: {0}\n- reason: {1}\n- utc_time: {2}\n".format(
            step, reason, stamp
        ),
        encoding="utf-8",
    )
    for name in OUTPUTS:
        (run_dir / name).unlink(missing_ok=True)


def main_wrapper(step: str, func: Callable[[], None], run_dir: Path) -> int:
    try:
        func()
    except UserStop as exc:
        print(str(exc))
        return 2
    except StepFailed as exc:
        fail(run_dir, exc.step, exc.reason)
        print("FAILED: " + exc.reason, file=sys.stderr)
        return 1
    except Exception as exc:
        fail(run_dir, step, str(exc))
        print("FAILED: " + str(exc), file=sys.stderr)
        return 1
    return 0
