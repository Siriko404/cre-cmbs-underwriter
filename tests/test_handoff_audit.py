"""Handoff formatting and numeric/citation audit (NUM-03 / NUM-04)."""

import unittest
from decimal import Decimal

from crecredit import handoff, rows


def data(rid, value, cls="xml", source="prospectus.xml", quote=None):
    return rows.data_row(
        rid, None if value is None else Decimal(value),
        "x", cls, source, "line 1", quote, "2026-01-01",
    )


def calc(rid, value):
    return rows.derived(rid, Decimal(value), [], "x")


class FmtTests(unittest.TestCase):
    def test_fmt_styles(self):
        self.assertEqual(handoff.fmt("x", Decimal("2.2647")), "2.26x")
        self.assertEqual(handoff.fmt("pct", Decimal("0.655094")), "65.5%")
        self.assertEqual(handoff.fmt("pct2", Decimal("0.046")), "4.60%")
        self.assertEqual(
            handoff.fmt("money", Decimal("132500000"), "USD"),
            "132,500,000 USD",
        )

    def test_fmt_integer_styles(self):
        self.assertEqual(handoff.fmt("year", Decimal("2032")), "2032")
        self.assertEqual(handoff.fmt("count", Decimal("12")), "12")

    def test_cite_and_user(self):
        self.assertEqual(handoff.cite("2.26x", "L6_dscr"), "2.26x [L6_dscr]")
        self.assertEqual(
            handoff.user("2.26x", "L6_dscr"), "2.26x (user-stated) [L6_dscr]"
        )

    def test_non_figures_exposed_as_patterns(self):
        self.assertTrue(handoff.NON_FIGURES)
        self.assertTrue(
            all(hasattr(pattern, "search") for pattern in handoff.NON_FIGURES)
        )


class AuditTests(unittest.TestCase):
    def _clean_page(self):
        return "\n".join([
            "# Credit review",
            "DSCR: " + handoff.cite(handoff.fmt("x", Decimal("2.2647")), "L6_dscr"),
            "LTV: " + handoff.cite(handoff.fmt("pct", Decimal("0.655094")), "L6_ltv"),
            "Value: " + handoff.cite(
                handoff.fmt("money", Decimal("132500000"), "USD"), "L6_valuation"
            ),
        ])

    def _clean_rows(self):
        data_rows = [
            data("L6_valuation", "132500000"),
            data("L6_S1_rate", "0.046"),
        ]
        calcs_rows = [
            calc("L6_dscr", "2.2647"),
            calc("L6_ltv", "0.655094"),
        ]
        return data_rows, calcs_rows

    def test_clean_page_passes(self):
        data_rows, calcs_rows = self._clean_rows()
        self.assertEqual(handoff.audit(self._clean_page(), data_rows, calcs_rows), [])

    def test_uncited_number_fails(self):
        data_rows, calcs_rows = self._clean_rows()
        md = self._clean_page() + "\nA stray 999.9 with no source."
        self.assertEqual(
            handoff.audit(md, data_rows, calcs_rows),
            ["uncited number 999.9 on line 5"],
        )

    def test_mismatch_fails(self):
        self.assertEqual(
            handoff.audit("DSCR 2.27x [L6_dscr]", [], [calc("L6_dscr", "2.2647")]),
            ["mismatch 2.27x vs L6_dscr=2.2647"],
        )

    def test_unknown_row_fails(self):
        self.assertEqual(
            handoff.audit("DSCR 2.26x [L6_bogus]", [], [calc("L6_dscr", "2.2647")]),
            ["unknown row L6_bogus"],
        )

    def test_rounding_tolerance(self):
        good = handoff.audit(
            "LTV 65.5% [L6_ltv]", [], [calc("L6_ltv", "0.65549")]
        )
        self.assertEqual(good, [])
        bad = handoff.audit(
            "LTV 65.5% [L6_ltv]", [], [calc("L6_ltv", "0.6544")]
        )
        self.assertEqual(bad, ["mismatch 65.5% vs L6_ltv=0.6544"])

    def test_non_figures_ignored(self):
        md = "\n".join([
            "rule line 7, Table 1.1.1, -10%, -20%,",
            "+50 bp, +100 bp, +200 bp, 12 CFR 34, Section 4, P1, F1, S1,",
            "dated 2026-10-13 and 07-01-2025.",
        ])
        self.assertEqual(handoff.audit(md, [], []), [])

    def test_blank_source_fails(self):
        bad = data("L6_x", "1", source="")
        self.assertEqual(
            handoff.audit("Figure 1x [L6_x]", [bad], []),
            ["data row L6_x missing class or source"],
        )
        bad_class = data("L6_y", "1", cls="")
        self.assertEqual(
            handoff.audit("Figure 1x [L6_y]", [bad_class], []),
            ["data row L6_y missing class or source"],
        )

    def test_address_needs_filed_quote(self):
        row = data("L6_quote", None, cls="filed", source="prospectus", quote="123 Main Street")
        allowed = "Address 123 Main Street [L6_quote]"
        self.assertEqual(handoff.audit(allowed, [row], []), [])
        bare = "Address 123 Main Street"
        self.assertEqual(
            handoff.audit(bare, [row], []),
            ["uncited number 123 on line 1"],
        )


if __name__ == "__main__":
    unittest.main()
