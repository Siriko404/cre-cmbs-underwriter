"""Handoff formatting and numeric/citation audit (NUM-03 / NUM-04)."""

import unittest
from decimal import Decimal

from crecredit import handoff, rows


HONEST_CLAIM = (
    "A reproducible commercial real estate credit prototype. "
    "For a public CMBS loan, code re-reads every SEC Form ABS-EE XML element "
    "and checks every AI-quoted 424B2 prospectus line; for a user-described "
    "property, inputs are user-stated and labelled as such; for Canadian "
    "multifamily properties and market exhibits, CMHC Rental Market Survey "
    "cells carry their reliability letters and cover 3+ unit rental apartments "
    "and row houses only. Code runs every calculation from one written policy "
    "file and writes all inputs and outputs to CSV. No machine learning. "
    "Not for credit approval; policy limits are desk choices, and the 85% US "
    "supervisory LTV ceiling reference (12 CFR Part 34, Subpart D, Appendix A) "
    "is unverified until R0-2 completes."
)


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

    def test_fmt_rounds_half_up(self):
        self.assertEqual(handoff.fmt("x", Decimal("2.265")), "2.27x")
        self.assertEqual(handoff.fmt("pct", Decimal("0.6545")), "65.5%")

    def test_fmt_negatives_per_g7(self):
        self.assertEqual(handoff.fmt("x", Decimal("-0.5")), "-0.50x")
        self.assertEqual(
            handoff.fmt("money", Decimal("-100000"), "USD"), "-100,000 USD"
        )
        self.assertEqual(handoff.fmt("count", Decimal("-12")), "-12")
        self.assertEqual(handoff.fmt("year", Decimal("-2032")), "-2032")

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

    def test_signed_figures_audited(self):
        self.assertEqual(
            handoff.audit("Coupon -5.0%", [], []),
            ["uncited number -5.0% on line 1"],
        )
        self.assertEqual(
            handoff.audit("Coupon -5.0% [L6_c]", [], [calc("L6_c", "-0.08")]),
            ["mismatch -5.0% vs L6_c=-0.08"],
        )
        self.assertEqual(
            handoff.audit("Shock -10% and -20% plus +50 bp", [], []), []
        )

    def test_hyphen_adjacent_numbers_audited(self):
        self.assertEqual(
            handoff.audit("range 12-18 months", [], []),
            ["uncited number 12 on line 1", "uncited number 18 on line 1"],
        )
        self.assertEqual(
            handoff.audit("range 2026-2032", [], []),
            ["uncited number 2026 on line 1", "uncited number 2032 on line 1"],
        )

    def test_hyphen_adjacent_number_mismatch(self):
        self.assertEqual(
            handoff.audit(
                "range 12-18 months [L6_x]", [], [calc("L6_x", "99")]
            ),
            ["mismatch 12 vs L6_x=99", "mismatch 18 vs L6_x=99"],
        )

    def test_negative_fmt_output_round_trips(self):
        cases = [
            ("x", "-2.2647", None, "-2.2647"),
            ("money", "-1000", "USD", "-1000"),
            ("count", "-12", None, "-12"),
            ("year", "-2032", None, "-2032"),
            ("pct", "-0.0805", None, "-0.0805"),
        ]
        for style, value, currency, stored in cases:
            with self.subTest(style=style):
                printed = handoff.fmt(style, Decimal(value), currency)
                self.assertEqual(
                    handoff.audit(handoff.cite(printed, "L6_v"), [], [calc("L6_v", stored)]),
                    [],
                )

    def test_nearest_following_tag_pairs(self):
        self.assertEqual(
            handoff.audit(
                "DSCR is 2.26x for the loan [L6_dscr]",
                [], [calc("L6_dscr", "2.2647")],
            ),
            [],
        )

    def test_pairing_is_per_table_cell(self):
        md = "| A 999.9 | B 2.26x [L6_dscr] |"
        self.assertEqual(
            handoff.audit(md, [], [calc("L6_dscr", "2.2647")]),
            ["uncited number 999.9 on line 1"],
        )

    def test_address_needs_filed_quote(self):
        row = data(
            "L6_quote", None, cls="filed", source="prospectus",
            quote="Address 123 Main Street, Suite 400",
        )
        allowed = "Address 123 Main Street [L6_quote]"
        self.assertEqual(handoff.audit(allowed, [row], []), [])
        bare = "Address 123 Main Street"
        self.assertEqual(
            handoff.audit(bare, [row], []),
            ["uncited number 123 on line 1"],
        )

    def test_address_exempt_when_quote_contains_segment(self):
        row = data(
            "L6_quote", None, cls="filed", source="prospectus",
            quote="123 Main Street, Suite 400",
        )
        self.assertEqual(handoff.audit("123 Main Street [L6_quote]", [row], []), [])

    def test_address_exemption_is_one_directional(self):
        row = data(
            "L6_q", "1", cls="filed", source="prospectus",
            quote="123 Main Street",
        )
        self.assertEqual(
            handoff.audit(
                "123 Main Street and 456 Oak Avenue [L6_q]", [row], []
            ),
            ["mismatch 123 vs L6_q=1", "mismatch 456 vs L6_q=1"],
        )

    def test_x_and_percent_suffix_audited(self):
        self.assertEqual(
            handoff.audit("2.26x [L6_dscr]", [], [calc("L6_dscr", "2.2647")]),
            [],
        )
        self.assertEqual(
            handoff.audit("2.27x [L6_dscr]", [], [calc("L6_dscr", "2.2647")]),
            ["mismatch 2.27x vs L6_dscr=2.2647"],
        )
        self.assertEqual(
            handoff.audit("65.5% [L6_ltv]", [], [calc("L6_ltv", "0.655094")]),
            [],
        )
        self.assertEqual(
            handoff.audit("65.5% [L6_ltv]", [], [calc("L6_ltv", "0.65")]),
            ["mismatch 65.5% vs L6_ltv=0.65"],
        )

    def test_hyphen_asset_citation(self):
        line = "Balance 40,000,000 USD [L12-029_balance]"
        self.assertEqual(
            handoff.audit(line, [], [calc("L12-029_balance", "40000000")]), []
        )
        self.assertEqual(
            handoff.audit(line, [], []),
            ["unknown row L12-029_balance"],
        )

    def test_non_figures_d30(self):
        page = "\n".join([
            "Form 424B2; coverage 3+ units; threshold 10,000+ population.",
            "1 Bedroom, Oct-24, R0-2, 12 CFR Part 34.",
            HONEST_CLAIM,
        ])
        self.assertEqual(handoff.audit(page, [], []), [])

    def test_token_rule(self):
        page = "\n".join([
            "L6 S1 424B2 ABS-EE",
            "1. First item",
            "2. Second item",
        ])
        self.assertEqual(handoff.audit(page, [], []), [])
        self.assertEqual(
            handoff.audit("3. Third item", [], []), []
        )
        self.assertEqual(
            handoff.audit("2.26x trailing [L6_dscr]", [],
                          [calc("L6_dscr", "2.2647")]),
            [],
        )


if __name__ == "__main__":
    unittest.main()
