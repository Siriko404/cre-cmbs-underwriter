"""Task 81: check.py skips older filings missing asset (no rc=2 crash), deduplicates same-month filings, and enforces strict code C."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from crecredit import loans
from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    run_loan_cli,
)
from tests.fixtures.synthetic.rule_c_fixtures import (
    build_multi_month_cache,
    read_calcs,
)


class Task81WindowAndCheckResilienceTests(unittest.TestCase):
    def test_older_filing_missing_asset_does_not_abort_check_with_rc2(self):
        lf = base_loan_fields(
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
        other_loan = base_loan_fields(paymentFrequencyCode="1")
        other_prop = base_prop_fields(1, propertyName="Other Loan Property")
        # Latest filing has asset 81; oldest filing only has asset 99
        filings_spec = [
            ("0008880810-26-000003", "2026-10-13", "2026-10-31", [("81", lf, [prop]), ("99", other_loan, [other_prop])]),
            ("0008880810-26-000002", "2026-09-13", "2026-09-30", [("81", lf, [prop]), ("99", other_loan, [other_prop])]),
            ("0008880810-26-000001", "2026-08-13", "2026-08-31", [("99", other_loan, [other_prop])]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_multi_month_cache(root, "8880810", "Synthetic Trust Check81", filings_spec)
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880810", "81")
            self.assertEqual(pf.returncode, 0, pf.stderr)
            self.assertEqual(pc.returncode, 0, pc.stderr)
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(D(calcs["L81_dscr"]["value"]), D("1.8"))

    def test_restated_same_month_filing_does_not_cause_duplicate_ids(self):
        lf = base_loan_fields(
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
        # Two different filingDates for the SAME reportingPeriodEndDate 2026-09-30
        filings_spec = [
            ("0008880811-26-000003", "2026-10-13", "2026-10-31", [("81", lf, [prop])]),
            ("0008880811-26-000002", "2026-09-20", "2026-09-30", [("81", lf, [prop])]),
            ("0008880811-26-000001", "2026-09-13", "2026-09-30", [("81", lf, [prop])]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_multi_month_cache(root, "8880811", "Synthetic Trust Dedup81", filings_spec)
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880811", "81")
            self.assertEqual(pf.returncode, 0, pf.stderr)
            self.assertEqual(pc.returncode, 0, pc.stderr)
            self.assertEqual(pfin.returncode, 0, pfin.stderr)

    def test_inverted_same_month_statement_dates_rejected_as_invalid(self):
        asset = {
            "loan": base_loan_fields(),
            "properties": [
                {
                    "mostRecentDebtServiceCoverageCode": "F",
                    "mostRecentNetOperatingIncomeAmount": "800000",
                    "mostRecentDebtServiceAmount": "500000",
                    "mostRecentFinancialsStartDate": "2025-06-30",
                    "mostRecentFinancialsEndDate": "2025-06-01",
                },
            ],
        }
        self.assertFalse(loans.has_valid_statement(asset))


if __name__ == "__main__":
    unittest.main()
