"""HTML prospectus flattening and per-loan passage cutting."""

import unittest
from pathlib import Path
from unittest import mock

from crecredit import prospectus

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "prospectus"


def flatten_fixture(name):
    return prospectus.flatten((FIXTURES / name).read_bytes())


class FlattenTests(unittest.TestCase):
    def test_flatten_table_rows(self):
        self.assertEqual(
            prospectus.flatten(b"<tr><td>6</td><td>Office</td></tr>"),
            ["6 | Office"],
        )

    def test_deterministic(self):
        data = (FIXTURES / "mini_424b2.html").read_bytes()
        first = prospectus.flatten(data)
        second = prospectus.flatten(data)
        self.assertEqual(first, second)
        self.assertIn("6 | Office | 1,000,000", first)
        self.assertIn("LOAN #6 Summary", first)


class CutTests(unittest.TestCase):
    def test_cut_own_loan_only(self):
        lines = flatten_fixture("mini_424b2.html")
        text = prospectus.cut(lines, "6")
        self.assertIn("LOAN #6 Summary", text)
        self.assertIn("6 | Office | 1,000,000", text)
        self.assertIn("## P1 (file: sources/prospectus/lines.txt, lines 4-5)", text)
        self.assertIn("## P2 (file: sources/prospectus/lines.txt, lines 11-13)", text)
        self.assertIn("4: LOAN #6 Summary", text)
        self.assertIn("5: Loan 6 is an office property example with an appraised value.", text)
        self.assertIn("11: Loan | Type | Amount", text)
        self.assertIn("13: 6 | Office | 1,000,000", text)
        for absent in (
            "LOAN #5 Summary",
            "LOAN #7 Summary",
            "LOAN #16 Summary",
            "5 | Office | 500,000",
            "7 | Retail | 2,000,000",
            "16 | Warehouse | 3,000,000",
        ):
            self.assertNotIn(absent, text)

    def test_caps_truncate(self):
        lines = ["LOAN #6 Summary"] + ["x" * 100] * 250
        lines += ["ANNEX A", "Loan | Value", "6 | 1"]
        text = prospectus.cut(lines, "6")
        passage = text[text.index("## P1"):text.index("## P2")]
        self.assertLessEqual(len(passage), 8000)
        self.assertTrue(
            passage.startswith(
                "## P1 (file: sources/prospectus/lines.txt, lines 1-74)"
            )
        )
        self.assertIn("[truncated: lines 75-251 omitted]", passage)

    def test_total_cap(self):
        self.assertEqual(prospectus._MAX_TOTAL_CHARS, 150000)
        lines = ["LOAN #6 Summary", "short line", "ANNEX A", "Loan | Value", "6 | 1"]
        with mock.patch.object(prospectus, "_MAX_TOTAL_CHARS", 80):
            text = prospectus.cut(lines, "6")
        self.assertIn("[truncated:", text)
        self.assertLessEqual(len(text), 80)

    def test_custom_file_in_header(self):
        lines = flatten_fixture("mini_424b2.html")
        text = prospectus.cut(lines, "6", file="custom/lines.txt")
        self.assertIn("## P1 (file: custom/lines.txt, lines 4-5)", text)
        self.assertIn("## P2 (file: custom/lines.txt, lines 11-13)", text)

    def test_no_summary_heading(self):
        lines = flatten_fixture("no_summary.html")
        text = prospectus.cut(lines, "6")
        self.assertIn("no summary section found for loan 6", text)
        self.assertIn("6 | Office | 1,000,000", text)
        self.assertNotIn("no annex row found for loan 6", text)

    def test_wrapped_annex_row(self):
        lines = flatten_fixture("wrapped_row.html")
        text = prospectus.cut(lines, "6")
        self.assertIn("6 | Office | 1,000,000", text)
        self.assertIn(" | Main St | 2026-01-01", text)
        self.assertNotIn("7 | Retail | 2,000,000", text)


if __name__ == "__main__":
    unittest.main()
