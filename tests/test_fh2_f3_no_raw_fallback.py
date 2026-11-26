"""F-H2: F3 (occupancy_drop) never falls back to raw property occupancy elements."""

from __future__ import annotations

import unittest
from decimal import Decimal as D

from crecredit import cre_book, policy, rows

MONTH = "202611"
POLICY = policy.load()


class F3NoRawFallbackTests(unittest.TestCase):
    def test_uncomputed_occupancy_ignores_raw_property_occupancy(self):
        source = [
            {
                "id": "L4-007_P0_mostRecentPhysicalOccupancyPercentage",
                "kind": "xml",
                "value": D("0.50"),
                "raw_text": "0.50",
                "locator": "asset=4-007/P0/mostRecentPhysicalOccupancyPercentage@" + MONTH,
            },
            {
                "id": "L4-007_P0_physicalOccupancySecuritizationPercentage",
                "kind": "xml",
                "value": D("0.69"),
                "raw_text": "0.69",
                "locator": "asset=4-007/P0/physicalOccupancySecuritizationPercentage@" + MONTH,
            },
            rows.note("L4-007_occupancy", "not computed (no DSCR indicator code)", []),
            rows.derived(
                "L4-007_occupancy_uw", D("0.69"),
                ["L4-007_P0_physicalOccupancySecuritizationPercentage"],
                "L4-007_P0_physicalOccupancySecuritizationPercentage",
            ),
        ]
        result = {
            r["id"]: r
            for r in cre_book.flags("L4-007", {MONTH: source}, POLICY, "loan")
        }
        f3 = result["L4-007_F3_M" + MONTH]
        self.assertIsNone(f3["raised"])
        self.assertEqual(f3["text"], "not reported")
        self.assertEqual(f3["refs"], ["L4-007_occupancy", "L4-007_occupancy_uw"])

    def test_uncomputed_occupancy_uw_ignores_raw_property_occupancy_uw(self):
        source = [
            {
                "id": "L16_P0_mostRecentPhysicalOccupancyPercentage",
                "kind": "xml",
                "value": D("0.7143"),
                "raw_text": "0.7143",
                "locator": "asset=16/P0/mostRecentPhysicalOccupancyPercentage@" + MONTH,
            },
            {
                "id": "L16_P0_physicalOccupancySecuritizationPercentage",
                "kind": "xml",
                "value": D("0.96"),
                "raw_text": "0.96",
                "locator": "asset=16/P0/physicalOccupancySecuritizationPercentage@" + MONTH,
            },
            rows.derived("L16_occupancy", D("0.7143"), [], "L16_P0_occ"),
            rows.note(
                "L16_occupancy_uw",
                "not computed (multi-property underwritten occupancy)",
                [],
            ),
        ]
        result = {
            r["id"]: r
            for r in cre_book.flags("L16", {MONTH: source}, POLICY, "loan")
        }
        f3 = result["L16_F3_M" + MONTH]
        self.assertIsNone(f3["raised"])
        self.assertEqual(f3["text"], "not reported")
        self.assertEqual(f3["refs"], ["L16_occupancy", "L16_occupancy_uw"])


if __name__ == "__main__":
    unittest.main()
