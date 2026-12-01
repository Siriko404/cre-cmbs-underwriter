"""C-NOI: sensitivities compute per spec 5.3 when NOI is negative; sizing stays not sized."""

import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from crecredit.mathx import constant
from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
    read_calcs,
    run_loan_cli,
)

D = Decimal


class NegativeNoiSensitivityTests(unittest.TestCase):
    def test_negative_noi_sensitivities_and_sizing(self):
        # Hand derivation (spec 5.3):
        # NOI = -200,000, DS = 500,000, Balance = 10,000,000, Valuation = 15,000,000, Rate = 0.05
        # DSCR = -200,000 / 500,000 = -0.4
        # cap_rate = -200,000 / 15,000,000 = -1/75 = -0.0133333333...
        # noi_m10: DSCR = (-200,000 * 0.9) / 500,000 = -0.36;
        #          LTV  = 10,000,000 / ((-180,000) / (-1/75)) = 10,000,000 / 13,500,000 = 20/27
        # noi_m20: DSCR = (-200,000 * 0.8) / 500,000 = -0.32;
        #          LTV  = 10,000,000 / ((-160,000) / (-1/75)) = 10,000,000 / 12,000,000 = 5/6
        # cap_p50: DSCR = -0.4;
        #          LTV  = 10,000,000 / (-200,000 / (-1/75 + 0.005)) = 10,000,000 / (-200,000 / (-1/120)) = 10/24 = 5/12
        # cap_p100: DSCR = -0.4;
        #           LTV  = 10,000,000 / (-200,000 / (-1/75 + 0.01)) = 10,000,000 / (-200,000 / (-1/300)) = 10/60 = 1/6
        # rate_p100: DSCR = -200,000 / (10,000,000 * constant(0.06, 30)); LTV = 2/3
        # rate_p200: DSCR = -200,000 / (10,000,000 * constant(0.07, 30)); LTV = 2/3
        # Sizing S1/S2: not sized (NOI not positive)
        p7 = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount="-200000",
            mostRecentRevenueAmount="300000",
            operatingExpensesAmount="500000",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(root, "8880007", "Synthetic Trust 2026-S7", [("14", base_loan_fields(), [p7])])
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880007", "14")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            expected = {
                "L14_noi_m10_dscr": D("-0.36"),
                "L14_noi_m10_ltv": D("20") / D("27"),
                "L14_noi_m20_dscr": D("-0.32"),
                "L14_noi_m20_ltv": D("5") / D("6"),
                "L14_cap_p50_dscr": D("-0.4"),
                "L14_cap_p100_dscr": D("-0.4"),
                "L14_rate_p100_dscr": D("-200000") / (D("10000000") * constant(D("0.06"), D("30"))),
                "L14_rate_p100_ltv": D("2") / D("3"),
                "L14_rate_p200_dscr": D("-200000") / (D("10000000") * constant(D("0.07"), D("30"))),
                "L14_rate_p200_ltv": D("2") / D("3"),
            }
            for row_id, want in expected.items():
                self.assertNotEqual(calcs[row_id]["value"], "", f"{row_id}: {calcs[row_id]['note']}")
                got = D(calcs[row_id]["value"])
                self.assertLess(abs(got - want), D("1e-9"), f"{row_id}: {got} vs {want}")
            for cap_ltv_id in ("L14_cap_p50_ltv", "L14_cap_p100_ltv"):
                self.assertEqual(calcs[cap_ltv_id]["value"], "")
                self.assertEqual(calcs[cap_ltv_id]["note"], "not computed (NOI not positive)")
            self.assertEqual(calcs["L14_S1_amount"]["value"], "")
            self.assertEqual(calcs["L14_S1_amount"]["note"], "not sized (NOI not positive)")
            self.assertEqual(calcs["L14_S2_amount"]["note"], "not sized (NOI not positive)")


if __name__ == "__main__":
    unittest.main()
