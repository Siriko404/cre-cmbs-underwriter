"""Validation cases for property-mode answers (INT-02)."""

import json
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from crecredit import property_mode, rows

ROOT = Path(__file__).resolve().parents[1]
INT02 = ROOT / "tests" / "fixtures" / "property" / "int02"
BASE_OK = ROOT / "tests" / "fixtures" / "property" / "base_ok.json"

AS_OF = date(2026, 11, 24)
AS_OF_STR = "2026-11-24"


def _load(name):
    return json.loads((INT02 / (name + ".json")).read_text(encoding="utf-8"))


class ValidationCases(unittest.TestCase):
    def test_occupancy_gt_1(self):
        a = _load("occupancy_gt_1")
        errors, warnings = property_mode.validate(a, AS_OF)
        self.assertEqual(errors, ["Invalid answer: occupancy = 1.5 (allowed: 0.0 to 1.0)."])
        self.assertEqual(warnings, [])

    def test_rate_gt_025(self):
        a = _load("rate_gt_025")
        errors, warnings = property_mode.validate(a, AS_OF)
        self.assertEqual(errors, ["Invalid answer: rate = 0.3 (allowed: 0.0 to 0.25)."])
        self.assertEqual(warnings, [])

    def test_amort_gt_40(self):
        a = _load("amort_gt_40")
        errors, warnings = property_mode.validate(a, AS_OF)
        self.assertEqual(errors, ["Invalid answer: amortization_years = 45 (allowed: > 0 and <= 40)."])
        self.assertEqual(warnings, [])

    def test_invalid_date(self):
        a = _load("invalid_date")
        errors, warnings = property_mode.validate(a, AS_OF)
        self.assertEqual(errors, ["Invalid answer: value_date = 2026-02-30 (allowed: YYYY-MM-DD date)."])
        self.assertEqual(warnings, [])

    def test_expenses_ge_revenue(self):
        a = _load("expenses_ge_revenue")
        errors, warnings = property_mode.validate(a, AS_OF)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [
            "Warning: annual_operating_expenses (1100000) >= annual_revenue (1000000); NOI is zero or negative."
        ])

    def test_loan_gt_value(self):
        a = _load("loan_gt_value")
        errors, warnings = property_mode.validate(a, AS_OF)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [
            "Warning: loan_amount (20000000) exceeds value (15000000); LTV is above 100%."
        ])

    def test_non_io_null_amort(self):
        a = _load("non_io_null_amort")
        errors, warnings = property_mode.validate(a, AS_OF)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [
            "Warning: interest_only is false and amortization_years is missing; debt service not computed."
        ])
        base = property_mode.base_rows(a)
        by_id = {r["id"]: r for r in base}
        self.assertEqual(by_id["prop_ds"]["kind"], "note")
        self.assertEqual(by_id["prop_ds"]["text"], "not computed (amortization missing)")

    def test_missing_city_currency(self):
        a = _load("missing_city_currency")
        errors, warnings = property_mode.validate(a, AS_OF)
        self.assertEqual(errors, [
            "Missing required answer: city.",
            "Missing required answer: currency.",
        ])
        self.assertEqual(warnings, [])

    def test_negative_rent(self):
        a = _load("negative_rent")
        errors, warnings = property_mode.validate(a, AS_OF)
        self.assertEqual(errors, ["Invalid answer: annual_gross_rent = -1 (allowed: >= 0)."])
        self.assertEqual(warnings, [])

    def test_past_maturity(self):
        a = _load("past_maturity")
        errors, warnings = property_mode.validate(a, AS_OF)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [
            "Warning: maturity_date (2020-01-01) is on or before as-of date (2026-11-24)."
        ])

    def test_null_stays_empty(self):
        answers = {k: None for k in property_mode.KEYS}
        # required ones would be errors; data_rows still empty values
        drows = property_mode.data_rows(answers, AS_OF_STR)
        self.assertEqual(len(drows), len(property_mode.KEYS))
        for r in drows:
            self.assertEqual(r["value"], "")
            self.assertEqual(r["quote"], "")

    def test_other_income_unknown(self):
        base = json.loads(BASE_OK.read_text(encoding="utf-8"))
        base["annual_other_income"] = None
        base_rows = property_mode.base_rows(base)
        by_id = {r["id"]: r for r in base_rows}
        self.assertEqual(by_id["prop_annual_revenue"]["kind"], "note")
        self.assertEqual(by_id["prop_annual_revenue"]["text"], "not computed (other income unknown)")
        self.assertEqual(by_id["prop_noi"]["kind"], "note")
        self.assertEqual(by_id["prop_dscr"]["kind"], "note")

    def test_other_income_zero(self):
        base = json.loads(BASE_OK.read_text(encoding="utf-8"))
        base["annual_other_income"] = 0
        base_rows = property_mode.base_rows(base)
        by_id = {r["id"]: r for r in base_rows}
        self.assertEqual(by_id["prop_annual_revenue"]["kind"], "derived")
        self.assertEqual(by_id["prop_annual_revenue"]["value"], Decimal("1000000"))

    def test_string_number_rejected(self):
        base = json.loads(BASE_OK.read_text(encoding="utf-8"))
        base["occupancy"] = "95%"
        base["value"] = "1,200,000"
        errors, warnings = property_mode.validate(base, AS_OF)
        self.assertIn("Invalid answer: occupancy = 95% (expected number).", errors)
        self.assertIn("Invalid answer: value = 1,200,000 (expected number).", errors)

    def test_malformed_other_income_no_crash(self):
        base = json.loads(BASE_OK.read_text(encoding="utf-8"))
        for bad in ("abc", []):
            base["annual_other_income"] = bad
            errors, warnings = property_mode.validate(base, AS_OF)
            self.assertIn(
                "Invalid answer: annual_other_income = {0} (expected number).".format(bad),
                errors,
            )

    def test_cmhc_applies(self):
        covered = {"Toronto", "Ottawa"}
        ca_multi = {"country": "Canada", "property_type": "multifamily", "city": "Toronto"}
        ca_office = {"country": "Canada", "property_type": "office", "city": "Toronto"}
        us_multi = {"country": "US", "property_type": "multifamily", "city": "Toronto"}
        self.assertTrue(property_mode.cmhc_applies(ca_multi, covered))
        self.assertFalse(property_mode.cmhc_applies(ca_office, covered))
        self.assertFalse(property_mode.cmhc_applies(us_multi, covered))


class AddedPinsTests(unittest.TestCase):
    def _base(self):
        return json.loads(BASE_OK.read_text(encoding="utf-8"))

    def test_cmhc_applies_covered_set(self):
        covered = {"Toronto", "Ottawa"}
        for country in ("CA", "ca", "Canada", "canada"):
            with self.subTest(country=country):
                answers = {
                    "country": country,
                    "property_type": "multifamily",
                    "city": "ottawa",
                }
                self.assertTrue(property_mode.cmhc_applies(answers, covered))
        self.assertFalse(property_mode.cmhc_applies({
            "country": "Canada", "property_type": "multifamily",
            "city": "Montreal",
        }, covered))
        self.assertFalse(property_mode.cmhc_applies({
            "country": "Canada", "property_type": "office", "city": "Ottawa",
        }, covered))

    def test_added_messages(self):
        answers = self._base()
        long_name = "n" * 121
        answers["property_name"] = long_name
        errors, _ = property_mode.validate(answers, AS_OF)
        self.assertIn(
            "Invalid answer: property_name = {0} (allowed: <= 120 characters).".format(long_name),
            errors,
        )

        answers = self._base()
        long_city = "c" * 81
        answers["city"] = long_city
        errors, _ = property_mode.validate(answers, AS_OF)
        self.assertIn(
            "Invalid answer: city = {0} (allowed: <= 80 characters).".format(long_city),
            errors,
        )

        answers = self._base()
        answers["property_type"] = "castle"
        errors, _ = property_mode.validate(answers, AS_OF)
        self.assertEqual(errors, [
            "Invalid answer: property_type = castle (allowed: "
            "office, retail, industrial, multifamily, hotel, "
            "self storage, mixed use, other).",
        ])

        answers = self._base()
        answers["currency"] = "EURO"
        errors, _ = property_mode.validate(answers, AS_OF)
        self.assertEqual(errors, [
            "Invalid answer: currency = EURO (allowed: 3-letter ISO 4217 code).",
        ])

        answers = self._base()
        answers.pop("size_unit")
        errors, _ = property_mode.validate(answers, AS_OF)
        self.assertIn("Missing required answer: size_unit.", errors)

    def test_echo_table_format(self):
        answers = self._base()
        lines = property_mode.echo_table(answers).splitlines()
        self.assertEqual(len(lines), len(property_mode.KEYS))
        for key, line in zip(property_mode.KEYS, lines):
            self.assertEqual(line, "{0}: {1}".format(key, answers[key]))
        partial = property_mode.echo_table({"city": "Ottawa"}).splitlines()
        self.assertEqual(partial[0], "property_name: (not provided)")
        self.assertEqual(partial[1], "city: Ottawa")

    def test_data_row_units(self):
        by_id = {
            row["id"]: row
            for row in property_mode.data_rows(self._base(), AS_OF_STR)
        }
        for key in ("annual_gross_rent", "annual_other_income",
                    "annual_operating_expenses", "value", "loan_amount"):
            self.assertEqual(by_id["prop_" + key]["unit"], "CAD", key)
        self.assertEqual(by_id["prop_occupancy"]["unit"], "ratio")
        self.assertEqual(by_id["prop_rate"]["unit"], "ratio")
        self.assertEqual(by_id["prop_amortization_years"]["unit"], "years")
        self.assertEqual(by_id["prop_size"]["unit"], "units")

    def test_base_formulas(self):
        by_id = {r["id"]: r for r in property_mode.base_rows(self._base())}
        self.assertEqual(
            by_id["prop_annual_revenue"]["formula"],
            "prop_annual_gross_rent + prop_annual_other_income",
        )
        self.assertEqual(
            by_id["prop_noi"]["formula"],
            "prop_annual_revenue - prop_annual_operating_expenses",
        )
        self.assertEqual(
            by_id["prop_ds"]["formula"],
            "prop_loan_amount * constant(prop_rate, prop_amortization_years)",
        )
        self.assertEqual(by_id["prop_balance"]["formula"], "prop_loan_amount")
        self.assertEqual(by_id["prop_valuation"]["formula"], "prop_value")

        io = self._base()
        io["interest_only"] = True
        io_rows = {r["id"]: r for r in property_mode.base_rows(io)}
        self.assertEqual(
            io_rows["prop_ds"]["formula"], "prop_loan_amount * prop_rate"
        )

    def test_no_evidence_written(self):
        source = Path(__file__).read_text(encoding="utf-8")
        writer = "write" + "_evidence"
        evidence_file = "int02" + "_validation.json"
        self.assertNotIn(writer, source)
        self.assertNotIn(evidence_file, source)


if __name__ == "__main__":
    unittest.main()
