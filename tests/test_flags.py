"""FLG-01: ten planted flag cases, labels, property scope and watch changes."""

import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

from crecredit import cre_book, policy, rows
from tests.evidence import write_evidence
from tests.fixtures.flags.make_flags import CASES, rows_for_case

PREFIX = "L6"
MONTH = "202610"
POLICY = policy.load()

EXPECTED = {
    "f1_dscr_below": ("dscr_below_floor",),
    "f2_dscr_drop": ("dscr_drop",),
    "f3_occupancy_drop": ("occupancy_drop",),
    "f4_maturity_near": ("maturity_near",),
    "f5_payment_late": ("payment_not_current",),
    "f6_special_servicing": ("special_servicing",),
    "f7_modification_code": ("modified",),
    "liquidated": (),
    "defeased": (),
    "returned_special_servicing": (),
}
NAMES = (
    "dscr_below_floor", "dscr_drop", "occupancy_drop", "maturity_near",
    "payment_not_current", "special_servicing", "modified",
)


def by_id(result):
    return {row["id"]: row for row in result}


def prop_f4_rows(maturity=None, value_date=None):
    result = [rows.derived("prop_dscr", D("1.30"), [], "prop_noi")]
    if maturity is not None:
        result.append(rows.data_row(
            "prop_maturity_date", "", "", "user", "user-stated",
            "interview:maturity_date", maturity, "2026-10-31",
        ))
    if value_date is not None:
        result.append(rows.data_row(
            "prop_value_date", "", "", "user", "user-stated",
            "interview:value_date", value_date, "2026-10-31",
        ))
    return result


def prop_f4(source, as_of):
    result = cre_book.flags("prop", {MONTH: source}, POLICY, "property", as_of)
    return by_id(result)["prop_F4_M{0}".format(MONTH)]


def raised_for(result):
    found = by_id(result)
    raised = []
    for number, name in enumerate(NAMES, 1):
        row = found.get("{0}_F{1}_M{2}".format(PREFIX, number, MONTH))
        if row is not None and row["raised"] is True:
            raised.append(name)
    return tuple(raised)


class FlagsTests(unittest.TestCase):
    def setUp(self):
        self.rows = {
            case: rows_for_case(case, PREFIX, MONTH) for case in CASES
        }
        self.results = {
            case: cre_book.flags(PREFIX, {MONTH: self.rows[case]}, POLICY, "loan")
            for case in CASES
        }

    def test_each_case_raises_only_its_planted_flag(self):
        matched = 0
        for case in CASES:
            with self.subTest(case=case):
                found = by_id(self.results[case])
                if case in ("liquidated", "defeased"):
                    self.assertNotIn(
                        "{0}_F1_M{1}".format(PREFIX, MONTH), found
                    )
                    matched += 1
                    continue
                raised = []
                for number, name in enumerate(NAMES, 1):
                    row_id = "{0}_F{1}_M{2}".format(PREFIX, number, MONTH)
                    self.assertIn(row_id, found, case)
                    row = found[row_id]
                    self.assertEqual(row["kind"], "note", row_id)
                    self.assertEqual(
                        row["policy_line"], "F{0}".format(number), row_id
                    )
                    self.assertIsNone(row["value"], row_id)
                    self.assertIn(
                        row["text"], ("raised", "not raised", "not reported"),
                        row_id,
                    )
                    self.assertIsInstance(row["raised"], bool, row_id)
                    if row["raised"] is True:
                        raised.append(name)
                    else:
                        self.assertEqual(row["text"], "not raised", row_id)
                self.assertEqual(tuple(raised), EXPECTED[case], case)
                matched += 1
        self.assertEqual(matched, 10)

    def test_liquidated_and_defeased_are_labelled_not_flagged(self):
        for case, label in (("liquidated", "liquidated"), ("defeased", "defeased")):
            with self.subTest(case=case):
                found = by_id(self.results[case])
                label_row = found["{0}_label_M{1}".format(PREFIX, MONTH)]
                self.assertEqual(label_row["text"], "not graded ({0})".format(label))
                self.assertEqual(label_row["label"], label)
                self.assertFalse(label_row["graded"])
                self.assertEqual(
                    [rid for rid in found if "_F" in rid], [],
                )

    def test_returned_special_servicing_does_not_raise_f6(self):
        found = by_id(self.results["returned_special_servicing"])
        row = found["{0}_F6_M{1}".format(PREFIX, MONTH)]
        self.assertFalse(row["raised"])
        self.assertEqual(row["text"], "not raised")

    def test_f6_date_fallback_without_status_row(self):
        for case, expected in (
            ("f6_special_servicing", True),
            ("returned_special_servicing", False),
        ):
            with self.subTest(case=case):
                source = [
                    row for row in rows_for_case(case, PREFIX, MONTH)
                    if row.get("kind") == "xml"
                ]
                self.assertNotIn(
                    "{0}_special_servicing".format(PREFIX),
                    [row["id"] for row in source],
                )
                found = by_id(
                    cre_book.flags(PREFIX, {MONTH: source}, POLICY, "loan")
                )
                row = found["{0}_F6_M{1}".format(PREFIX, MONTH)]
                self.assertEqual(row["raised"], expected, case)
                self.assertEqual(
                    row["text"], "raised" if expected else "not raised"
                )

    def test_f6_status_row_takes_precedence_over_dates(self):
        source = [
            row for row in rows_for_case("f6_special_servicing", PREFIX, MONTH)
            if row.get("kind") == "xml"
        ]
        status = rows.note(
            "{0}_special_servicing".format(PREFIX), "special servicing not active",
            [], "", "",
        )
        status.update({"active": False})
        source.append(status)
        found = by_id(
            cre_book.flags(PREFIX, {MONTH: source}, POLICY, "loan")
        )
        row = found["{0}_F6_M{1}".format(PREFIX, MONTH)]
        self.assertFalse(row["raised"])

    def test_modification_code_raises_f7(self):
        found = by_id(self.results["f7_modification_code"])
        row = found["{0}_F7_M{1}".format(PREFIX, MONTH)]
        self.assertTrue(row["raised"])
        self.assertEqual(row["text"], "raised")

    def test_property_mode_only_allows_f1_and_f4(self):
        prop_rows = [
            rows.derived("prop_dscr", D("0.95"), ["prop_noi"], "prop_noi"),
            rows.data_row(
                "prop_maturity_date", "", "", "user", "user-stated",
                "interview:maturity_date", "2027-06-30", "2026-10-31",
            ),
        ]
        result = cre_book.flags(
            "prop", {"202610": prop_rows}, POLICY, "property", date(2026, 10, 31)
        )
        found = by_id(result)
        for number in (1, 4):
            row = found["prop_F{0}_M{1}".format(number, MONTH)]
            self.assertTrue(row["raised"], row["id"])
            self.assertEqual(row["text"], "raised")
        for number in (2, 3, 5, 6, 7):
            row = found["prop_F{0}_M{1}".format(number, MONTH)]
            self.assertIsNone(row["raised"], row["id"])
            self.assertEqual(row["text"], "not applicable (property interview)")

    def test_watch_mode_reports_changed_flags_per_month(self):
        rows_by_month = {
            "202609": rows_for_case("returned_special_servicing", PREFIX, "202609"),
            "202610": rows_for_case("f3_occupancy_drop", PREFIX, "202610"),
        }
        result = cre_book.flags(PREFIX, rows_by_month, POLICY, "watch")
        found = by_id(result)
        for number in range(1, 8):
            first = found["{0}_F{1}_changed_M202609".format(PREFIX, number)]
            self.assertEqual(first["text"], "not reported")
            self.assertIsNone(first["changed"])
            self.assertEqual(first["policy_line"], "F{0}".format(number))
            later = found["{0}_F{1}_changed_M202610".format(PREFIX, number)]
            self.assertEqual(
                later["text"], "changed" if number == 3 else "unchanged"
            )
            self.assertEqual(later["policy_line"], "F{0}".format(number))

    def test_loan_mode_has_no_changed_rows(self):
        found = by_id(self.results["f1_dscr_below"])
        self.assertEqual(
            [rid for rid in found if "_changed_" in rid], []
        )

    def test_property_f4_counts_from_as_of_not_value_date(self):
        source = prop_f4_rows(
            maturity="2035-06-30", value_date="2020-01-01"
        )
        row = prop_f4(source, date(2026, 10, 31))
        self.assertEqual(row["text"], "not raised")
        self.assertFalse(row["raised"])

    def test_property_f4_defaults_to_today_utc(self):
        today = datetime.now(timezone.utc).date()
        try:
            far = today.replace(year=today.year + 2)
        except ValueError:
            far = today.replace(year=today.year + 2, day=28)
        near = today + timedelta(days=60)
        self.assertEqual(prop_f4(prop_f4_rows(far.isoformat()), None)["text"],
                         "not raised")
        self.assertEqual(prop_f4(prop_f4_rows(near.isoformat()), None)["text"],
                         "raised")
        self.assertEqual(prop_f4(prop_f4_rows(), None)["text"], "not reported")
        self.assertIsNone(prop_f4(prop_f4_rows(), None)["raised"])

    def test_evidence_flg01_flags(self):
        matched = sum(
            1 for case in CASES
            if raised_for(self.results[case]) == EXPECTED[case]
        )
        self.assertEqual(matched, 10)
        write_evidence("flg01_flags", {"matched": matched, "total": 10})


if __name__ == "__main__":
    unittest.main()
