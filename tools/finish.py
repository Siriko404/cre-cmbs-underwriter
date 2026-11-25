#!/usr/bin/env python3
"""FINISH step command line entry point."""

from __future__ import annotations

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from crecredit import failclosed, finish_steps, paths


def main() -> int:
    run_dir = paths.run_dir()
    run_dir.mkdir(parents=True, exist_ok=True)
    return failclosed.main_wrapper("finish", finish_steps.run, run_dir)


if __name__ == "__main__":
    raise SystemExit(main())
