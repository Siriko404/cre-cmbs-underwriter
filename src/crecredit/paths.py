"""Filesystem locations for the working folder, archives and data tables."""

from __future__ import annotations

import os
from pathlib import Path


def skill_root() -> Path:
    return Path(__file__).resolve().parents[2]


def workdir() -> Path:
    configured = os.environ.get("CRE_CREDIT_WORKDIR")
    return Path(configured) if configured else Path.cwd() / "cre-credit"


def run_dir() -> Path:
    return workdir() / "run"


def runs_dir() -> Path:
    return workdir() / "runs"


def cache_dir() -> Path:
    configured = os.environ.get("CRE_CREDIT_CACHE")
    return Path(configured) if configured else skill_root() / "cache"


def data_dir() -> Path:
    return skill_root() / "data"
