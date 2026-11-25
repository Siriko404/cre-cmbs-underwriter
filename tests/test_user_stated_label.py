"""User-stated label rules (NUM-04) for handoff audit."""

import unittest
from decimal import Decimal

from crecredit import handoff, rows


class UserStatedLabelTests(unittest.TestCase):
    def _rows(self):
        return [rows.data_row(
            "prop_occupancy", Decimal("0.92"), "%",
            "user", "borrower statement", "line 9", "92%", "2026-01-01",
        )]

    def test_user_row_needs_label(self):
        md = "Occupancy " + handoff.cite(handoff.fmt("pct", Decimal("0.92")), "prop_occupancy")
        self.assertEqual(
            handoff.audit(md, self._rows(), []),
            ["user row prop_occupancy printed without (user-stated)"],
        )

    def test_cited_label_rejected(self):
        good = "Occupancy " + handoff.user(handoff.fmt("pct", Decimal("0.92")), "prop_occupancy")
        self.assertEqual(handoff.audit(good, self._rows(), []), [])
        bad = good.replace("(user-stated)", "[cited]")
        self.assertEqual(
            handoff.audit(bad, self._rows(), []),
            ["user row prop_occupancy printed as [cited]"],
        )

    def _pair_rows(self):
        return [
            rows.data_row("prop_a", Decimal("0.90"), "%", "user", "s", "l", "q", ""),
            rows.data_row("prop_b", Decimal("0.80"), "%", "user", "s", "l", "q", ""),
        ]

    def test_labels_are_per_figure_not_line_wide(self):
        md = "A 90.0% [prop_a] B 80.0% (user-stated) [prop_b]"
        self.assertEqual(
            handoff.audit(md, self._pair_rows(), []),
            ["user row prop_a printed without (user-stated)"],
        )

    def test_unrelated_cited_marker_does_not_reject(self):
        md = "A 90.0% (user-stated) [prop_a] X 5.0x [cited]"
        self.assertEqual(handoff.audit(md, self._pair_rows(), []), [])


if __name__ == "__main__":
    unittest.main()
