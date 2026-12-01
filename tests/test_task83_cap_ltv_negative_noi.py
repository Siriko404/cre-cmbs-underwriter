"""Task 83: cap-rate-shock LTV computes per spec 5.3 for negative NOI (aligns with JUDGE-RULES); zero NOI / zero shocked cap stay blank."""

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
from tests.fixtures.synthetic.rule_c_fixtures import read_calcs


class Task83CapLtvNegativeNoiTests(unittest.TestCase):
    def test_negative_noi_computes_cap_rate_shock_ltv_per_spec_5_3(self):
        # NOI = -200,000, Valuation = 15,000,000 -> cap = -1/75
        # cap_p50_ltv = 10,000,000 / (-200,000 / (-1/75 + 0.005)) = 5/12
        # cap_p100_ltv = 10,000,000 / (-200,000 / (-1/75 + 0.01)) = 1/6
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
        )
        prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount="-200000",
            mostRecentDebtServiceAmount="500000",
            mostRecentValuationAmount="15000000",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880830", "Synthetic Trust NegCap83",
                [("83", lf, [prop])], acc_prefix="0008880830",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880830", "83")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertLess(abs(D(calcs["L83_cap_p50_ltv"]["value"]) - D("5") / D("12")), D("1e-9"))
            self.assertLess(abs(D(calcs["L83_cap_p100_ltv"]["value"]) - D("1") / D("6")), D("1e-9"))
            # Sizing S1/S2 still stays not sized when NOI <= 0
            self.assertEqual(calcs["L83_S1_amount"]["value"], "")
            self.assertEqual(calcs["L83_S1_amount"]["note"], "not sized (NOI not positive)")

    def test_zero_shocked_cap_rate_remains_not_computed(self):
        # NOI = -150,000, Valuation = 15,000,000 -> cap = -0.01
        # cap_p100 -> shocked cap = -0.01 + 0.01 = 0 -> not computed (shocked cap rate is zero)
        # cap_p50  -> shocked cap = -0.01 + 0.005 = -0.005 -> LTV = 10M / (-150k / -0.005) = 1/3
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
                root, "8880831", "Synthetic Trust ZeroShock83",
                [("83", lf, [prop])], acc_prefix="0008880831",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880831", "83")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertLess(abs(D(calcs["L83_cap_p50_ltv"]["value"]) - D("1") / D("3")), D("1e-9"))
            self.assertEqual(calcs["L83_cap_p100_ltv"]["value"], "")
            self.assertEqual(calcs["L83_cap_p100_ltv"]["note"], "not computed (shocked cap rate is zero)")


if __name__ == "__main__":
    unittest.main()
