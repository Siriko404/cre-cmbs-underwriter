"""C-SPLIT2: whole_balance_usable says not computed (loan structure code not filed) when split unknown."""

import unittest
from datetime import date

from crecredit import abs as abs_mod, loans
from tests.fixtures.xml.make_xml import make_xml

CODES = abs_mod._load_codes()


class UnknownSplitUsableTests(unittest.TestCase):
    def _run_split(self, loan_dict):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.xml"
            p.write_text(make_xml(loan_dict, [{}], asset_number="17"), encoding="utf-8")
            parsed = loans.parse(p)
            rows = loans.rows_for(p.parent, p.name, "17", parsed["17"])
            return {r["id"]: r for r in loans.split("L17", rows, [], CODES, date(2026, 10, 26))}

    def test_unknown_split_usability_row(self):
        base = {
            "interestOnlyIndicator": "true",
            "scheduledPrincipalAmount": "0",
            "reportPeriodEndScheduledLoanBalanceAmount": "10000000",
            "scheduledPrincipalBalanceSecuritizationAmount": "10000000",
            "originalAmortizationTermNumber": "0",
            "modifiedIndicator": "false",
            "reportPeriodModificationIndicator": "false",
        }
        unknown = self._run_split(base)
        self.assertEqual(unknown["L17_split"]["text"], "not computed (loan structure code not filed)")
        self.assertEqual(unknown["L17_whole_balance_usable"]["text"], "not computed (loan structure code not filed)")
        self.assertIsNone(unknown["L17_whole_balance_usable"]["usable"])

        whole = self._run_split({**base, "loanStructureCode": "WL"})
        self.assertEqual(whole["L17_split"]["text"], "whole loan")
        self.assertTrue(whole["L17_whole_balance_usable"]["usable"])

        split_loan = self._run_split({**base, "loanStructureCode": "A1"})
        self.assertEqual(split_loan["L17_split"]["text"], "split loan")
        self.assertTrue(split_loan["L17_whole_balance_usable"]["usable"])


if __name__ == "__main__":
    unittest.main()
