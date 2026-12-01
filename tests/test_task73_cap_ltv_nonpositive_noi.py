"""Task 73 (updated by Task 83): cap-rate-shock LTV computes per spec 5.3 for negative NOI when shocked cap != 0; zero shocked cap stays blank."""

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


class Task73CapLtvNonpositiveNoiTests(unittest.TestCase):
    def test_negative_noi_cap_rate_shock_ltv_not_computed(self):
        # NOI = -150,000, Valuation = 15,000,000 -> cap = -0.01
        # cap_p50: shocked cap = -0.005 -> LTV = 10M / (-150k / -0.005) = 1/3
        # cap_p100: shocked cap = 0 -> not computed (shocked cap rate is zero)
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
        )
        prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount="-150000",
            mostRecentDebtServiceAmount="500000",
            mostRecentValuationAmount="15000000",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880730", "Synthetic Trust NegCap73",
                [("73", lf, [prop])], acc_prefix="0008880730",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880730", "73")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertLess(abs(D(calcs["L73_cap_p50_ltv"]["value"]) - D("1") / D("3")), D("1e-9"))
            self.assertEqual(calcs["L73_cap_p100_ltv"]["value"], "")
            self.assertEqual(calcs["L73_cap_p100_ltv"]["note"], "not computed (shocked cap rate is zero)")
            md = read_handoff(wdir)
            self.assertIn("not computed (shocked cap rate is zero) [L73_cap_p100_ltv]", md)


if __name__ == "__main__":
    unittest.main()
