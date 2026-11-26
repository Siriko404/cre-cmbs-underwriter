"""F-H3: F2 (dscr_drop) never falls back to raw property DSCR elements."""

from __future__ import annotations

import unittest
from decimal import Decimal as D

from crecredit import cre_book, policy, rows

MONTH = "202610"
POLICY = policy.load()


class F2NoRawFallbackTests(unittest.TestCase):
    def test_uncomputed_dscr_ignores_raw_property_dscr_for_f2(self):
        source = [
            {
                "id": "L7-005_P0_mostRecentDebtServiceCoverageNetOperatingIncomePercentage",
                "kind": "xml",
                "value": D("0.0893"),
                "raw_text": "0.0893",
                "locator": "asset=7-005/P0/mostRecentDebtServiceCoverageNetOperatingIncomePercentage@" + MONTH,
            },
            rows.note(
                "L7-005_dscr",
                "not computed (debt service is zero or missing)",
                [],
            ),
            rows.derived(
                "L7-005_dscr_uw", D("1.54"),
                ["L7-005_P0_debtServiceCoverageNetOperatingIncomeSecuritizationPercentage"],
                "L7-005_P0_debtServiceCoverageNetOperatingIncomeSecuritizationPercentage",
            ),
        ]
        result = {
            r["id"]: r
            for r in cre_book.flags("L7-005", {MONTH: source}, POLICY, "loan")
        }
        f2 = result["L7-005_F2_M" + MONTH]
        self.assertIsNone(f2["raised"])
        self.assertEqual(f2["text"], "not reported")
        self.assertEqual(f2["refs"], ["L7-005_dscr", "L7-005_dscr_uw"])

    def test_uncomputed_dscr_uw_ignores_raw_property_dscr_uw_for_f2(self):
        source = [
            {
                "id": "L7-005_P0_debtServiceCoverageNetOperatingIncomeSecuritizationPercentage",
                "kind": "xml",
                "value": D("1.54"),
                "raw_text": "1.54",
                "locator": "asset=7-005/P0/debtServiceCoverageNetOperatingIncomeSecuritizationPercentage@" + MONTH,
            },
            rows.derived("L7-005_dscr", D("1.00"), [], "L7-005_noi / L7-005_ds"),
            rows.note("L7-005_dscr_uw", "not computed (underwritten DSCR missing)", []),
        ]
        result = {
            r["id"]: r
            for r in cre_book.flags("L7-005", {MONTH: source}, POLICY, "loan")
        }
        f2 = result["L7-005_F2_M" + MONTH]
        self.assertIsNone(f2["raised"])
        self.assertEqual(f2["text"], "not reported")
        self.assertEqual(f2["refs"], ["L7-005_dscr", "L7-005_dscr_uw"])


if __name__ == "__main__":
    unittest.main()
