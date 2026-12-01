"""Task 70: occupancy filed as 0 prints 0.0% as filed (not blank), with DSCR code in note (V3-3)."""

from __future__ import annotations

import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
    run_loan_cli,
)
from tests.fixtures.synthetic.rule_c_fixtures import read_calcs, read_handoff


class Task70OccupancyZeroTests(unittest.TestCase):
    def test_occupancy_zero_printed_as_zero_even_when_noi_missing_and_code_n(self):
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
        )
        prop = base_prop_fields(
            1,
            mostRecentDebtServiceCoverageCode="N",
            mostRecentNetOperatingIncomeAmount=None,
            mostRecentDebtServiceAmount=None,
            mostRecentFinancialsStartDate=None,
            mostRecentFinancialsEndDate=None,
            mostRecentPhysicalOccupancyPercentage="0",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880700", "Synthetic Trust OccZero70",
                [("70", lf, [prop])], acc_prefix="0008880700",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880700", "70")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)

            self.assertEqual(D(calcs["L70_occupancy"]["value"]), D("0"))
            self.assertIn("N", calcs["L70_occupancy"]["note"])
            md = read_handoff(wdir)
            self.assertIn("0.0% [L70_occupancy]", md)


if __name__ == "__main__":
    unittest.main()
