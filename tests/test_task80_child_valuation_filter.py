"""Task 80: separate sibling loans (with own balance) are not treated as property-only child rows for valuation_basis."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
    run_loan_cli,
)
from tests.fixtures.synthetic.rule_c_fixtures import read_calcs, read_handoff


class Task80ChildValuationFilterTests(unittest.TestCase):
    def test_sibling_loan_with_own_balance_excluded_from_child_valuation_dates(self):
        parent_loan = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
        )
        parent_prop = base_prop_fields(
            1,
            mostRecentValuationAmount=None,
            mostRecentValuationDate=None,
            valuationSecuritizationAmount="16000000",
            valuationSecuritizationDate=None,
        )
        # Sibling split note 80-A carries its own reportPeriodEndScheduledLoanBalanceAmount
        sibling_loan = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="5000000",
            reportPeriodInterestRatePercentage="0.05",
        )
        sibling_prop = base_prop_fields(
            1,
            propertyName="Separate Sibling Note Asset",
            mostRecentValuationAmount=None,
            mostRecentValuationDate=None,
            valuationSecuritizationAmount="8000000",
            valuationSecuritizationDate="2020-04-01",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880800", "Synthetic Trust SiblingVal80",
                [
                    ("80", parent_loan, [parent_prop]),
                    ("80-A", sibling_loan, [sibling_prop]),
                ],
                acc_prefix="0008880800",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880800", "80")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(
                calcs["L80_valuation_basis"]["note"],
                "at securitization: date not filed",
            )
            self.assertIn("at securitization: date not filed", read_handoff(wdir))


if __name__ == "__main__":
    unittest.main()
