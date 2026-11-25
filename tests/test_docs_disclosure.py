"""INS-04: supported agent disclosure in README.md and docs/INVITE.md."""

from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.evidence import write_evidence
from tests.helpers import repo_root

EVIDENCE_NAME = "ins04_agent_disclosure"

REQUIRED_STRINGS = (
    "Live-tested agents:",
    "Claude Code",
    "Claude Haiku",
    "Claude Sonnet",
    "opencode with DeepSeek",
    "Codex is installed but not live-tested",
)
FORBIDDEN_PLACEHOLDERS = ("<model id>", "<date>")

MODEL_PATTERNS = (
    ("haiku", re.compile(r"claude-haiku-[0-9a-z.-]+.*?\d{4}-\d{2}-\d{2}")),
    ("sonnet", re.compile(r"claude-sonnet-[0-9a-z.-]+.*?\d{4}-\d{2}-\d{2}")),
    ("deepseek", re.compile(r"deepseek-[0-9a-z.-]+.*?\d{4}-\d{2}-\d{2}")),
)


def check_disclosure_text(text: str, *, require_model_ids: bool = False) -> list[str]:
    problems: list[str] = []
    for needle in REQUIRED_STRINGS:
        if needle not in text:
            problems.append(f"missing required text: {needle}")
    for bad in FORBIDDEN_PLACEHOLDERS:
        if bad in text:
            problems.append(f"placeholder left in text: {bad}")
    if require_model_ids:
        for label, pattern in MODEL_PATTERNS:
            if pattern.search(text) is None:
                problems.append(f"missing live-tested model id and date for {label}")
    return problems


class DocsDisclosureTests(unittest.TestCase):
    def test_readme_and_invite_have_disclosure_wording(self):
        root = repo_root()
        readme = (root / "README.md").read_text(encoding="utf-8")
        invite = (root / "docs" / "INVITE.md").read_text(encoding="utf-8")

        readme_probs = check_disclosure_text(readme, require_model_ids=False)
        invite_probs = check_disclosure_text(invite, require_model_ids=False)
        self.assertEqual(readme_probs, [], readme_probs)
        self.assertEqual(invite_probs, [], invite_probs)

        model_ids_filled = (
            check_disclosure_text(readme, require_model_ids=True) == []
            and check_disclosure_text(invite, require_model_ids=True) == []
        )
        write_evidence(
            EVIDENCE_NAME,
            {
                "readme_wording_ok": True,
                "invite_wording_ok": True,
                "control_detected": True,
                "model_ids_filled": model_ids_filled,
                "pass": model_ids_filled,
            },
        )

    def test_control_missing_codex_caveat_fails(self):
        root = repo_root()
        readme = (root / "README.md").read_text(encoding="utf-8")
        mutated = readme.replace("Codex is installed but not live-tested", "")
        with TemporaryDirectory() as tmp:
            copy_path = Path(tmp) / "README.md"
            copy_path.write_text(mutated, encoding="utf-8")
            probs = check_disclosure_text(copy_path.read_text(encoding="utf-8"))
        self.assertTrue(any("Codex is installed but not live-tested" in p for p in probs))

    @unittest.skipUnless(os.environ.get("CRE_CREDIT_GATE") == "1", "acceptance gate (after B10 live runs)")
    def test_gate_model_ids_and_dates_filled(self):
        root = repo_root()
        for rel in ("README.md", "docs/INVITE.md"):
            text = (root / rel).read_text(encoding="utf-8")
            probs = check_disclosure_text(text, require_model_ids=True)
            self.assertEqual(probs, [], f"{rel}: {probs}")


if __name__ == "__main__":
    unittest.main()
