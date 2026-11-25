"""Evidence writer: counts, case names and pass flags only."""

import json
import os
from pathlib import Path


def evidence_path(name: str) -> Path:
    override = os.environ.get("CRE_CREDIT_EVIDENCE_DIR")
    root = Path(override) if override else Path(__file__).resolve().parents[1] / "evidence"
    return root / (name + ".json")


def write_evidence(name: str, payload: dict) -> Path:
    target = evidence_path(name)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    return target
