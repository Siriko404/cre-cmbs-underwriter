"""Refinance sizing, structures and policy checks (s.5.4)."""

import ast
import unittest
from decimal import Decimal as D, getcontext

from crecredit import cite, cre_sensitivity, cre_structures, policy, rows

getcontext().prec = 28

PREFIX = "T"
POLICY = policy.load()


def base_rows(noi=D("1e6"), ds=D("700000"), balance=D("1e7"),
              valuation=D("1.5e7"), rate=D("0.05"),
              annualization="annual (debt service / P&I)"):
    values = {
        "noi": noi,
        "ds": ds,
        "dscr": noi / ds,
        "balance": balance,
        "valuation": valuation,
        "rate": rate,
    }
    out = [rows.derived(PREFIX + "_" + name, value, [], name)
           for name, value in values.items()]
    out.append(rows.note(PREFIX + "_annualization", annualization, []))
    return out


class StructureTests(unittest.TestCase):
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

    def call(self, run_rows=None):
        return cre_structures.structures(
            PREFIX,
            run_rows if run_rows is not None else base_rows(),
            POLICY,
            "loan",
        )

    def test_structures(self):
        result = self.call()
        expected = {
            "S1_rate": D("0.05"),
            "S1_constant": D("0.06441859476145667817941910727"),
            "S1_amount_dscr": D("12418774.46973836847810812171"),
            "S1_amount_ltv": D("12750000"),
            "S1_amount_dy": D("11111111.11111111111111111111"),
            "S1_amount": D("11111111.11111111111111111111"),
            "S1_dscr_at_amount": D("1.397112127845566453787163693"),
            "S2_rate": D("0.0525"),
            "S2_constant": D("0.07190972582055310755625345379"),
            "S2_amount_dscr": D("11125059.80062220525596914751"),
            "S2_amount_ltv": D("12750000"),
            "S2_amount_dy": D("11111111.11111111111111111111"),
            "S2_amount": D("11111111.11111111111111111111"),
            "S2_dscr_at_amount": D("1.251569227569998091296529096"),
        }
        for suffix, want in expected.items():
            row_id = PREFIX + "_" + suffix
            self.close(self.figure(result, row_id), want, row_id)
        for structure in ("S1", "S2"):
            row = self.row(result, PREFIX + "_" + structure + "_binding")
            self.assertEqual(row["text"], "debt_yield", row["id"])
            self.assertEqual(row["binding"], "debt_yield", row["id"])
        for structure, want in (("S1", True), ("S2", False)):
            row = self.row(result, PREFIX + "_" + structure + "_covenant_ok")
            self.assertIs(row["ok"], want, row["id"])
            self.assertEqual(row["text"], "pass" if want else "fail", row["id"])

    def test_not_sized_reasons(self):
        cases = [
            (dict(annualization="period (3 months; ratio = 0.25)"),
             "not sized (statement period under 6 months)"),
            (dict(noi=D("0")), "not sized (NOI not positive)"),
        ]
        for overrides, want in cases:
            result = self.call(base_rows(**overrides))
            for structure in ("S1", "S2"):
                for suffix in ("amount_dscr", "amount_ltv", "amount_dy",
                               "amount"):
                    row = self.row(
                        result, PREFIX + "_" + structure + "_" + suffix,
                    )
                    self.assertEqual(row["kind"], "note", row["id"])
                    self.assertEqual(row["text"], want, row["id"])

    def test_not_sized_all_nine_ids(self):
        suffixes = (
            "rate", "constant", "amount_dscr", "amount_ltv", "amount_dy",
            "amount", "binding", "dscr_at_amount", "covenant_ok",
        )
        result = self.call(base_rows(
            annualization="period (3 months; ratio = 0.25)"
        ))
        for structure in ("S1", "S2"):
            for suffix in suffixes:
                row = self.row(
                    result, PREFIX + "_" + structure + "_" + suffix
                )
                self.assertEqual(row["kind"], "note", row["id"])
                self.assertTrue(
                    row["text"].startswith("not sized ("), row["id"]
                )

    def test_formulas_parse(self):
        sens_values = {
            "noi": D("1e6"), "ds": D("700000"), "dscr": D("1.4"),
            "balance": D("1e7"), "valuation": D("1.5e7"),
            "cap_rate": D(1) / D(15), "rate": D("0.05"),
        }
        sens_base = [
            rows.derived(PREFIX + "_" + name, value, [], name)
            for name, value in sens_values.items()
        ]
        sens_base.append(
            rows.note(PREFIX + "_annualization", "annual (test)", [])
        )
        sens_rows = cre_sensitivity.sensitivity(PREFIX, sens_base, POLICY)

        for result in (self.call(), sens_rows):
            source = (sens_base if result is sens_rows else base_rows()) + result
            values = {
                row["id"]: D(str(row["value"]))
                for row in source if row.get("value") is not None
            }
            parsed = 0
            for row in result:
                if row["kind"] != "derived":
                    continue
                tree = ast.parse(row["formula"], mode="eval")
                actual = cite._eval_node(tree, values)
                expected = D(str(row["value"]))
                tolerance = max(D("1e-9"), abs(expected) * D("1e-9"))
                self.assertLessEqual(
                    abs(actual - expected), tolerance, row["id"]
                )
                parsed += 1
            self.assertGreater(parsed, 0)

    def test_binding_tie_order(self):
        binding = cre_structures.binding_constraint
        self.assertEqual(binding(D("10"), D("10"), D("10")), "dscr")
        self.assertEqual(binding(D("20"), D("10"), D("10")), "ltv")
        self.assertEqual(binding(D("20"), D("20"), D("10")), "debt_yield")

    def test_policy_checks_boundaries(self):
        def result_for(balance, valuation, ds):
            return self.call(base_rows(
                balance=balance, valuation=valuation, ds=ds,
            ))

        def ok(result, line):
            return self.row(result, PREFIX + "_" + line + "_check")["ok"]

        ltv_pass = result_for(D("8500000"), D("1e7"), D("800000"))
        self.assertIs(ok(ltv_pass, "P1"), True)
        self.assertIs(ok(ltv_pass, "P3"), True)
        self.assertIs(ok(ltv_pass, "P4"), True)

        ltv_fail = result_for(D("8501000"), D("1e7"), D("800000"))
        self.assertIs(ok(ltv_fail, "P3"), False)

        dscr_pass = result_for(D("8500000"), D("1e7"), D("800000"))
        self.assertIs(ok(dscr_pass, "P4"), True)

        dscr_fail = result_for(
            D("8500000"), D("1e7"), D("1e6") / D("1.2499"),
        )
        self.assertIs(ok(dscr_fail, "P4"), False)

        for result in (ltv_pass, ltv_fail, dscr_pass, dscr_fail):
            for line in ("P1", "P3", "P4", "P5"):
                row = self.row(result, PREFIX + "_" + line + "_check")
                self.assertEqual(row["kind"], "note", row["id"])
                self.assertIsInstance(row["ok"], bool, row["id"])

    def test_policy_check_rows(self):
        result = self.call()
        for line, metric in (("P1", "ltv"), ("P3", "ltv"),
                             ("P4", "dscr"), ("P5", "debt_yield")):
            row = self.row(result, PREFIX + "_" + line + "_check")
            self.assertEqual(row["refs"], [PREFIX + "_" + metric], row["id"])
            self.assertEqual(row["policy_line"], line, row["id"])
            self.assertIn(row["text"], ("pass", "fail"), row["id"])

        missing_ltv = [row for row in base_rows()
                       if row["id"] != PREFIX + "_valuation"]
        result = self.call(missing_ltv)
        for line in ("P1", "P3"):
            row = self.row(result, PREFIX + "_" + line + "_check")
            self.assertEqual(row["text"], "not checked (ltv not computed)")
            self.assertIsNone(row["ok"], row["id"])

        noted_ltv = base_rows() + [
            rows.note(PREFIX + "_ltv", "not computed (valuation missing)", []),
        ]
        result = self.call(noted_ltv)
        for line in ("P1", "P3"):
            row = self.row(result, PREFIX + "_" + line + "_check")
            self.assertEqual(row["text"], "not checked (ltv not computed)")
            self.assertIsNone(row["ok"], row["id"])

        missing_dscr = [
            row for row in base_rows()
            if row["id"] not in (PREFIX + "_ds", PREFIX + "_dscr")
        ]
        result = self.call(missing_dscr)
        row = self.row(result, PREFIX + "_P4_check")
        self.assertEqual(row["text"], "not checked (dscr not computed)")
        self.assertIsNone(row["ok"])

        missing_dy = [row for row in base_rows()
                      if row["id"] != PREFIX + "_balance"]
        result = self.call(missing_dy)
        row = self.row(result, PREFIX + "_P5_check")
        self.assertEqual(
            row["text"], "not checked (debt_yield not computed)",
        )
        self.assertIsNone(row["ok"])


if __name__ == "__main__":
    unittest.main()
