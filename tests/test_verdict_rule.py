"""VRD-01: seven-line outcome rule, boundaries, property scope and policy copy."""

import copy
import unittest
from datetime import date
from decimal import Decimal as D

from crecredit import cre_book, cre_decide, policy, rows
from tests.evidence import write_evidence
from tests.fixtures.flags.make_flags import rows_for_case

PREFIX = "L6"
MONTH = "202610"
POLICY = policy.load()

OUTCOMES = (
    "not graded (liquidated)",
    "not graded (defeased)",
    "not completed (data missing)",
    "decline to refinance",
    "watch-list",
    "refinance with conditions",
    "renew / refinance as proposed",
)


def by_id(result):
    return {row["id"]: row for row in result}


def clean_rows(dscr="1.30", dscr_uw="1.40", ltv="0.65", balance="10000000",
               s1="12000000", s2="12000000", period="2026-10-31",
               maturity="2030-10-31", prefix=PREFIX):
    source = rows_for_case("returned_special_servicing", prefix, MONTH)
    result = []
    for row in source:
        item = dict(row)
        element = item.get("element")
        if item.get("id") == "{0}_dscr".format(prefix):
            item = rows.derived(
                item["id"], D(dscr), item.get("inputs", []), item.get("formula", "")
            )
        elif element == "reportingPeriodEndDate":
            item["raw_text"] = period
        elif element == "maturityDate":
            item["raw_text"] = maturity
        result.append(item)
    result.extend([
        rows.derived(
            "{0}_balance".format(prefix), D(balance), [],
            "{0}_balance".format(prefix),
        ),
        rows.derived(
            "{0}_ltv".format(prefix), D(ltv), [],
            "{0}_balance / {0}_valuation".format(prefix),
        ),
        rows.derived(
            "{0}_S1_amount".format(prefix), D(s1), [], "s1",
        ),
        rows.derived(
            "{0}_S2_amount".format(prefix), D(s2), [], "s2",
        ),
        rows.derived(
            "{0}_dscr_uw".format(prefix), D(dscr_uw), [], "uw",
        ),
    ])
    return result


def prop_rows(dscr="1.30", maturity="2030-06-30", ltv="0.65"):
    return [
        rows.derived("prop_dscr", D(dscr), ["prop_noi"], "prop_noi"),
        rows.data_row(
            "prop_maturity_date", "", "", "user", "user-stated",
            "interview:maturity_date", maturity, "2026-10-31",
        ),
        rows.derived("prop_balance", D("10000000"), [], "prop_loan_amount"),
        rows.derived("prop_ltv", D(ltv), [], "prop_balance / prop_value"),
        rows.derived("prop_S1_amount", D("12000000"), [], "s1"),
        rows.derived("prop_S2_amount", D("12000000"), [], "s2"),
    ]


def evaluate(source, mode="loan", pol=POLICY, as_of=None, prefix=PREFIX):
    flags = cre_book.flags(prefix, {MONTH: source}, pol, mode, as_of)
    deciding = list(source) + flags
    verdict = by_id(cre_decide.decide(prefix, deciding, pol, mode))
    return verdict, by_id(flags)


class VerdictRuleTests(unittest.TestCase):
    def assert_line(self, verdict, line, outcome=None):
        prefix = "prop" if "prop_rule_line" in verdict else PREFIX
        rule = verdict["{0}_rule_line".format(prefix)]
        self.assertEqual(rule["value"], D(line))
        self.assertEqual(rule["formula"], str(line))
        self.assertEqual(rule["policy_line"], "rule_{0}".format(line))
        self.assertEqual(rule["kind"], "derived")
        note = verdict["{0}_outcome".format(prefix)]
        self.assertEqual(note["kind"], "note")
        self.assertEqual(note["text"], outcome or OUTCOMES[line - 1])
        self.assertEqual(note["outcome"], outcome or OUTCOMES[line - 1])
        self.assertEqual(note["policy_line"], "rule_{0}".format(line))
        self.assertTrue(all(isinstance(i, str) for i in rule["inputs"]))

    def test_one_fixture_per_rule_line(self):
        missing = clean_rows()
        missing = [
            rows.note("L6_dscr", "not computed (NOI missing)", [])
            if row.get("id") == "L6_dscr" else row
            for row in missing
        ]
        fixtures = (
            rows_for_case("liquidated", PREFIX, MONTH),
            rows_for_case("defeased", PREFIX, MONTH),
            missing,
            rows_for_case("f1_dscr_below", PREFIX, MONTH),
            rows_for_case("f4_maturity_near", PREFIX, MONTH),
            clean_rows(dscr="1.20"),
            clean_rows(),
        )
        for line, source in enumerate(fixtures, 1):
            with self.subTest(line=line):
                verdict, _ = evaluate(source)
                self.assert_line(verdict, line)

    def test_dscr_boundaries(self):
        checks = (
            ("1.00", 6),
            ("0.9999", 4),
            ("1.2499", 6),
            ("1.25", 7),
        )
        for dscr, line in checks:
            with self.subTest(dscr=dscr):
                verdict, flags = evaluate(clean_rows(dscr=dscr, dscr_uw="1.00"))
                self.assert_line(verdict, line)
                raised = flags["{0}_F1_M{1}".format(PREFIX, MONTH)]["raised"]
                self.assertEqual(raised, D(dscr) < D("1.00"))

    def test_ltv_boundaries(self):
        for ltv, line in (("0.85", 7), ("0.8501", 6)):
            with self.subTest(ltv=ltv):
                verdict, _ = evaluate(clean_rows(ltv=ltv))
                self.assert_line(verdict, line)

    def test_maturity_boundaries(self):
        for maturity, line in (("2027-10-30", 5), ("2027-11-30", 7)):
            with self.subTest(maturity=maturity):
                source = clean_rows(
                    period="2026-10-30", maturity=maturity, dscr="1.30"
                )
                verdict, flags = evaluate(source)
                self.assert_line(verdict, line)
                raised = flags["{0}_F4_M{1}".format(PREFIX, MONTH)]["raised"]
                self.assertEqual(raised, line == 5)

    def test_property_mode_only_f1_and_f4_can_fire(self):
        as_of = date(2026, 10, 31)
        for source, line in (
            (prop_rows(dscr="0.95", maturity="2027-06-30"), 4),
            (prop_rows(dscr="1.30", maturity="2027-06-30"), 5),
            (prop_rows(dscr="1.30", maturity="2030-06-30"), 7),
        ):
            with self.subTest(line=line):
                verdict, flags = evaluate(
                    source, mode="property", as_of=as_of, prefix="prop"
                )
                rule = verdict["prop_rule_line"]
                self.assertEqual(rule["value"], D(line))
                self.assertEqual(rule["policy_line"], "rule_{0}".format(line))
                self.assertEqual(
                    verdict["prop_outcome"]["text"], OUTCOMES[line - 1]
                )
                for number, name in (
                    (2, "F2"), (3, "F3"), (5, "F5"), (6, "F6"), (7, "F7")
                ):
                    row = flags["prop_{0}_M{1}".format(name, MONTH)]
                    self.assertEqual(
                        row["text"], "not applicable (property interview)"
                    )
                    self.assertIsNone(row["raised"])

    def test_policy_copy_changes_line(self):
        changed = copy.deepcopy(POLICY)
        changed["desk_dscr_min"]["value"] = "1.50"
        source = clean_rows(dscr="1.35")
        baseline, _ = evaluate(source)
        copied, _ = evaluate(source, pol=changed)
        self.assert_line(baseline, 7)
        self.assert_line(copied, 6)

    def test_missing_or_not_sized_structures_force_line_6(self):
        not_sized = clean_rows(dscr="1.30", s1="5000000", s2="6000000")
        verdict, _ = evaluate(not_sized)
        self.assert_line(verdict, 6)

        notes = [
            rows.note("L6_S1_amount", "not sized (NOI not positive)", []),
            rows.note("L6_S2_amount", "not sized (NOI not positive)", []),
        ]
        noted = [
            row for row in clean_rows(dscr="1.30")
            if row.get("id") not in ("L6_S1_amount", "L6_S2_amount")
        ] + notes
        self.assert_line(evaluate(noted)[0], 6)

        absent = [
            row for row in clean_rows(dscr="1.30")
            if row.get("id") not in ("L6_S1_amount", "L6_S2_amount")
        ]
        self.assert_line(evaluate(absent)[0], 6)

    def test_evidence_vrd01_verdict_rule(self):
        fixtures = (
            rows_for_case("liquidated", PREFIX, MONTH),
            rows_for_case("defeased", PREFIX, MONTH),
            [rows.note("L6_dscr", "not computed (NOI missing)", [])
             if row.get("id") == "L6_dscr" else row
             for row in clean_rows()],
            rows_for_case("f1_dscr_below", PREFIX, MONTH),
            rows_for_case("f4_maturity_near", PREFIX, MONTH),
            clean_rows(dscr="1.20"),
            clean_rows(),
        )
        lines = [evaluate(source)[0]["L6_rule_line"]["value"] for source in fixtures]
        self.assertEqual(lines, [D(n) for n in range(1, 8)])
        boundaries = (
            ("1.00", 6), ("0.9999", 4), ("1.2499", 6), ("1.25", 7),
        )
        matched = sum(
            1 for value, line in boundaries
            if evaluate(clean_rows(dscr=value, dscr_uw="1.00"))[0]["L6_rule_line"]["value"] == D(line)
        )
        for ltv, line in (("0.85", 7), ("0.8501", 6)):
            matched += evaluate(clean_rows(ltv=ltv))[0]["L6_rule_line"]["value"] == D(line)
        for maturity, line in (("2027-10-30", 5), ("2027-11-30", 7)):
            source = clean_rows(period="2026-10-30", maturity=maturity)
            matched += evaluate(source)[0]["L6_rule_line"]["value"] == D(line)
        self.assertEqual(matched, 8)
        changed = copy.deepcopy(POLICY)
        changed["desk_dscr_min"]["value"] = "1.50"
        policy_line = evaluate(clean_rows(dscr="1.35"), pol=changed)[0][
            "L6_rule_line"
        ]["value"]
        self.assertEqual(policy_line, D(6))
        write_evidence("vrd01_verdict_rule", {
            "lines_matched": len(lines),
            "boundaries_matched": matched,
            "policy_copy_line": int(policy_line),
        })


if __name__ == "__main__":
    unittest.main()
