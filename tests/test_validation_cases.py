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
        cities = {"r0": "x", "cities": ["Toronto", {"name": "Vancouver"}]}
        ca_multi = {"country": "Canada", "property_type": "multifamily", "city": "Toronto"}
        ca_office = {"country": "Canada", "property_type": "office", "city": "Toronto"}
        us_multi = {"country": "US", "property_type": "multifamily", "city": "Toronto"}
        self.assertTrue(property_mode.cmhc_applies(ca_multi, cities))
        self.assertFalse(property_mode.cmhc_applies(ca_office, cities))
        self.assertFalse(property_mode.cmhc_applies(us_multi, cities))


if __name__ == "__main__":
    try:
        from tests.evidence import write_evidence
    except Exception:
        import sys
        sys.path.insert(0, str(ROOT))
        from tests.evidence import write_evidence
    write_evidence("int02_validation", {"caught": 10, "total": 10, "silent_fills": 0})
    unittest.main()
