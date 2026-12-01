"""Task 82: C6 debt service fallback to scheduledInterestAmount (+ scheduledPrincipalAmount) and earlier filing P&I."""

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
from tests.fixtures.synthetic.rule_c_fixtures import (
    build_multi_month_cache,
    read_calcs,
    read_handoff,
)


class Task82DsC6FallbacksTests(unittest.TestCase):
    def test_underwritten_ds_falls_back_to_scheduled_interest_plus_principal(self):
        lf = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
            totalScheduledPrincipalInterestDueAmount=None,
            periodicPrincipalAndInterestPaymentSecuritizationAmount=None,
            scheduledInterestAmount="41666.67",
            scheduledPrincipalAmount="0",
        )
        prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount=None,
            mostRecentDebtServiceAmount=None,
            mostRecentFinancialsStartDate=None,
            mostRecentFinancialsEndDate=None,
            mostRecentDebtServiceCoverageCode=None,
            netOperatingIncomeSecuritizationAmount="900000",
            valuationSecuritizationAmount="16000000",
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880820", "Synthetic Trust DsFallback82",
                [("82", lf, [prop])], acc_prefix="0008880820",
            )
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880820", "82")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            expected_ds = D("12") * D("41666.67")
            self.assertEqual(D(calcs["L82_ds"]["value"]), expected_ds)
            self.assertLess(abs(D(calcs["L82_dscr"]["value"]) - D("900000") / expected_ds), D("1e-9"))
            self.assertIn("L82_fallback_ds", calcs)
            self.assertIn("scheduled interest", read_handoff(wdir))

    def test_underwritten_ds_borrows_scheduled_pi_from_earlier_filing(self):
        latest_loan = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
            totalScheduledPrincipalInterestDueAmount=None,
            periodicPrincipalAndInterestPaymentSecuritizationAmount=None,
            scheduledInterestAmount=None,
            scheduledPrincipalAmount=None,
        )
        earlier_loan = base_loan_fields(
            paymentFrequencyCode="1",
            reportPeriodEndScheduledLoanBalanceAmount="10000000",
            reportPeriodInterestRatePercentage="0.05",
            totalScheduledPrincipalInterestDueAmount="50000",
        )
        prop = base_prop_fields(
            1,
            mostRecentNetOperatingIncomeAmount=None,
            mostRecentDebtServiceAmount=None,
            mostRecentFinancialsStartDate=None,
            mostRecentFinancialsEndDate=None,
            mostRecentDebtServiceCoverageCode=None,
            netOperatingIncomeSecuritizationAmount="900000",
            valuationSecuritizationAmount="16000000",
        )
        filings_spec = [
            ("0008880821-26-000003", "2026-10-13", "2026-10-31", [("82", latest_loan, [prop])]),
            ("0008880821-26-000002", "2026-09-13", "2026-09-30", [("82", earlier_loan, [prop])]),
            ("0008880821-26-000001", "2026-08-13", "2026-08-31", [("82", earlier_loan, [prop])]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_multi_month_cache(root, "8880821", "Synthetic Trust DsWindow82", filings_spec)
            pf, pc, pfin, wdir = run_loan_cli(root, cdir, "8880821", "82")
            self.assertEqual(pfin.returncode, 0, pfin.stderr)
            calcs = read_calcs(wdir)
            self.assertEqual(D(calcs["L82_ds"]["value"]), D("600000"))
            self.assertEqual(D(calcs["L82_dscr"]["value"]), D("1.5"))


if __name__ == "__main__":
    unittest.main()
