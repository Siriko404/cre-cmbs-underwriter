"""Evidence writer: counts, case names and pass flags only."""

import json
import os
from pathlib import Path


def write_evidence(name: str, payload: dict) -> Path:
    override = os.environ.get("CRE_CREDIT_EVIDENCE_DIR")
    root = Path(override) if override else Path(__file__).resolve().parents[1] / "evidence"
    target = root / (name + ".json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    return target
