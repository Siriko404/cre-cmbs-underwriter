"""F3-SIGN: occupancy_drop threshold uses occupancy_uw - 0.10, never + 0.10."""

from __future__ import annotations

import unittest
from decimal import Decimal as D

from crecredit import cre_book, policy, rows

MONTH = "202610"
POLICY = policy.load()


def _f3_row(occ, occ_uw):
    source = [
        rows.derived("L9_occupancy", D(occ), [], "L9_P0_occ"),
        rows.derived("L9_occupancy_uw", D(occ_uw), [], "L9_P0_occ_uw"),
    ]
    result = cre_book.flags("L9", {MONTH: source}, POLICY, "loan")
    return {row["id"]: row for row in result}["L9_F3_M" + MONTH]


class OccupancyDropSignTests(unittest.TestCase):
    def test_equal_occupancy_does_not_raise_f3(self):
        row = _f3_row("1.00", "1.00")
        self.assertIs(row["raised"], False)
        self.assertEqual(row["text"], "not raised")

    def test_small_drop_within_10pp_does_not_raise_f3(self):
        row = _f3_row("0.90", "0.95")
        self.assertIs(row["raised"], False)
        self.assertEqual(row["text"], "not raised")

    def test_exact_10pp_drop_does_not_raise_f3(self):
        row = _f3_row("0.85", "0.95")
        self.assertIs(row["raised"], False)
        self.assertEqual(row["text"], "not raised")

    def test_drop_exceeding_10pp_raises_f3(self):
        row = _f3_row("0.84", "0.95")
        self.assertIs(row["raised"], True)
        self.assertEqual(row["text"], "raised")


if __name__ == "__main__":
    unittest.main()
