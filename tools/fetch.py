#!/usr/bin/env python3
"""FETCH step command line entry point."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crecredit import failclosed, fetch_steps, paths  # noqa: E402


def main(argv=None):
    arguments = list(sys.argv[1:] if argv is None else argv)
    return failclosed.main_wrapper(
        "fetch", lambda: fetch_steps.run(arguments), paths.run_dir()
    )


if __name__ == "__main__":
    sys.exit(main())
