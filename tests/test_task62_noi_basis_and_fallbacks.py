"""Task 62: NOI basis, 6-11m annualization, <6m period, servicer-annualized,
underwritten C4 + C6 DS fallback, and NOI 0 / DS 0 placeholder handling.
"""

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


class Task62NoiBasisAndFallbacksTests(unittest.TestCase):
    def test_six_to_eleven_month_statement_annualized(self):
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            totalScheduledPrincipalInterestDueAmount="50000",
        )
        prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount="480000",
            mostRecentDebtServiceAmount="300000",
            mostRecentFinancialsStartDate="2026-01-01",
            mostRecentFinancialsEndDate="2026-06-30",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(root, "8880621", "Synthetic Trust 6Mo", [("62", lf, [prop])], acc_prefix="0008880621")
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880621", "62")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(D(calcs["L62_noi"]["value"]), D("960000"))
            self.assertEqual(D(calcs["L62_ds"]["value"]), D("600000"))
            self.assertEqual(D(calcs["L62_dscr"]["value"]), D("1.6"))
            self.assertEqual(calcs["L62_noi_basis"]["note"], "annualized from 6 months: 2026-01-01 to 2026-06-30")
            self.assertNotEqual(calcs["L62_debt_yield"]["value"], "")
            self.assertNotEqual(calcs["L62_S1_amount"]["value"], "")
            self.assertIn("annualized from 6 months: 2026-01-01 to 2026-06-30", read_handoff(wdir))

    def test_under_six_month_statement_period_basis_and_rate_ltv_computed(self):
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            totalScheduledPrincipalInterestDueAmount="50000",
        )
        prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount="240000",
            mostRecentDebtServiceAmount="150000",
            mostRecentFinancialsStartDate="2026-01-01",
            mostRecentFinancialsEndDate="2026-03-31",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(root, "8880622", "Synthetic Trust 3Mo", [("62", lf, [prop])], acc_prefix="0008880622")
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880622", "62")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(D(calcs["L62_noi"]["value"]), D("240000"))
            self.assertEqual(D(calcs["L62_ds"]["value"]), D("150000"))
            self.assertEqual(D(calcs["L62_dscr"]["value"]), D("1.6"))
            self.assertEqual(calcs["L62_noi_basis"]["note"], "period of 3 months: 2026-01-01 to 2026-03-31")
            self.assertEqual(calcs["L62_debt_yield"]["value"], "")
            self.assertIn("statement period under 6 months", calcs["L62_debt_yield"]["note"])
            # JUDGE-RULES: rate_p100_ltv and rate_p200_ltv are NOT annual-dependent
            self.assertEqual(D(calcs["L62_rate_p100_ltv"]["value"]), D(calcs["L62_ltv"]["value"]))
            self.assertEqual(D(calcs["L62_rate_p200_ltv"]["value"]), D(calcs["L62_ltv"]["value"]))

    def test_servicer_annualized_six_month_statement(self):
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            totalScheduledPrincipalInterestDueAmount="50000",
        )
        # DS = 600000 == 12 * 50000 (ratio 1.0 in 0.97..1.04) -> servicer-annualized
        prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount="960000",
            mostRecentDebtServiceAmount="600000",
            mostRecentFinancialsStartDate="2026-01-01",
            mostRecentFinancialsEndDate="2026-06-30",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(root, "8880623", "Synthetic Trust ServAnn", [("62", lf, [prop])], acc_prefix="0008880623")
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880623", "62")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(D(calcs["L62_noi"]["value"]), D("960000"))
            self.assertEqual(D(calcs["L62_ds"]["value"]), D("600000"))
            self.assertEqual(calcs["L62_noi_basis"]["note"], "annual (servicer-annualized): 2026-01-01 to 2026-06-30")

    def test_no_statement_and_placeholder_zero_fall_back_to_underwritten_c4_c6(self):
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            totalScheduledPrincipalInterestDueAmount="50000",
        )
        # Placeholder NOI 0 / DS 0 with NO statement dates -> C4 underwritten + C6 DS fallback
        prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount="0",
            mostRecentDebtServiceAmount="0",
            mostRecentFinancialsStartDate=None,
            mostRecentFinancialsEndDate=None,
            netOperatingIncomeSecuritizationAmount="900000",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(root, "8880624", "Synthetic Trust UW", [("62", lf, [prop])], acc_prefix="0008880624")
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880624", "62")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(D(calcs["L62_noi"]["value"]), D("900000"))
            self.assertEqual(D(calcs["L62_ds"]["value"]), D("600000"))
            self.assertEqual(D(calcs["L62_dscr"]["value"]), D("1.5"))
            self.assertEqual(calcs["L62_noi_basis"]["note"], "underwritten at securitization")
            self.assertIn("underwritten at securitization", read_handoff(wdir))


if __name__ == "__main__":
    unittest.main()
