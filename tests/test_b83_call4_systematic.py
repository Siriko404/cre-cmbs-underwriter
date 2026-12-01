"""Synthetic regression tests for B Call 4 systematic fixes."""
from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from crecredit import cite, cre_measures, finish_steps, loans, prospectus


class B83Call4SystematicTest(unittest.TestCase):
    def test_cite_tag_regex_does_not_span_newlines(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            src = run / "sources" / "prospectus"
            src.mkdir(parents=True)
            lines = [
                "Footnote: spread < 1.0% applies in year 1",
                "Total | $84,500,000 | $84,500,000 |  |  | ",
                "Footnote: DSCR > 1.25x required",
            ]
            (src / "lines.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
            row = {
                "id": "L13_whole_cutoff_balance",
                "field": "whole_cutoff_balance",
                "file": "sources/prospectus/lines.txt",
                "lines_ref": 2,
                "quote": "Total | $84,500,000 | $84,500,000 |  |  |",
                "printed": "84,500,000",
                "scale": 1,
                "value": 84500000,
                "column": None,
            }
            ok, reason = cite.check_text(row, run)
            self.assertTrue(ok, reason)

    def test_prospectus_alphanumeric_split_note_falls_back_to_base_id(self):
        lines = [
            "Annex A-1",
            "Loan ID Number | Loan / Property Flag | Property Name | City | State | Cut-off Date Balance ($)",
            "10 | Loan | Example Tower | Dallas | TX | 50,000,000",
        ]
        out = prospectus.cut(lines, "10A")
        self.assertIn("Example Tower", out)
        self.assertIn("50,000,000", out)

    def test_balance_absent_when_xml_balance_missing_even_if_prospectus_present(self):
        rows_in = [
            {"id": "L35_split", "kind": "note", "split": None, "text": "not computed (loan structure code not filed)"},
            {"id": "L35_whole_cutoff_balance", "kind": "text", "value": "1640351"},
        ]
        idx = cre_measures.index_rows(rows_in)
        bal = cre_measures._create_balance(idx, "L35", "loan")
        self.assertEqual(bal["kind"], "note")
        self.assertIn("reportPeriodEndScheduledLoanBalanceAmount not filed", bal["text"])

    def test_rate_row_emits_reason_when_missing(self):
        res = finish_steps.rate_row("L35", [])
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["id"], "L35_rate")
        self.assertEqual(res[0]["kind"], "note")
        self.assertIn("reportPeriodInterestRatePercentage not filed", res[0]["text"])

    def test_zero_scheduled_pi_returns_zero_ds_not_missing(self):
        xml_rows = [
            {"id": "L1_paymentFrequencyCode", "kind": "xml", "level": "loan", "element": "paymentFrequencyCode", "raw_text": "1"},
            {"id": "L1_totalScheduledPrincipalInterestDueAmount", "kind": "xml", "level": "loan", "element": "totalScheduledPrincipalInterestDueAmount", "value": Decimal("0.00")},
        ]
        loan, _ = loans._index(xml_rows)
        ds_row, fb = loans._c6_annual_ds("L1", loan, Decimal(1), [], None)
        self.assertEqual(ds_row["kind"], "derived")
        self.assertEqual(ds_row["value"], Decimal(0))
        self.assertIsNotNone(fb)


if __name__ == "__main__":
    unittest.main()
