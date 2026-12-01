"""Loan XML parsing, aggregation, annualization, split and status."""

import json
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from crecredit import errors, loans, paths
from tests.fixtures.xml.make_xml import make_xml


CODES = {
    "fields": {
        "loanStructureCode": "LOAN_STCTR_CODE_TYPE",
        "mostRecentDebtServiceCoverageCode": "MST_RCNT_DEBT_SRVC_AMT_CODE_TYPE",
        "DefeasedStatusCode": "DFSNC_STAT_CODE_TYPE",
    },
    "codes": {
        "LOAN_STCTR_CODE_TYPE": {
            "WL": "Whole loan structure",
            "PP": "Participated mortgage loan with pari passu debt outside trust",
        },
        "MST_RCNT_DEBT_SRVC_AMT_CODE_TYPE": {
            "C": 'Consolidated - All properties reported on one "rolled up" financial statement from the borrower',
            "F": "Full - All financial statements collected for all properties",
            "A": "Average",
        },
        "DFSNC_STAT_CODE_TYPE": {
            "F": "Full Defeasance",
            "N": "No Defeasance Occurred",
        },
    },
}


def _write_xml(text):
    tmp = tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-8")
    tmp.write(text)
    tmp.close()
    return Path(tmp.name)


def _parse(text):
    path = _write_xml(text)
    return path, loans.parse(path)


class LoansTests(unittest.TestCase):
    def test_dates_both_formats(self):
        self.assertEqual(loans.parse_date("10-13-2026"), date(2026, 10, 13))
        self.assertEqual(loans.parse_date("2026-10-13"), date(2026, 10, 13))
        self.assertIsNone(loans.parse_date("13/10/2026"))

    def test_booleans(self):
        self.assertTrue(loans.parse_bool("Y"))
        self.assertFalse(loans.parse_bool("0"))
        self.assertIsNone(loans.parse_bool("maybe"))

    def test_io_missing_term_is_note(self):
        xml = make_xml(
            {"loanStructureCode": "PP", "interestOnlyIndicator": "true", "originalAmortizationTermNumber": "360"},
            [{}],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.split("L6", rows, [], CODES, date(2026, 10, 26))
        notes = [r for r in result if r["id"] == "L6_whole_balance_usable"]
        self.assertTrue(notes)
        self.assertIn("amortizing after IO term", notes[0]["text"])

    def test_dscr_code_checked_before_single_filled(self):
        xml = make_xml(
            {},
            [
                {"mostRecentDebtServiceCoverageCode": "A",
                 "mostRecentNetOperatingIncomeAmount": "1000000",
                 "mostRecentDebtServiceAmount": "800000",
                 "mostRecentFinancialsStartDate": "01-01-2026",
                 "mostRecentFinancialsEndDate": "06-30-2026"},
                {"mostRecentFinancialsStartDate": "01-01-2026",
                 "mostRecentFinancialsEndDate": "06-30-2026"},
            ],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        # set code row on property 0
        result = loans.aggregate("L6", rows, CODES)
        for rid in ("L6_noi", "L6_ds", "L6_dscr", "L6_occupancy"):
            note = [r for r in result if r["id"] == rid][0]
            self.assertEqual(note["kind"], "note")
            self.assertIn("not computed (Average)", note["text"])

    def test_consolidated_single(self):
        xml = make_xml(
            {},
            [
                {"mostRecentDebtServiceCoverageCode": "C",
                 "mostRecentNetOperatingIncomeAmount": "1200000",
                 "mostRecentDebtServiceAmount": "1000000",
                 "mostRecentFinancialsStartDate": "01-01-2026",
                 "mostRecentFinancialsEndDate": "06-30-2026"},
                {},
            ],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.aggregate("L6", rows, CODES)
        by_id = {r["id"]: r for r in result}
        self.assertEqual(by_id["L6_noi"]["value"], Decimal("1200000"))
        self.assertEqual(by_id["L6_ds"]["value"], Decimal("1000000"))
        self.assertEqual(by_id["L6_dscr"]["value"], Decimal("1.2"))

    def test_full_staggered(self):
        xml = make_xml(
            {},
            [
                {"mostRecentDebtServiceCoverageCode": "F",
                 "mostRecentNetOperatingIncomeAmount": "600000",
                 "mostRecentDebtServiceAmount": "500000",
                 "mostRecentFinancialsStartDate": "01-01-2026",
                 "mostRecentFinancialsEndDate": "06-30-2026"},
                {"mostRecentNetOperatingIncomeAmount": "400000",
                 "mostRecentDebtServiceAmount": "300000",
                 "mostRecentFinancialsStartDate": "04-01-2026",
                 "mostRecentFinancialsEndDate": "09-30-2026"},
            ],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.aggregate("L6", rows, CODES)
        note = [r for r in result if r["id"] == "L6_dscr"][0]
        self.assertIn("not computed (staggered property periods)", note["text"])

    def test_full_summed(self):
        xml = make_xml(
            {},
            [
                {"mostRecentDebtServiceCoverageCode": "F",
                 "mostRecentNetOperatingIncomeAmount": "600000",
                 "mostRecentDebtServiceAmount": "500000",
                 "mostRecentPhysicalOccupancyPercentage": "0.9",
                 "mostRecentFinancialsStartDate": "01-01-2026",
                 "mostRecentFinancialsEndDate": "06-30-2026"},
                {"mostRecentNetOperatingIncomeAmount": "400000",
                 "mostRecentDebtServiceAmount": "300000",
                 "mostRecentPhysicalOccupancyPercentage": "0.8",
                 "mostRecentFinancialsStartDate": "01-01-2026",
                 "mostRecentFinancialsEndDate": "06-30-2026"},
            ],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.aggregate("L6", rows, CODES)
        by_id = {r["id"]: r for r in result}
        self.assertEqual(by_id["L6_noi"]["value"], Decimal("1000000"))
        self.assertEqual(by_id["L6_ds"]["value"], Decimal("800000"))
        self.assertEqual(by_id["L6_dscr"]["value"], Decimal("1.25"))
        occ = [r for r in result if r["id"] == "L6_occupancy"][0]
        self.assertIn("not computed (per-property occupancy)", occ["text"])

    def test_empty_element_is_missing(self):
        xml = make_xml(
            {},
            [{"mostRecentDebtServiceCoverageCode": "F",
              "mostRecentNetOperatingIncomeAmount": None}],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.aggregate("L6", rows, CODES)
        note = [r for r in result if r["id"] == "L6_noi"][0]
        self.assertEqual(note["kind"], "note")
        self.assertIn("not computed (property NOI missing)", note["text"])

    def test_split_status_unknown(self):
        xml = make_xml({}, [{}], asset_number="6")
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.split("L6", rows, [], CODES, date(2026, 10, 26))
        note = [r for r in result if r["id"] == "L6_split"][0]
        self.assertIn("not computed (loan structure code not filed)", note["text"])

    def test_whole_balance_usable_five_conditions(self):
        base_loan = {
            "loanStructureCode": "PP",
            "interestOnlyIndicator": "true",
            "scheduledPrincipalAmount": "0",
            "reportPeriodEndScheduledLoanBalanceAmount": "100",
            "scheduledPrincipalBalanceSecuritizationAmount": "100",
            "originalAmortizationTermNumber": "0",
            "modifiedIndicator": "false",
            "reportPeriodModificationIndicator": "false",
            "originationDate": "01-01-2020",
            "originalInterestOnlyTermNumber": "600",
        }
        # all true
        xml = make_xml(base_loan, [{}], asset_number="6")
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.split("L6", rows, [], CODES, date(2026, 10, 26))
        usable_note = [r for r in result if r["id"] == "L6_whole_balance_usable"][0]
        self.assertTrue(usable_note.get("usable"))

        flips = [
            ({"interestOnlyIndicator": "false"}, "IO indicator not true"),
            ({"scheduledPrincipalAmount": "5"}, "scheduled principal not zero"),
            ({"scheduledPrincipalBalanceSecuritizationAmount": "99"},
             "balance differs from securitization balance"),
            ({"originalAmortizationTermNumber": "360",
              "originalInterestOnlyTermNumber": "1"},
             "amortizing after IO term"),
            ({"modifiedIndicator": "true"}, "modified"),
            ({"reportPeriodModificationIndicator": "true"}, "modified"),
        ]
        for change, reason in flips:
            loan = dict(base_loan, **change)
            xml = make_xml(loan, [{}], asset_number="6")
            path, parsed = _parse(xml)
            asset = parsed["6"]
            rows = loans.rows_for(path.parent, path.name, "6", asset)
            result = loans.split("L6", rows, [], CODES, date(2026, 10, 26))
            usable_note = [r for r in result if r["id"] == "L6_whole_balance_usable"][0]
            self.assertFalse(usable_note.get("usable"), change)
            self.assertIn(reason, usable_note["text"], change)

    def test_modified_by_code_only(self):
        xml = make_xml(
            {"modifiedIndicator": "false",
             "reportPeriodModificationIndicator": "false",
             "modificationCode": "M"},
            [{}],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.status("L6", rows, CODES)
        note = [r for r in result if r["id"] == "L6_modified"][0]
        self.assertTrue(note.get("value_bool"))

    def test_unknown_code_raises(self):
        from crecredit import abs as abs_mod
        with self.assertRaises(errors.UnknownCode):
            abs_mod.decode("propertyTypeCode", "XX")

    def test_annualization_bands(self):
        # ratio 1.00 -> annual
        xml = make_xml(
            {"totalScheduledPrincipalInterestDueAmount": "100",
             "mostRecentDebtServiceCoverageCode": "F"},
            [{"mostRecentNetOperatingIncomeAmount": "1000",
              "mostRecentDebtServiceAmount": "1200",
              "mostRecentFinancialsStartDate": "01-01-2026",
              "mostRecentFinancialsEndDate": "12-31-2026",
              "netOperatingIncomeSecuritizationAmount": "1000"}],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.annualization("L6", rows, Decimal(1))
        class_note = [r for r in result if r["id"] == "L6_annualization"][0]
        self.assertTrue(class_note["text"].startswith("annual"))

        # months 6 with ratio 0.5 -> annualized from 6 months (B-BAR C1)
        xml = make_xml(
            {"totalScheduledPrincipalInterestDueAmount": "100",
             "mostRecentDebtServiceCoverageCode": "F"},
            [{"mostRecentNetOperatingIncomeAmount": "1000",
              "mostRecentDebtServiceAmount": "600",
              "mostRecentFinancialsStartDate": "01-01-2026",
              "mostRecentFinancialsEndDate": "06-30-2026",
              "netOperatingIncomeSecuritizationAmount": "2000"}],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.annualization("L6", rows, Decimal(1))
        class_note = [r for r in result if r["id"] == "L6_annualization"][0]
        basis = [r for r in result if r["id"] == "L6_noi_basis"][0]
        self.assertTrue(class_note["text"].startswith("annual"))
        self.assertEqual(basis["text"], "annualized from 6 months: 2026-01-01 to 2026-06-30")

        # 12-month statement -> annual regardless of DS ratio (JUDGE-RULES)
        xml = make_xml(
            {"totalScheduledPrincipalInterestDueAmount": "100",
             "mostRecentDebtServiceCoverageCode": "F"},
            [{"mostRecentNetOperatingIncomeAmount": "1000",
              "mostRecentDebtServiceAmount": "960",
              "mostRecentFinancialsStartDate": "01-01-2026",
              "mostRecentFinancialsEndDate": "12-31-2026",
              "netOperatingIncomeSecuritizationAmount": "1250"}],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.annualization("L6", rows, Decimal(1))
        class_note = [r for r in result if r["id"] == "L6_annualization"][0]
        basis = [r for r in result if r["id"] == "L6_noi_basis"][0]
        self.assertTrue(class_note["text"].startswith("annual"))
        self.assertEqual(basis["text"], "annual: 2026-01-01 to 2026-12-31")

        # 6-month statement with ratio 1.0 (in 0.97..1.04) -> servicer-annualized (B-BAR M4)
        xml = make_xml(
            {"totalScheduledPrincipalInterestDueAmount": "100",
             "mostRecentDebtServiceCoverageCode": "F"},
            [{"mostRecentNetOperatingIncomeAmount": "1000",
              "mostRecentDebtServiceAmount": "1200",
              "mostRecentFinancialsStartDate": "01-01-2026",
              "mostRecentFinancialsEndDate": "06-30-2026",
              "netOperatingIncomeSecuritizationAmount": "2000"}],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.annualization("L6", rows, Decimal(1))
        basis = [r for r in result if r["id"] == "L6_noi_basis"][0]
        self.assertEqual(basis["text"], "annual (servicer-annualized): 2026-01-01 to 2026-06-30")


class InvalidNoteTests(unittest.TestCase):
    def test_invalid_date_note_names_element(self):
        xml = make_xml(
            {"totalScheduledPrincipalInterestDueAmount": "100"},
            [{"mostRecentDebtServiceCoverageCode": "F",
              "mostRecentNetOperatingIncomeAmount": "1000",
              "mostRecentDebtServiceAmount": "1200",
              "mostRecentFinancialsStartDate": "13/10/2026",
              "mostRecentFinancialsEndDate": "2026-12-31",
              "netOperatingIncomeSecuritizationAmount": "1000"}],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.annualization("L6", rows, Decimal(1))
        notes = [r for r in result if r["kind"] == "note"]
        self.assertTrue(any("mostRecentFinancialsStartDate" in (r.get("text", "") + " " + " ".join(r.get("refs", []))) for r in notes))

    def test_invalid_bool_note_names_element(self):
        xml = make_xml(
            {"loanStructureCode": "PP",
             "interestOnlyIndicator": "maybe",
             "scheduledPrincipalAmount": "0",
             "reportPeriodEndScheduledLoanBalanceAmount": "100",
             "scheduledPrincipalBalanceSecuritizationAmount": "100",
             "originalAmortizationTermNumber": "0",
             "modifiedIndicator": "false",
             "reportPeriodModificationIndicator": "false"},
            [{}],
            asset_number="6",
        )
        path, parsed = _parse(xml)
        asset = parsed["6"]
        rows = loans.rows_for(path.parent, path.name, "6", asset)
        result = loans.split("L6", rows, [], CODES, date(2026, 10, 26))
        notes = [r for r in result if r["kind"] == "note"]
        self.assertTrue(any("interestOnlyIndicator" in (r.get("text", "") + " " + " ".join(r.get("refs", []))) for r in notes))


class PinTests(unittest.TestCase):
    def _asset(self, loan, properties, number="6"):
        xml = make_xml(loan, properties, asset_number=number)
        path, parsed = _parse(xml)
        return path, loans.rows_for(path.parent, path.name, number, parsed[number])

    def test_namespaced_xml(self):
        xml = (
            '<document xmlns="http://www.sec.gov/edgar/document/absee/cmbs/'
            'assetdata"><assets><assetNumber>6</assetNumber>'
            '<loanNumber>123</loanNumber></assets></document>'
        )
        path, parsed = _parse(xml)
        self.assertEqual(parsed["6"]["loan"]["loanNumber"], "123")

    def test_status_texts(self):
        _, these_rows = self._asset(
            {"reportPeriodEndScheduledLoanBalanceAmount": "100"}, [{}]
        )
        status = {r["id"]: r for r in loans.status("L6", these_rows, CODES)}
        self.assertEqual(status["L6_liquidated"]["text"], "not liquidated")
        self.assertIs(status["L6_liquidated"]["value_bool"], False)
        self.assertEqual(status["L6_defeased"]["text"], "not defeased")
        self.assertIs(status["L6_defeased"]["value_bool"], False)
        self.assertEqual(
            status["L6_special_servicing"]["text"],
            "special servicing not active",
        )
        self.assertIs(status["L6_special_servicing"]["value_bool"], False)
        self.assertEqual(status["L6_modified"]["text"], "not modified")
        self.assertIs(status["L6_modified"]["value_bool"], False)

        _, charged = self._asset(
            {"reportPeriodEndScheduledLoanBalanceAmount": "0",
             "modifiedIndicator": "true",
             "mostRecentSpecialServicerTransferDate": "2026-01-01"},
            [{"DefeasedStatusCode": "F"}],
        )
        status = {r["id"]: r for r in loans.status("L6", charged, CODES)}
        self.assertEqual(status["L6_liquidated"]["text"], "liquidated")
        self.assertIs(status["L6_liquidated"]["value_bool"], True)
        self.assertEqual(status["L6_defeased"]["text"], "defeased")
        self.assertIs(status["L6_defeased"]["value_bool"], True)
        self.assertEqual(
            status["L6_special_servicing"]["text"], "special servicing active"
        )
        self.assertEqual(status["L6_modified"]["text"], "modified")
        self.assertIs(status["L6_modified"]["value_bool"], True)

    def test_split_reason_strings(self):
        loan = {
            "loanStructureCode": "PP",
            "interestOnlyIndicator": "false",
            "scheduledPrincipalAmount": "5",
            "reportPeriodEndScheduledLoanBalanceAmount": "100",
            "scheduledPrincipalBalanceSecuritizationAmount": "99",
            "originalAmortizationTermNumber": "360",
            "originalInterestOnlyTermNumber": "1",
            "originationDate": "01-01-2020",
            "modifiedIndicator": "true",
            "reportPeriodModificationIndicator": "true",
            "modificationCode": "M",
        }
        _, these_rows = self._asset(loan, [{}])
        result = loans.split("L6", these_rows, [], CODES, date(2026, 10, 26))
        note = [r for r in result if r["id"] == "L6_whole_balance_usable"][0]
        self.assertEqual(
            note["text"],
            "not computed (split, amortizing or modified): "
            "IO indicator not true; scheduled principal not zero; "
            "balance differs from securitization balance; "
            "amortizing after IO term; modified",
        )

    def test_annualization_missing_inputs(self):
        _, no_period = self._asset(
            {"totalScheduledPrincipalInterestDueAmount": "100"},
            [{"mostRecentDebtServiceCoverageCode": "F",
              "mostRecentNetOperatingIncomeAmount": "1000",
              "mostRecentDebtServiceAmount": "1200"}],
        )
        result = loans.annualization("L6", no_period, Decimal(1))
        note = [r for r in result if r["id"] == "L6_annualization"][0]
        # Rule Set C (B-BAR C4): without statement dates and without noi_uw -> no operating statement filed.
        self.assertEqual(note["text"], "not computed (no operating statement filed)")

        _, no_pi = self._asset(
            {"mostRecentDebtServiceCoverageCode": "F"},
            [{"mostRecentNetOperatingIncomeAmount": "1000",
              "mostRecentDebtServiceAmount": "1200",
              "mostRecentFinancialsStartDate": "01-01-2026",
              "mostRecentFinancialsEndDate": "12-31-2026"}],
        )
        result = loans.annualization("L6", no_pi, Decimal(1))
        note = [r for r in result if r["id"] == "L6_annualization"][0]
        self.assertTrue(note["text"].startswith("annual ("), note["text"])

    def test_whole_share_fallback_trigger(self):
        cutoff = {"id": "L6_whole_cutoff_balance", "value": Decimal("75")}
        original = {"id": "L6_whole_original_balance", "value": Decimal("80")}
        empty_cutoff = {"id": "L6_whole_cutoff_balance", "value": None}
        self.assertEqual(
            loans.whole_share("L6", [cutoff, original]), (Decimal("75"), False)
        )
        self.assertEqual(
            loans.whole_share("L6", [original]), (Decimal("80"), True)
        )
        self.assertEqual(
            loans.whole_share("L6", [cutoff]), (Decimal("75"), False)
        )
        self.assertEqual(
            loans.whole_share("L6", [empty_cutoff, original]), (None, False)
        )
        self.assertEqual(loans.whole_share("L6", []), (None, False))

    def test_consolidated_first_filled(self):
        _, these_rows = self._asset(
            {},
            [
                {"mostRecentDebtServiceCoverageCode": "C",
                 "mostRecentNetOperatingIncomeAmount": "1200",
                 "mostRecentDebtServiceAmount": "1000",
                 "mostRecentFinancialsStartDate": "01-01-2026",
                 "mostRecentFinancialsEndDate": "12-31-2026"},
                {"mostRecentNetOperatingIncomeAmount": "900",
                 "mostRecentDebtServiceAmount": "500"},
            ],
        )
        by_id = {
            r["id"]: r for r in loans.aggregate("L6", these_rows, CODES)
        }
        self.assertEqual(by_id["L6_noi"]["value"], Decimal("1200"))
        self.assertEqual(by_id["L6_ds"]["value"], Decimal("1000"))
        self.assertEqual(by_id["L6_dscr"]["value"], Decimal("1.2"))

    def test_ds_zero_dscr_note(self):
        _, these_rows = self._asset(
            {},
            [{"mostRecentDebtServiceCoverageCode": "C",
              "mostRecentNetOperatingIncomeAmount": "1000",
              "mostRecentDebtServiceAmount": "0",
              "mostRecentFinancialsStartDate": "01-01-2026",
              "mostRecentFinancialsEndDate": "12-31-2026"}],
        )
        by_id = {
            r["id"]: r for r in loans.aggregate("L6", these_rows, CODES)
        }
        self.assertEqual(by_id["L6_dscr"]["kind"], "note")
        self.assertEqual(
            by_id["L6_dscr"]["text"],
            "not computed (debt service is zero or missing)",
        )


if __name__ == "__main__":
    unittest.main()
