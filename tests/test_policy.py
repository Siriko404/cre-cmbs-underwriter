"""s.6 policy table, numeric accessor, data-row projection and mortgage constant."""

import json
import unittest
from decimal import Decimal as D

from crecredit import mathx, paths, policy


P1_LABEL = (
    "US supervisory ceiling reference "
    "(12 CFR Part 34, Subpart D, Appendix A; improved property 85%)"
)


class PolicyTests(unittest.TestCase):
    def test_values_match_spec_section_6(self):
        p = policy.load()
        for key, want in [
            ("ltv_ceiling_improved", "0.85"), ("desk_ltv_limit", "0.85"),
            ("desk_dscr_min", "1.25"), ("desk_debt_yield_min", "0.09"),
            ("flags.dscr_below_floor", "1.00"), ("flags.dscr_drop", "0.20"),
            ("flags.occupancy_drop", "0.10"), ("flags.maturity_near_months", "12"),
            ("structures.S1.rate_add", "0"),
            ("structures.S1.amortization_years", "30"),
            ("structures.S1.dscr_covenant", "1.25"),
            ("structures.S2.rate_add", "0.0025"),
            ("structures.S2.amortization_years", "25"),
            ("structures.S2.dscr_covenant", "1.30"),
            ("sizing.dscr", "1.25"), ("sizing.ltv", "0.85"),
            ("sizing.debt_yield", "0.09"),
        ]:
            self.assertEqual(policy.value(p, key), D(want), key)

    def test_cut_keys_absent(self):
        p = policy.load()
        self.assertNotIn("ltv_ceiling_construction", p)
        self.assertNotIn("discount_rate", p)

    def test_p1_label(self):
        self.assertEqual(policy.load()["ltv_ceiling_improved"]["label"], P1_LABEL)

    def test_source_is_spec_section_6(self):
        self.assertEqual(policy.load()["_source"], "s.6 of the cre-credit design")

    def test_data_rows_shape(self):
        rows = policy.data_rows(policy.load(), "2026-11-24")
        by_id = {r["id"]: r for r in rows}
        self.assertIn("policy_desk_dscr_min", by_id)
        self.assertIn("policy_structures_S1_rate_add", by_id)
        row = by_id["policy_desk_dscr_min"]
        self.assertEqual(row["value"], D("1.25"))
        self.assertEqual(row["class"], "assumption")
        self.assertEqual(row["source"], "data/cre_policy.json")
        self.assertEqual(row["locator"], "desk_dscr_min")
        self.assertEqual(row["as_of"], "2026-11-24")

    def test_policy_list_rows(self):
        by_id = {
            row["id"]: row
            for row in policy.data_rows(policy.load(), "2026-11-24")
        }
        for row_id, value, unit in [
            ("policy_sensitivity_noi_0", D("-0.10"), "ratio"),
            ("policy_sensitivity_cap_rate_bp_0", D("50"), "bp"),
        ]:
            self.assertIn(row_id, by_id, row_id)
            self.assertEqual(by_id[row_id]["value"], value, row_id)
            self.assertEqual(by_id[row_id]["unit"], unit, row_id)
        self.assertEqual(
            by_id["policy_flags_maturity_near_months"]["unit"], "months"
        )
        self.assertEqual(by_id["policy_sizing_dscr"]["unit"], "x")

    def test_loan_fields_has_opex(self):
        with open(paths.data_dir() / "loan_fields.json", encoding="utf-8") as fh:
            fields = json.load(fh)
        self.assertIn(
            "mostRecentOperatingExpensesAmount", json.dumps(fields)
        )

    def test_constant(self):
        self.assertAlmostEqual(
            mathx.constant(D("0.06"), D(30)),
            D("0.07194606301833028735"), delta=D("1e-12"),
        )
        self.assertEqual(mathx.constant(D("0"), D(25)), D(1) / D(25))

    def test_loan_fields_has_modification_indicator(self):
        with open(paths.data_dir() / "loan_fields.json", encoding="utf-8") as fh:
            fields = json.load(fh)
        self.assertIn(
            "reportPeriodModificationIndicator", json.dumps(fields)
        )

    def test_placeholder_tables(self):
        cities = json.loads(
            (paths.data_dir() / "cmhc_cities.json").read_text(encoding="utf-8")
        )
        self.assertEqual(cities, {"r0": "R0-1 pending", "cities": []})
        endpoints = json.loads(
            (paths.data_dir() / "sec_endpoints.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            endpoints, {"r0": "R0-3 pending", "entity_search": None}
        )


if __name__ == "__main__":
    unittest.main()
