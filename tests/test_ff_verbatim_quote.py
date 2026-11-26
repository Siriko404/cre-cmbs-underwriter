"""Tests for F-F: verbatim pipe-preserving quote checking in cite.check_text."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from crecredit import cite


class VerbatimQuotePipeTests(unittest.TestCase):
    LINE = (
        "11 | CREFI | The Westin Book Cadillac | 77,000,000 | 1.78 | 56.6% | "
        "12.7% |  |  |  |  | 82.9% | 192.26 | 159.34 | 11"
    )

    def _run_check(self, quote: str) -> tuple[bool, str]:
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td)
            p = run_dir / "sources" / "prospectus" / "lines.txt"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("header\n" + self.LINE + "\n", encoding="utf-8")
            row = {
                "id": "L11_whole_cutoff_balance",
                "kind": "text",
                "file": "sources/prospectus/lines.txt",
                "lines_ref": 2,
                "quote": quote,
                "printed": "77,000,000",
                "scale": 1,
                "value": Decimal("77000000"),
                "column": None,
            }
            return cite.check_text(row, run_dir)

    def test_missing_empty_cell_pipe_rejected(self):
        missing_pipe = self.LINE.replace("|  |  |  |  |", "|  |  |  |")
        ok, reason = self._run_check(missing_pipe)
        self.assertFalse(ok)
        self.assertIn("differs", reason)

    def test_extra_pipe_rejected(self):
        extra_pipe = self.LINE.replace("|  |  |  |  |", "|  |  |  |  |  |")
        ok, reason = self._run_check(extra_pipe)
        self.assertFalse(ok)
        self.assertIn("differs", reason)

    def test_whitespace_inside_cell_tolerated(self):
        ws_variant = self.LINE.replace("The Westin Book Cadillac", "The  Westin  Book Cadillac")
        ok, reason = self._run_check(ws_variant)
        self.assertTrue(ok, reason)

    def test_exact_quote_accepted(self):
        ok, reason = self._run_check(self.LINE)
        self.assertTrue(ok, reason)


if __name__ == "__main__":
    unittest.main()
