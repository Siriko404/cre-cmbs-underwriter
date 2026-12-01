"""Sensitivity shocks on Decimal rows (s.5.3)."""

import copy
import unittest
from decimal import Decimal as D, getcontext

from crecredit import cre_sensitivity, cre_structures, policy, rows

getcontext().prec = 28

PREFIX = "T"
POLICY = policy.load()
TAGS = ("noi_m10", "noi_m20", "cap_p50", "cap_p100",
        "rate_p100", "rate_p200")


def mortgage_constant(rate, years):
    monthly = rate / D(12)
    return D(12) * monthly / (D(1) - (D(1) + monthly) ** (-D(12) * years))


def base_rows(rate=D("0.05"), annualization="annual (debt service / P&I)",
              noi=D("1e6"), ds=D("700000"), cap_rate=D(1) / D(15)):
    values = {
        "noi": noi,
        "ds": ds,
        "dscr": noi / ds if ds != 0 else D(1),
        "balance": D("1e7"),
        "valuation": D("1.5e7"),
        "cap_rate": cap_rate,
        "rate": rate,
    }
    out = [rows.derived(PREFIX + "_" + name, value, [], name)
           for name, value in values.items()]
    out.append(rows.note(PREFIX + "_annualization", annualization, []))
    return out


class SensitivityTests(unittest.TestCase):
    def row(self, result, row_id):
        for row in result:
            if row["id"] == row_id:
                return row
        self.fail("missing row " + row_id)

    def figure(self, result, row_id):
        row = self.row(result, row_id)
        self.assertEqual(row["kind"], "derived", row_id)
        self.assertIsInstance(row["value"], D, row_id)
        return row["value"]

    def close(self, actual, expected, row_id):
        self.assertLess(abs(actual - expected), D("1e-9"), row_id)

    def test_constant(self):
        constant = cre_sensitivity.constant
        self.assertAlmostEqual(
            constant(D("0.06"), D(30)), D("0.07194606301833028735"),
            delta=D("1e-12"),
        )
        self.assertEqual(constant(D("0"), D(25)), D(1) / D(25))

    def test_shared_value_helpers(self):
        self.assertIs(cre_structures.as_decimal, cre_sensitivity.as_decimal)
        self.assertIs(cre_structures.index_rows, cre_sensitivity.index_rows)
        self.assertIs(cre_structures.row_number, cre_sensitivity.row_number)
        index = cre_sensitivity.index_rows(base_rows())
        self.assertEqual(
            cre_sensitivity.row_number(index, PREFIX + "_noi"), D("1e6"),
        )
        self.assertIsNone(
            cre_sensitivity.row_number(index, PREFIX + "_annualization"),
        )
        self.assertEqual(cre_sensitivity.as_decimal("1.5"), D("1.5"))
        self.assertIsNone(cre_sensitivity.as_decimal(True))

    def test_rate_above_one_noted(self):
        result = cre_sensitivity.sensitivity(
            PREFIX, base_rows(rate=D("1.5")), POLICY,
        )
        for tag in ("rate_p100", "rate_p200"):
            row = self.row(result, PREFIX + "_" + tag + "_dscr")
            self.assertEqual(row["kind"], "note", row["id"])
            self.assertEqual(row["text"], "rate is not a decimal fraction")

    def test_nonpositive_noi_all_notes(self):
        # C-NOI: negative NOI computes spec 5.3 sensitivities; NOI = 0 guards zero denominators
        neg_cap = D("-200000") / D("15000000")
        neg = cre_sensitivity.sensitivity(
            PREFIX, base_rows(noi=D("-200000"), cap_rate=neg_cap), POLICY,
        )
        self.close(self.figure(neg, PREFIX + "_noi_m10_dscr"), D("-180000") / D("700000"), "noi_m10_dscr")
        self.close(self.figure(neg, PREFIX + "_noi_m10_ltv"), D("10000000") / (D("-180000") / neg_cap), "noi_m10_ltv")
        self.close(
            self.figure(neg, PREFIX + "_cap_p50_ltv"),
            D("10000000") / (D("-200000") / (neg_cap + D("0.005"))),
            "cap_p50_ltv",
        )
        zero = cre_sensitivity.sensitivity(
            PREFIX, base_rows(noi=D("0"), cap_rate=D("0")), POLICY,
        )
        for tag in ("noi_m10", "noi_m20", "cap_p50", "cap_p100"):
            row = self.row(zero, PREFIX + "_" + tag + "_ltv")
            self.assertEqual(row["kind"], "note", row["id"])
            self.assertIn("zero", row["text"], row["id"])

    def test_nonpositive_cap_rate_ltv_notes(self):
        # C-DIV: zero cap_rate returns zero-denominator note; negative cap_rate computes LTV
        zero = cre_sensitivity.sensitivity(
            PREFIX, base_rows(cap_rate=D("0")), POLICY,
        )
        for tag in ("noi_m10", "noi_m20"):
            row = self.row(zero, PREFIX + "_" + tag + "_ltv")
            self.assertEqual(row["kind"], "note", row["id"])
            self.assertEqual(
                row["text"], "not computed (cap rate is zero)",
                row["id"],
            )
        neg = cre_sensitivity.sensitivity(
            PREFIX, base_rows(cap_rate=D("-0.01")), POLICY,
        )
        for tag in ("noi_m10", "noi_m20", "cap_p50"):
            row = self.row(neg, PREFIX + "_" + tag + "_ltv")
            self.assertEqual(row["kind"], "derived", row["id"])
        cap100 = self.row(neg, PREFIX + "_cap_p100_ltv")
        self.assertEqual(cap100["kind"], "note")
        self.assertEqual(cap100["text"], "not computed (shocked cap rate is zero)")
        noted = [
            rows.note(PREFIX + "_cap_rate", "not computed (cap missing)", [])
            if row["id"] == PREFIX + "_cap_rate" else row
            for row in base_rows()
        ]
        result = cre_sensitivity.sensitivity(PREFIX, noted, POLICY)
        for tag in ("noi_m10", "cap_p50"):
            row = self.row(result, PREFIX + "_" + tag + "_ltv")
            self.assertEqual(
                row["text"], "not computed (cap rate not computed)",
                row["id"],
            )

    def test_nonpositive_debt_service_dscr_notes(self):
        for ds in (D("0"), D("-700000")):
            result = cre_sensitivity.sensitivity(
                PREFIX, base_rows(ds=ds), POLICY,
            )
            for tag in ("noi_m10", "noi_m20"):
                row = self.row(result, PREFIX + "_" + tag + "_dscr")
                self.assertEqual(row["kind"], "note", row["id"])
                self.assertEqual(
                    row["text"],
                    "not computed (debt service is zero or missing)",
                    row["id"],
                )

    def test_refinance_amortization_from_policy(self):
        pol = copy.deepcopy(POLICY)
        pol["sensitivity"]["refinance_amortization_years"] = "15"
        result = cre_sensitivity.sensitivity(PREFIX, base_rows(), pol)
        years = D(15)
        for bp, tag in ((100, "rate_p100"), (200, "rate_p200")):
            want = D("1e6") / (
                D("1e7") * mortgage_constant(D("0.05") + D(bp) / D(10000),
                                             years)
            )
            self.close(
                self.figure(result, PREFIX + "_" + tag + "_dscr"),
                want, tag,
            )

    def test_shocks(self):
        result = cre_sensitivity.sensitivity(PREFIX, base_rows(), POLICY)
        expected = {
            "noi_m10_dscr": D("1.285714285714285714285714286"),
            "noi_m10_ltv": D("0.7407407407407407407407407407"),
            "noi_m20_dscr": D("1.142857142857142857142857143"),
            "noi_m20_ltv": D("0.8333333333333333333333333333"),
            "cap_p50_dscr": D("1.428571428571428571428571429"),
            "cap_p50_ltv": D("0.7166666666666666666666666666"),
            "cap_p100_dscr": D("1.428571428571428571428571429"),
            "cap_p100_ltv": D("0.7666666666666666666666666665"),
            "rate_p100_dscr": D("1.389930119936127450139907626"),
            "rate_p100_ltv": D("0.6666666666666666666666666667"),
            "rate_p200_dscr": D("1.252563066231842616883148830"),
            "rate_p200_ltv": D("0.6666666666666666666666666667"),
        }
        for suffix, want in expected.items():
            row_id = PREFIX + "_" + suffix
            self.close(self.figure(result, row_id), want, row_id)
        self.assertEqual(len(result), len(expected))


if __name__ == "__main__":
    unittest.main()
