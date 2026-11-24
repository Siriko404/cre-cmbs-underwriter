"""Evidence writer: counts, case names and pass flags only."""

import json
from pathlib import Path


def write_evidence(name: str, payload: dict) -> Path:
    root = Path(__file__).resolve().parents[1]
    target = root / "evidence" / (name + ".json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(payload, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    return target
