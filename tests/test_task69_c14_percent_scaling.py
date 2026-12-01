"""Task 69: C14 percentage unit scaling (> 1 as /100) for rate, occupancy, occupancy_uw."""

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


class Task69PercentScalingTests(unittest.TestCase):
    def test_rate_and_occupancy_above_one_scaled_by_100_with_c14_label(self):
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="5.48",
            totalScheduledPrincipalInterestDueAmount="55000",
        )
        prop = base_prop_fields(
            1,
            mostRecentPhysicalOccupancyPercentage="98.1",
            physicalOccupancySecuritizationPercentage="97.5",
            mostRecentNetOperatingIncomeAmount="1000000",
            mostRecentDebtServiceAmount="660000",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880690", "Synthetic Trust Pct69",
                [("69", lf, [prop])], acc_prefix="0008880690",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880690", "69")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)

            self.assertEqual(D(calcs["L69_rate"]["value"]), D("0.0548"))
            self.assertIn("filed in percent (5.48), read as 0.0548", calcs["L69_rate"]["note"])

            self.assertEqual(D(calcs["L69_occupancy"]["value"]), D("0.981"))
            self.assertIn("filed in percent (98.1), read as 0.981", calcs["L69_occupancy"]["note"])

            self.assertEqual(D(calcs["L69_occupancy_uw"]["value"]), D("0.975"))
            self.assertIn("filed in percent (97.5), read as 0.975", calcs["L69_occupancy_uw"]["note"])

            # Downstream rate shocks and S1/S2 sizing must compute (not fail as rate > 1)
            self.assertNotEqual(calcs["L69_rate_p100_dscr"]["value"], "")
            self.assertNotEqual(calcs["L69_rate_p200_dscr"]["value"], "")
            self.assertNotEqual(calcs["L69_S1_amount"]["value"], "")
            self.assertNotEqual(calcs["L69_S2_amount"]["value"], "")

            md = read_handoff(wdir)
            self.assertIn("98.1% [L69_occupancy]", md)
            self.assertIn("97.5% [L69_occupancy_uw]", md)
            self.assertNotIn("9810.0%", md)
            self.assertNotIn("9750.0%", md)
            self.assertIn("filed in percent (5.48), read as 0.0548", md)


if __name__ == "__main__":
    unittest.main()
