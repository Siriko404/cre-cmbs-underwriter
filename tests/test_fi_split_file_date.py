"""F-I: split usability condition (4) uses the ABS-EE filingDate (spec 5.1 file_date), not --as-of."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from unittest import mock

from crecredit import fetch_steps, finish_steps, policy

ACC_NEW = "0000000001-26-000003"
ACC_MID = "0000000001-26-000002"


class _Stop(Exception):
    pass


class _Client:
    def get(self, url):
        if url.endswith("/index.json"):
            return json.dumps({"directory": {"item": [{"name": "exh_102.xml"}]}}).encode()
        return b"<assetData></assetData>"


def _xml(row_id, value, accession, month):
    return {
        "id": row_id, "value": value, "unit": "", "class": "filed", "kind": "xml",
        "source": "sources/abs/{0}.xml".format(accession),
        "locator": "asset=13/loan/x@{0}".format(month), "quote": str(value),
        "as_of": "2026-10-13",
    }


class FetchRecordsFilingDateTests(unittest.TestCase):
    def test_fetch_abs_records_each_filing_date(self):
        selected = [
            {"accession": ACC_NEW, "filing_date": date(2026, 10, 20)},
            {"accession": ACC_MID, "filing_date": date(2026, 9, 18)},
        ]
        manifest = {"files": []}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ, {"CRE_CREDIT_WORKDIR": tmp}
        ):
            fetch_steps._fetch_abs(manifest, selected, "1", _Client(), None, None)
        self.assertEqual(
            manifest.get("abs_filing_dates"),
            {ACC_NEW: "2026-10-20", ACC_MID: "2026-09-18"},
        )


class FinishUsesFilingDateTests(unittest.TestCase):
    def test_latest_month_split_gets_filing_date_not_as_of(self):
        seen = []

        def fake_split(prefix, rows, whole_rows, codes, file_date):
            seen.append(file_date)
            raise _Stop()

        data_rows = [
            _xml("L13_reportPeriodEndScheduledLoanBalanceAmount", Decimal("1000"), ACC_NEW, "202610"),
        ]
        request = {
            "mode": "loan", "asset": "13", "as_of": "2026-11-26",
            "_abs_file_dates": {ACC_NEW: "2026-10-20"},
        }
        with mock.patch.object(finish_steps.loans, "split", fake_split):
            with self.assertRaises(_Stop):
                finish_steps._compute_loan(data_rows, request, policy.load())
        self.assertEqual(len(seen), 1)
        self.assertEqual(str(seen[0]), "2026-10-20")

    def test_unknown_filing_date_is_not_replaced_by_as_of(self):
        seen = []

        def fake_split(prefix, rows, whole_rows, codes, file_date):
            seen.append(file_date)
            raise _Stop()

        data_rows = [
            _xml("L13_reportPeriodEndScheduledLoanBalanceAmount", Decimal("1000"), ACC_NEW, "202610"),
        ]
        request = {"mode": "loan", "asset": "13", "as_of": "2026-11-26"}
        with mock.patch.object(finish_steps.loans, "split", fake_split):
            with self.assertRaises(_Stop):
                finish_steps._compute_loan(data_rows, request, policy.load())
        self.assertEqual(seen, [None])

    def test_earlier_month_uses_its_own_filing_date(self):
        seen = []
        real_split = finish_steps.loans.split

        def spy_split(prefix, rows, whole_rows, codes, file_date):
            seen.append(None if file_date is None else str(file_date))
            return real_split(prefix, rows, whole_rows, codes, file_date)

        month_xml = [
            _xml("L13_reportPeriodEndScheduledLoanBalanceAmount_M202609", Decimal("1000"), ACC_MID, "202609"),
        ]
        request = {"_abs_file_dates": {ACC_MID: "2026-09-18"}}
        with mock.patch.object(finish_steps.loans, "split", spy_split):
            finish_steps._earlier_month_measures(
                "L13", "202609", month_xml, [], policy.load(),
                finish_steps.abs_mod._load_codes(),
                finish_steps._file_date(request, month_xml),
            )
        self.assertEqual(seen, ["2026-09-18"])


if __name__ == "__main__":
    unittest.main()
