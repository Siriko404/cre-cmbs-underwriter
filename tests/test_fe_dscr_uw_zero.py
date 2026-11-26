"""F2 (dscr_drop) when the underwritten DSCR is zero: spec 5.5 has no zero carve-out."""

import unittest
from decimal import Decimal as D

from crecredit import cre_book, policy, rows

MONTH = "202610"
POLICY = policy.load()


def f2_row(dscr, dscr_uw):
    source = [
        rows.derived("L5_dscr", D(dscr), [], "L5_noi / L5_ds"),
        rows.derived("L5_dscr_uw", D(dscr_uw), [], "L5_P1_dscr_uw"),
    ]
    result = cre_book.flags("L5", {MONTH: source}, POLICY, "loan")
    return {row["id"]: row for row in result}["L5_F2_M" + MONTH]


class DscrUwZeroTests(unittest.TestCase):
    def test_positive_dscr_with_zero_uw_is_not_raised(self):
        row = f2_row("3.687", "0")
        self.assertIs(row["raised"], False)
        self.assertEqual(row["text"], "not raised")

    def test_negative_dscr_with_zero_uw_is_raised(self):
        row = f2_row("-0.10", "0")
        self.assertIs(row["raised"], True)
        self.assertEqual(row["text"], "raised")

    def test_nonzero_uw_unchanged(self):
        self.assertIs(f2_row("1.00", "1.50")["raised"], True)
        self.assertIs(f2_row("1.40", "1.50")["raised"], False)


if __name__ == "__main__":
    unittest.main()
