#!/usr/bin/env python3
"""CHECK step entry point."""

import os
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from crecredit import check_steps, errors, failclosed, paths


def main() -> int:
    run_dir = paths.run_dir()
    run_dir.mkdir(parents=True, exist_ok=True)
    return failclosed.main_wrapper("check", lambda: check_steps.run(), run_dir)


if __name__ == "__main__":
    raise SystemExit(main())
