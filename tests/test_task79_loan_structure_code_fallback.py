"""Task 79: missing loanStructureCode in latest filing falls back to earlier fetched filing."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    run_loan_cli,
)
from tests.fixtures.synthetic.rule_c_fixtures import (
    build_multi_month_cache,
    read_calcs,
    read_handoff,
)


class Task79LoanStructureCodeFallbackTests(unittest.TestCase):
    def test_missing_structure_code_in_latest_borrows_from_earlier_filing(self):
        latest_loan = base_loan_fields(
            loanStructureCode=None,
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
        )
        earlier_loan = base_loan_fields(
            loanStructureCode="WL",
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
        )
        prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount="900000",
            mostRecentDebtServiceAmount="500000",
            mostRecentValuationAmount="16000000",
        )
        filings_spec = [
            ("0008880790-26-000003", "2026-10-13", "2026-10-31", [("79", latest_loan, [prop])]),
            ("0008880790-26-000002", "2026-09-13", "2026-09-30", [("79", earlier_loan, [prop])]),
            ("0008880790-26-000001", "2026-08-13", "2026-08-31", [("79", earlier_loan, [prop])]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_multi_month_cache(root, "8880790", "Synthetic Trust Struct79", filings_spec)
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880790", "79")
            self.assertEqual(pf.returncode, 0, pf.stderr)
            self.assertEqual(pc.returncode, 0, pc.stderr)
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(calcs["L79_split"]["note"], "whole loan")
            self.assertEqual(D(calcs["L79_balance"]["value"]), D("10000000"))
            self.assertEqual(D(calcs["L79_ltv"]["value"]), D("10000000") / D("16000000"))
            self.assertEqual(D(calcs["L79_debt_yield"]["value"]), D("900000") / D("10000000"))
            self.assertIn("L79_fallback_loan_structure_code", calcs)
            self.assertEqual(calcs["L79_fallback_loan_structure_code"]["policy_line"], "fallback")
            self.assertIn("loanStructureCode", read_handoff(wdir))


if __name__ == "__main__":
    unittest.main()
