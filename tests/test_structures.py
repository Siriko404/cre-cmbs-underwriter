"""Refinance sizing, structures and policy checks (s.5.4)."""

import unittest
from decimal import Decimal as D, getcontext

from crecredit import cre_structures, policy, rows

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
        self.assertIs(
            self.row(result, PREFIX + "_S1_covenant_ok")["ok"], True,
        )
        self.assertIs(
            self.row(result, PREFIX + "_S2_covenant_ok")["ok"], False,
        )

    def test_not_sized_reasons(self):
        cases = [
            (dict(annualization="period (3 months; ratio = 0.25)"),
             "not sized (unannualized sub-12-month NOI)"),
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

    def test_policy_checks_boundaries(self):
        def result_for(balance, valuation, ds):
            return self.call(base_rows(
                balance=balance, valuation=valuation, ds=ds,
            ))

        def status(result, line):
            return self.row(result, PREFIX + "_" + line + "_check")["status"]

        ltv_pass = result_for(D("8500000"), D("1e7"), D("800000"))
        self.assertEqual(status(ltv_pass, "P1"), "met")
        self.assertEqual(status(ltv_pass, "P3"), "met")
        self.assertEqual(status(ltv_pass, "P4"), "met")

        ltv_fail = result_for(D("8501000"), D("1e7"), D("800000"))
        self.assertEqual(status(ltv_fail, "P3"), "not met")

        dscr_pass = result_for(D("8500000"), D("1e7"), D("800000"))
        self.assertEqual(status(dscr_pass, "P4"), "met")

        dscr_fail = result_for(
            D("8500000"), D("1e7"), D("1e6") / D("1.2499"),
        )
        self.assertEqual(status(dscr_fail, "P4"), "not met")

        for result in (ltv_pass, ltv_fail, dscr_pass, dscr_fail):
            for line in ("P1", "P3", "P4", "P5"):
                row = self.row(result, PREFIX + "_" + line + "_check")
                self.assertEqual(row["kind"], "note", row["id"])
                self.assertIn(row["status"], ("met", "not met"), row["id"])


if __name__ == "__main__":
    unittest.main()
