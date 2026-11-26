"""Tests for F-D: single-property dscr_uw and occupancy_uw when L<a>_noi is absent."""

from __future__ import annotations

import unittest
from decimal import Decimal

from crecredit import cre_measures, policy, rows


def _by_id(computed: list[dict]) -> dict[str, dict]:
    return {r["id"]: r for r in computed}


class OnePropertyUnderwrittenTests(unittest.TestCase):
    def setUp(self):
        self.pol = policy.load()

    def test_single_property_without_noi_uses_securitization_xml_fields(self):
        # One property P0, no mostRecentValuation* and no L13_noi.
        source = [
            rows.note("L13_noi", "not computed (no DSCR indicator code)", []),
            rows.derived(
                "L13_noi_uw",
                Decimal("2723314"),
                ["L13_P0_netOperatingIncomeSecuritizationAmount"],
                "L13_P0_netOperatingIncomeSecuritizationAmount",
            ),
            {
                "id": "L13_periodicPrincipalAndInterestPaymentSecuritizationAmount",
                "value": Decimal("105282.89"),
            },
            {
                "id": "L13_P0_debtServiceCoverageNetOperatingIncomeSecuritizationPercentage",
                "value": Decimal("2.06"),
            },
            {
                "id": "L13_P0_physicalOccupancySecuritizationPercentage",
                "value": Decimal("1"),
            },
            {
                "id": "L13_P0_valuationSecuritizationAmount",
                "value": Decimal("51300000"),
            },
        ]
        out = _by_id(cre_measures.measures("L13", source, self.pol, mode="loan"))
        self.assertEqual(out["L13_dscr_uw"]["value"], Decimal("2.06"))
        self.assertEqual(
            out["L13_dscr_uw"]["inputs"],
            ["L13_P0_debtServiceCoverageNetOperatingIncomeSecuritizationPercentage"],
        )
        self.assertEqual(out["L13_occupancy_uw"]["value"], Decimal("1"))
        self.assertEqual(
            out["L13_occupancy_uw"]["inputs"],
            ["L13_P0_physicalOccupancySecuritizationPercentage"],
        )

    def test_single_property_with_zero_periodic_pi_still_uses_securitization_dscr(self):
        # Periodic P&I is zero, one property P0 with dscr_uw=1.51, occ_uw=0.97.
        source = [
            rows.note("L40_noi", "not computed (no DSCR indicator code)", []),
            rows.derived(
                "L40_noi_uw",
                Decimal("843244.98"),
                ["L40_P0_netOperatingIncomeSecuritizationAmount"],
                "L40_P0_netOperatingIncomeSecuritizationAmount",
            ),
            {
                "id": "L40_periodicPrincipalAndInterestPaymentSecuritizationAmount",
                "value": Decimal("0"),
            },
            {
                "id": "L40_P0_debtServiceCoverageNetOperatingIncomeSecuritizationPercentage",
                "value": Decimal("1.51"),
            },
            {
                "id": "L40_P0_physicalOccupancySecuritizationPercentage",
                "value": Decimal("0.97"),
            },
        ]
        out = _by_id(cre_measures.measures("L40", source, self.pol, mode="loan"))
        self.assertEqual(out["L40_dscr_uw"]["value"], Decimal("1.51"))
        self.assertEqual(out["L40_occupancy_uw"]["value"], Decimal("0.97"))

    def test_multi_property_without_noi_remains_multi_property_note(self):
        source = [
            rows.note("L18_noi", "not computed (property NOI missing)", []),
            {
                "id": "L18_P0_physicalOccupancySecuritizationPercentage",
                "value": Decimal("1"),
            },
            {
                "id": "L18_P1_physicalOccupancySecuritizationPercentage",
                "value": Decimal("1"),
            },
        ]
        out = _by_id(cre_measures.measures("L18", source, self.pol, mode="loan"))
        self.assertEqual(
            out["L18_occupancy_uw"]["text"],
            "not computed (multi-property underwritten occupancy)",
        )


if __name__ == "__main__":
    unittest.main()
