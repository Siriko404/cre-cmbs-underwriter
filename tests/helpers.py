"""Shared helpers for the cre-credit test suite (stdlib only)."""

import os
from contextlib import contextmanager
from pathlib import Path


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


@contextmanager
def temp_workdir():
    """Point CRE_CREDIT_WORKDIR at a fresh temp dir, then restore the env."""
    import tempfile

    key = "CRE_CREDIT_WORKDIR"
    previous = os.environ.get(key)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ[key] = tmp
        try:
            yield Path(tmp)
        finally:
            if previous is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = previous
