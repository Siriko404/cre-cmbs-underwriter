"""B2 / RD-1: synthetic passages.md quote-matching tests (exact kept, altered set aside)."""

from __future__ import annotations

import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from crecredit import check_steps, cite


class Rd1QuoteVerbatimTests(unittest.TestCase):
    LINES = [
        "10 | Synthetic Trust\u00a0Holdings | \u201cNorth\u2019s Plaza\u201d \u2014 Phase\u00a0I | 25,000,000 | 1.65 |  |  | 03/15/2026",
        "Sponsor: Synthetic\u00a0Capital \u2013 First\u00a0Floor \ufb01nance LLC",
        "Appraised Value: $40,000,000 as of",
        "June 30, 2026 (as-is market value).",
        "Loan ID | Property Name | Appraised Value | Phase I Report Date | Phase II Report Date",
        "10 | North Tower | 40,000,000 | 03/15/2026 | NAP",
    ]

    def _setup_run(self, td: str) -> Path:
        run_dir = Path(td)
        lines_path = run_dir / "sources" / "prospectus" / "lines.txt"
        lines_path.parent.mkdir(parents=True, exist_ok=True)
        lines_path.write_text("\n".join(self.LINES) + "\n", encoding="utf-8")
        passage_lines = [
            "## P1 (sources/prospectus/lines.txt lines 1-6)",
            *[f"{i}: {line}" for i, line in enumerate(self.LINES, 1)],
        ]
        (run_dir / "passages.md").write_text("\n".join(passage_lines) + "\n", encoding="utf-8")
        return run_dir

    def _row(self, lines_ref: int, quote: str, printed=None, scale=None, value=None, column=None) -> dict:
        return {
            "id": "L10_sponsor",
            "kind": "text",
            "passage_id": "P1",
            "file": "sources/prospectus/lines.txt",
            "lines_ref": lines_ref,
            "quote": quote,
            "printed": printed,
            "scale": scale,
            "value": value,
            "column": column,
        }

    def test_exact_unicode_and_table_quotes_kept(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = self._setup_run(td)
            # Line 1: NBSP, curly quotes, em-dash, empty table cells
            ok, reason = cite.check_text(
                self._row(1, self.LINES[0], printed="25,000,000", scale=1, value=Decimal("25000000")),
                run_dir,
            )
            self.assertTrue(ok, reason)
            # Line 2: NBSP, en-dash, fi ligature
            ok, reason = cite.check_text(self._row(2, self.LINES[1]), run_dir)
            self.assertTrue(ok, reason)
            # Line 6: annex row with valid column
            ok, reason = cite.check_text(
                self._row(6, self.LINES[5], column="Phase I Report Date"),
                run_dir,
            )
            self.assertTrue(ok, reason)

    def test_joined_across_two_lines_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = self._setup_run(td)
            joined = self.LINES[2] + " " + self.LINES[3]
            ok, reason = cite.check_text(self._row(3, joined), run_dir)
            self.assertFalse(ok)
            self.assertIn("not on stated line", reason)

    def test_changed_dashes_and_curly_quotes_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = self._setup_run(td)
            # Em-dash replaced with ASCII hyphen
            bad_dash = self.LINES[0].replace("\u2014", "-")
            ok, reason = cite.check_text(self._row(1, bad_dash), run_dir)
            self.assertFalse(ok)
            self.assertIn("differs", reason)
            # En-dash replaced with ASCII hyphen
            bad_en = self.LINES[1].replace("\u2013", "-")
            ok, reason = cite.check_text(self._row(2, bad_en), run_dir)
            self.assertFalse(ok)
            self.assertIn("differs", reason)
            # Curly apostrophe replaced with ASCII apostrophe
            bad_curly = self.LINES[0].replace("\u2019", "'")
            ok, reason = cite.check_text(self._row(1, bad_curly), run_dir)
            self.assertFalse(ok)
            self.assertIn("differs", reason)

    def test_ligature_retyped_as_ascii_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = self._setup_run(td)
            bad_lig = self.LINES[1].replace("\ufb01", "fi")
            ok, reason = cite.check_text(self._row(2, bad_lig), run_dir)
            self.assertFalse(ok)
            self.assertEqual(reason, "quote not found")

    def test_merged_word_space_change_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = self._setup_run(td)
            merged = self.LINES[2].replace("Appraised Value", "AppraisedValue")
            ok, reason = cite.check_text(self._row(3, merged), run_dir)
            self.assertFalse(ok)
            self.assertEqual(reason, "quote not found")

    def test_table_cells_reordered_or_trimmed_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            run_dir = self._setup_run(td)
            # Trimmed empty cell pipe
            trimmed = self.LINES[0].replace("|  |  |", "|  |")
            ok, reason = cite.check_text(self._row(1, trimmed), run_dir)
            self.assertFalse(ok)
            self.assertIn("differs", reason)
            # Reordered cells
            reordered = "10 | 40,000,000 | North Tower | 03/15/2026 | NAP"
            ok, reason = cite.check_text(self._row(6, reordered), run_dir)
            self.assertFalse(ok)
            self.assertEqual(reason, "quote not found")


if __name__ == "__main__":
    unittest.main()
