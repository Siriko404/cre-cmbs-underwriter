"""C-DIV: every zero denominator in spec 5.2-5.4 produces a clean not-computed note."""

import copy
import unittest
from decimal import Decimal

from crecredit import cre_measures, cre_sensitivity, cre_structures, loans, mathx, policy, rows

D = Decimal
POLICY = policy.load()


def _by_id(row_list):
    return {r["id"]: r for r in row_list}


class ZeroDenominatorTests(unittest.TestCase):
    def test_mathx_zero_rate_and_zero_years(self):
        self.assertEqual(mathx.constant(D("0"), D("20")), D("1") / D("20"))
        with self.assertRaises(ValueError):
            mathx.constant(D("0.05"), D("0"))

    def test_sensitivity_zero_noi_and_zero_cap_and_zero_denominators(self):
        base = [
            rows.derived("T_noi", D("0"), [], "0"),
            rows.derived("T_ds", D("0"), [], "0"),
            rows.derived("T_dscr", D("0"), [], "0"),
            rows.derived("T_balance", D("0"), [], "0"),
            rows.derived("T_valuation", D("0"), [], "0"),
            rows.derived("T_cap_rate", D("0"), [], "0"),
            rows.derived("T_rate", D("0"), [], "0"),
            rows.note("T_annualization", "annual (ratio = 1)", []),
        ]
        out = _by_id(cre_sensitivity.sensitivity("T", base, POLICY))
        for rid in (
            "T_noi_m10_dscr", "T_noi_m10_ltv", "T_noi_m20_dscr", "T_noi_m20_ltv",
            "T_cap_p50_ltv", "T_cap_p100_ltv",
            "T_rate_p100_dscr", "T_rate_p100_ltv", "T_rate_p200_dscr", "T_rate_p200_ltv",
        ):
            self.assertEqual(out[rid]["kind"], "note", rid)
            self.assertIn("zero", out[rid]["text"], rid)

        # Zero amortization years in sensitivity policy
        pol_zero_amort = copy.deepcopy(POLICY)
        pol_zero_amort["sensitivity"]["refinance_amortization_years"] = 0
        base_pos = [
            rows.derived("T_noi", D("900000"), [], "0"),
            rows.derived("T_ds", D("500000"), [], "0"),
            rows.derived("T_dscr", D("1.8"), [], "0"),
            rows.derived("T_balance", D("10000000"), [], "0"),
            rows.derived("T_valuation", D("15000000"), [], "0"),
            rows.derived("T_cap_rate", D("0.06"), [], "0"),
            rows.derived("T_rate", D("0.05"), [], "0"),
            rows.note("T_annualization", "annual (ratio = 1)", []),
        ]
        out2 = _by_id(cre_sensitivity.sensitivity("T", base_pos, pol_zero_amort))
        self.assertEqual(out2["T_rate_p100_dscr"]["text"], "not computed (amortization years is zero)")

    def test_measures_zero_denominators(self):
        base = [
            {**rows.note("L8_split", "whole loan", []), "split": False},
            rows.note("L8_annualization", "annual (ratio = 1)", []),
            rows.derived("L8_reportPeriodEndScheduledLoanBalanceAmount", D("0"), [], "0"),
            rows.derived("L8_valuation", D("0"), [], "0"),
            rows.derived("L8_noi", D("0"), [], "0"),
            rows.derived("L8_noi_uw", D("0"), [], "0"),
            rows.derived("L8_ds", D("0"), [], "0"),
            rows.derived("L8_occupancy", D("0"), [], "0"),
            rows.derived("L8_periodicPrincipalAndInterestPaymentSecuritizationAmount", D("0"), [], "0"),
            rows.derived("L8_P0_operatingExpensesAmount", D("100"), [], "0"),
            rows.derived("L8_P0_mostRecentRevenueAmount", D("0"), [], "0"),
        ]
        out = _by_id(cre_measures.measures("L8", base, POLICY, "loan"))
        for rid in ("L8_ltv", "L8_debt_yield", "L8_cap_rate", "L8_noi_vs_uw", "L8_breakeven_occupancy", "L8_dscr_uw"):
            self.assertEqual(out[rid]["kind"], "note", rid)
            self.assertIn("zero", out[rid]["text"], rid)

    def test_structures_zero_denominators(self):
        base = [
            rows.derived("T_noi", D("900000"), [], "0"),
            rows.derived("T_ds", D("500000"), [], "0"),
            rows.derived("T_dscr", D("1.8"), [], "0"),
            rows.derived("T_balance", D("10000000"), [], "0"),
            rows.derived("T_valuation", D("15000000"), [], "0"),
            rows.derived("T_rate", D("0"), [], "0"),
            rows.note("T_annualization", "annual (ratio = 1)", []),
        ]
        # Zero rate works cleanly via constant(0, n) = 1/n
        ok = _by_id(cre_structures.structures("T", base, POLICY, "loan"))
        self.assertEqual(ok["T_S1_constant"]["value"], D("1") / D("30"))
        # Zero amortization years in structure
        pol_zero = copy.deepcopy(POLICY)
        pol_zero["structures"]["S1"]["amortization_years"] = 0
        bad = _by_id(cre_structures.structures("T", base, pol_zero, "loan"))
        self.assertEqual(bad["T_S1_constant"]["kind"], "note")
        self.assertIn("zero", bad["T_S1_constant"]["text"])

    def test_loans_zero_scheduled_pi(self):
        xml_rows = [
            {"kind": "xml", "id": "L8_totalScheduledPrincipalInterestDueAmount", "level": "loan", "element": "totalScheduledPrincipalInterestDueAmount", "value": D("0"), "raw_text": "0"},
            {"kind": "xml", "id": "L8_P0_mostRecentNetOperatingIncomeAmount", "level": "property", "property_index": 0, "element": "mostRecentNetOperatingIncomeAmount", "value": D("800000"), "raw_text": "800000"},
            {"kind": "xml", "id": "L8_P0_mostRecentDebtServiceAmount", "level": "property", "property_index": 0, "element": "mostRecentDebtServiceAmount", "value": D("500000"), "raw_text": "500000"},
            {"kind": "xml", "id": "L8_P0_mostRecentFinancialsStartDate", "level": "property", "property_index": 0, "element": "mostRecentFinancialsStartDate", "value": None, "raw_text": "2025-07-01"},
            {"kind": "xml", "id": "L8_P0_mostRecentFinancialsEndDate", "level": "property", "property_index": 0, "element": "mostRecentFinancialsEndDate", "value": None, "raw_text": "2026-06-30"},
        ]
        out = _by_id(loans.annualization("L8", xml_rows, D("1")))
        self.assertEqual(out["L8_annualization_ratio"]["kind"], "note")
        self.assertIn("zero", out["L8_annualization_ratio"]["text"])


if __name__ == "__main__":
    unittest.main()
