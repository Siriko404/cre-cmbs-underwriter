"""F-H1: F1 (dscr_below_floor) never falls back to a raw property servicer DSCR."""

from __future__ import annotations

import unittest
from decimal import Decimal as D

from crecredit import cre_book, policy, rows

MONTH = "202610"
POLICY = policy.load()


class F1NoRawFallbackTests(unittest.TestCase):
    def test_uncomputed_dscr_ignores_raw_property_servicer_dscr(self):
        source = [
            {
                "id": "L3-029_P0_mostRecentDebtServiceCoverageNetOperatingIncomePercentage",
                "kind": "xml",
                "value": D("0.0"),
                "raw_text": "0.0",
                "locator": "asset=3-029/P0/mostRecentDebtServiceCoverageNetOperatingIncomePercentage@" + MONTH,
            },
            rows.note(
                "L3-029_dscr",
                "not computed (debt service is zero or missing)",
                ["L3-029_P0_mostRecentNetOperatingIncomeAmount"],
            ),
        ]
        result = {
            r["id"]: r
            for r in cre_book.flags("L3-029", {MONTH: source}, POLICY, "loan")
        }
        f1 = result["L3-029_F1_M" + MONTH]
        self.assertIsNone(f1["raised"])
        self.assertEqual(f1["text"], "not reported")
        self.assertEqual(f1["refs"], ["L3-029_dscr"])
        self.assertNotIn(
            "L3-029_P0_mostRecentDebtServiceCoverageNetOperatingIncomePercentage",
            f1["refs"],
        )

    def test_computed_dscr_below_floor_still_raises_f1(self):
        source = [
            rows.derived("L3-029_dscr", D("0.85"), [], "L3-029_noi / L3-029_ds"),
        ]
        result = {
            r["id"]: r
            for r in cre_book.flags("L3-029", {MONTH: source}, POLICY, "loan")
        }
        f1 = result["L3-029_F1_M" + MONTH]
        self.assertIs(f1["raised"], True)
        self.assertEqual(f1["text"], "raised")
        self.assertEqual(f1["refs"], ["L3-029_dscr"])


if __name__ == "__main__":
    unittest.main()
