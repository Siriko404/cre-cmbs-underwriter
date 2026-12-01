"""Task 58: portfolio child row P-k resolved through parent P (B-BAR C5)."""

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


class Task58ChildParentTests(unittest.TestCase):
    def test_child_row_resolves_through_parent_loan(self):
        parent_loan = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
            loanStructureCode="WL",
        )
        parent_prop = base_prop_fields(
            1,
            propertyName="Northgate Industrial Portfolio",
            mostRecentNetOperatingIncomeAmount="900000",
            mostRecentDebtServiceAmount="500000",
            mostRecentValuationAmount="16000000",
            mostRecentValuationDate="2026-01-15",
            valuationSecuritizationAmount="15000000",
            netOperatingIncomeSecuritizationAmount="850000",
        )
        # Child row 40-002 holds only property data (no loan balance/rate/structure)
        child_loan = {"reportingPeriodBeginningDate": "2026-10-01"}
        child_prop = {
            "propertyName": "450 Maple Annex",
            "propertyCity": "Synthetic City",
            "propertyState": "OH",
            "propertyTypeCode": "IN",
            "valuationSecuritizationAmount": "7000000",
            "netOperatingIncomeSecuritizationAmount": "400000",
        }
        filings_spec = [
            ("0008880580-26-000003", "2026-10-13", "2026-10-31", [("40", parent_loan, [parent_prop]), ("40-002", child_loan, [child_prop])]),
            ("0008880580-26-000002", "2026-09-13", "2026-09-30", [("40", parent_loan, [parent_prop]), ("40-002", child_loan, [child_prop])]),
            ("0008880580-26-000001", "2026-08-13", "2026-08-31", [("40", parent_loan, [parent_prop]), ("40-002", child_loan, [child_prop])]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_multi_month_cache(root, "8880580", "Synthetic Trust 2026-C5", filings_spec)
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880580", "40-002")
            self.assertEqual(pf.returncode, 0, pf.stderr)
            self.assertEqual(pc.returncode, 0, pc.stderr)
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertIn("L40_balance", calcs)
            self.assertEqual(D(calcs["L40_balance"]["value"]), D("10000000"))
            self.assertEqual(D(calcs["L40_rate"]["value"]), D("0.05"))
            self.assertEqual(D(calcs["L40_noi"]["value"]), D("900000"))
            self.assertEqual(D(calcs["L40_dscr"]["value"]), D("1.8"))
            self.assertEqual(D(calcs["L40_ltv"]["value"]), D("10000000") / D("16000000"))
            self.assertEqual(calcs["L40_outcome"]["note"], "renew / refinance as proposed")
            handoff_md = read_handoff(wdir)
            self.assertIn("450 Maple Annex", handoff_md)


if __name__ == "__main__":
    unittest.main()
