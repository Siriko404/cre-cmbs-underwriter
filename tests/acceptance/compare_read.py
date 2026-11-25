"""AI-01 / AI-04: score an agent's prospectus read against the kept rows."""

from __future__ import annotations

import argparse
import json
import re
from datetime import date
from decimal import Decimal, DecimalException
from pathlib import Path

from tests.evidence import evidence_path, write_evidence

PASS_RATE = Decimal("0.95")
AGENTS = ("haiku", "sonnet", "deepseek")
UNSEEN_SET = Path(__file__).with_name("unseen_set.json")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _decimal(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (list, dict)):
        return None
    text = str(value).strip().replace(",", "")
    if not text:
        return None
    try:
        return Decimal(text)
    except (DecimalException, ValueError):
        return None


def _collapse(value):
    return " ".join(str(value).split()).casefold()


def values_match(left, right):
    if left is None or right is None:
        return left is None and right is None
    a, b = _decimal(left), _decimal(right)
    if a is not None and b is not None:
        return a == b
    if _ISO_DATE.match(str(left).strip()) and _ISO_DATE.match(str(right).strip()):
        try:
            return date.fromisoformat(str(left).strip()) == date.fromisoformat(
                str(right).strip()
            )
        except ValueError:
            return False
    return _collapse(left) == _collapse(right)


def _read_map(data):
    if isinstance(data, dict) and isinstance(data.get("loans"), dict):
        result = {}
        for loan_key, fields in data["loans"].items():
            match = re.search(r"(L\d+)$", str(loan_key))
            loan = match.group(1) if match else str(loan_key)
            for field, value in fields.items():
                result[loan + "_" + field] = value
        return result
    return dict(data or {})


def score(kept_rows, read):
    """Return match_rate/invented/fields/pass for one agent's read."""
    fields = 0
    matches = 0
    kept_ids = set()
    for row in kept_rows:
        row_id = row.get("id")
        kept_ids.add(row_id)
        fields += 1
        if row_id in read and values_match(row.get("value"), read[row_id]):
            matches += 1
    invented = sum(1 for key in read if key not in kept_ids)
    rate = Decimal(matches) / Decimal(fields) if fields else Decimal(0)
    return {
        "match_rate": float(rate),
        "invented": invented,
        "fields": fields,
        "pass": rate >= PASS_RATE and invented == 0,
    }


def _loan_of(row_id):
    match = re.search(r"(?:^|_)(L\d+)_", str(row_id))
    return match.group(1) if match else str(row_id)


def _ai04(kept, read, agent):
    loans = list(json.loads(UNSEEN_SET.read_text(encoding="utf-8"))["ai04_loans"])
    kept = [row for row in kept if _loan_of(row.get("id")) in loans]
    read = {key: value for key, value in read.items() if _loan_of(key) in loans}
    result = score(kept, read)
    found = {_loan_of(row.get("id")) for row in kept}
    result["agent"] = agent
    result["loans"] = sorted(found)
    result["pass"] = (
        result["pass"] and found == set(loans) and len(loans) == 3
    )
    return result


def _merge_model_parity(agent, score):
    path = evidence_path("ai04_model_parity")
    existing = {}
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            existing = {}
    agents = dict(existing.get("agents", {}))
    agents[agent] = score
    pinned = sorted(json.loads(UNSEEN_SET.read_text(encoding="utf-8"))["ai04_loans"])
    same_loans = bool(agents) and all(
        sorted(entry.get("loans", [])) == pinned for entry in agents.values()
    )
    complete = all(name in agents for name in AGENTS)
    each_ok = all(
        Decimal(str(entry.get("match_rate", 0))) >= PASS_RATE
        and entry.get("invented") == 0
        and entry.get("pass") is True
        for entry in agents.values()
    )
    payload = {
        "agents": agents,
        "same_loans": same_loans,
        "pass": complete and same_loans and each_ok,
    }
    write_evidence("ai04_model_parity", payload)
    return payload


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kept", help="JSON list of kept rows")
    parser.add_argument("read", help="JSON map of row id to read value")
    parser.add_argument("--agent", default=None, help="AI-04 agent id")
    args = parser.parse_args(argv)
    kept, read = _load(args.kept), _read_map(_load(args.read))
    if args.agent:
        agent = args.agent.casefold()
        if agent not in AGENTS:
            parser.error("agent must be one of: " + ", ".join(AGENTS))
        _merge_model_parity(agent, _ai04(kept, read, agent))
    else:
        result = score(kept, read)
        write_evidence("ai01_prospectus_read", {
            "case": "ai01",
            "fields": result["fields"],
            "match_rate": result["match_rate"],
            "invented": result["invented"],
            "pass": result["pass"],
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
