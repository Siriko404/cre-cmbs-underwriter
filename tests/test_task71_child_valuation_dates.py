"""Task 71: valuation dates from child rows P-k when parent has none (B-BAR C5 / V3-2)."""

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


class Task71ChildValuationDatesTests(unittest.TestCase):
    def test_parent_without_valuation_dates_collects_sorted_child_dates(self):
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
        child1_prop = {
            "propertyName": "North Annex",
            "valuationSecuritizationDate": "2021-09-15",
        }
        child2_prop = {
            "propertyName": "South Annex",
            "valuationSecuritizationDate": "2021-03-01",
        }
        child_loan = {"reportingPeriodEndDate": "2026-10-31"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880710", "Synthetic Trust ChildVal71",
                [
                    ("71", parent_loan, [parent_prop]),
                    ("71-1", child_loan, [child1_prop]),
                    ("71-2", child_loan, [child2_prop]),
                ],
                acc_prefix="0008880710",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880710", "71")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(
                calcs["L71_valuation_basis"]["note"],
                "at securitization: mixed dates 2021-03-01, 2021-09-15",
            )
            md = read_handoff(wdir)
            self.assertIn("at securitization: mixed dates 2021-03-01, 2021-09-15", md)

    def test_parent_with_single_child_date_prints_single_date(self):
        parent_loan = base_loan_fields(paymentFrequencyCode="1")
        parent_prop = base_prop_fields(
            1,
            mostRecentValuationAmount=None,
            mostRecentValuationDate=None,
            valuationSecuritizationAmount="16000000",
            valuationSecuritizationDate=None,
        )
        child_loan = {"reportingPeriodEndDate": "2026-10-31"}
        child_prop = {"propertyName": "Solo Child", "valuationSecuritizationDate": "2021-06-20"}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880711", "Synthetic Trust ChildVal71B",
                [("71", parent_loan, [parent_prop]), ("71-1", child_loan, [child_prop])],
                acc_prefix="0008880711",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880711", "71")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(
                calcs["L71_valuation_basis"]["note"],
                "at securitization: 2021-06-20",
            )


if __name__ == "__main__":
    unittest.main()
