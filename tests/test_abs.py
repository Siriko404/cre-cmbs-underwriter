"""ABS-EE filing selection and SEC ABS code decoding."""

import unittest
from datetime import date

from crecredit import abs as abs_mod
from crecredit.errors import StepFailed, UnknownCode


RECENT = "0001888524-26-019083"
OLDER = ["0001888524-26-017330", "0001888524-26-015336"]
DUP_LOW = "0001888524-26-000010"
DUP_HIGH = "0001888524-26-000012"
SHARD_NAME = "CIK000188852426019083-submissions-001.json"


def submissions(*filings):
    recent = {"accessionNumber": [], "form": [], "filingDate": []}
    for accession, form, filing_date in filings:
        recent["accessionNumber"].append(accession)
        recent["form"].append(form)
        recent["filingDate"].append(filing_date)
    return {"filings": {"recent": recent}}


def folder_index(accession, names):
    return {
        "directory": {
            "name": accession.replace("-", ""),
            "item": [{"name": name} for name in names],
        }
    }


class LoanFilingsTests(unittest.TestCase):
    def test_filing_on_as_of_included(self):
        data = submissions((RECENT, "ABS-EE", "2026-10-13"))
        filings, duplicates = abs_mod.loan_filings(
            data, date(2026, 10, 13), 3
        )
        self.assertEqual([row["accession"] for row in filings], [RECENT])
        self.assertEqual(filings[0]["filing_date"], date(2026, 10, 13))
        self.assertEqual(filings[0]["form"], "ABS-EE")
        self.assertEqual(duplicates, [])

    def test_shard_followed(self):
        data = submissions((RECENT, "ABS-EE", "2026-10-13"))
        data["filings"]["files"] = [{"name": SHARD_NAME}]
        shard = {
            "accessionNumber": list(OLDER),
            "form": ["ABS-EE", "ABS-EE"],
            "filingDate": ["2026-09-13", "2026-08-13"],
        }
        calls = []

        def load_shard(name):
            calls.append(name)
            return shard

        filings, duplicates = abs_mod.loan_filings(
            data, date(2026, 11, 1), 3, load_shard
        )
        self.assertEqual(calls, [SHARD_NAME])
        self.assertEqual(
            [row["accession"] for row in filings], [RECENT] + OLDER
        )
        self.assertEqual(duplicates, [])

    def test_same_day_duplicates(self):
        data = submissions(
            (DUP_LOW, "ABS-EE", "2026-10-13"),
            (DUP_HIGH, "ABS-EE", "2026-10-13"),
        )
        filings, duplicates = abs_mod.loan_filings(
            data, date(2026, 11, 1), 3
        )
        self.assertEqual([row["accession"] for row in filings], [DUP_HIGH])
        self.assertEqual(duplicates, [{
            "accession": DUP_LOW,
            "duplicate_of": DUP_HIGH,
            "filing_date": date(2026, 10, 13),
        }])

    def test_duplicates_across_shard_boundary(self):
        data = submissions((DUP_LOW, "ABS-EE", "2026-10-13"))
        data["filings"]["files"] = [{"name": SHARD_NAME}]
        shard = {
            "accessionNumber": [DUP_HIGH, OLDER[0]],
            "form": ["ABS-EE", "ABS-EE"],
            "filingDate": ["2026-10-13", "2026-09-13"],
        }
        filings, duplicates = abs_mod.loan_filings(
            data, date(2026, 11, 1), 3, lambda name: shard
        )
        self.assertEqual(
            [row["accession"] for row in filings], [DUP_HIGH, OLDER[0]]
        )
        self.assertEqual(duplicates, [{
            "accession": DUP_LOW,
            "duplicate_of": DUP_HIGH,
            "filing_date": date(2026, 10, 13),
        }])

    def test_shard_top_level_arrays(self):
        data = submissions((RECENT, "ABS-EE", "2026-10-13"))
        data["filings"]["files"] = [{"name": SHARD_NAME}]
        shard = [
            {"accessionNumber": OLDER[0], "form": "ABS-EE",
             "filingDate": "2026-09-13"},
            {"accessionNumber": OLDER[1], "form": "ABS-EE",
             "filingDate": "2026-08-13"},
        ]
        filings, duplicates = abs_mod.loan_filings(
            data, date(2026, 11, 1), 3, lambda name: shard
        )
        self.assertEqual(
            [row["accession"] for row in filings], [RECENT] + OLDER
        )
        self.assertEqual(duplicates, [])

    def test_fewer_than_months(self):
        data = submissions(
            (RECENT, "ABS-EE", "2026-10-13"),
            (OLDER[0], "ABS-EE", "2026-09-13"),
        )
        filings, duplicates = abs_mod.loan_filings(
            data, date(2026, 11, 1), 6
        )
        self.assertEqual(
            [row["accession"] for row in filings], [RECENT, OLDER[0]]
        )
        self.assertEqual(duplicates, [])

    def test_non_abs_ee_and_future_dates_excluded(self):
        data = submissions(
            (RECENT, "10-K", "2026-10-20"),
            (OLDER[0], "ABS-EE", "2026-12-01"),
            (OLDER[1], "ABS-EE", "2026-09-13"),
        )
        filings, duplicates = abs_mod.loan_filings(
            data, date(2026, 11, 1), 3
        )
        self.assertEqual([row["accession"] for row in filings], [OLDER[1]])
        self.assertEqual(duplicates, [])


class LoanFileNameTests(unittest.TestCase):
    def test_loan_file_name_single(self):
        index = folder_index(RECENT, [
            RECENT + "-index.json",
            "ex_102_doc.xml",
            "filing_summary.txt",
        ])
        self.assertEqual(abs_mod.loan_file_name(index), "ex_102_doc.xml")

    def test_loan_file_name_accession_from_directory(self):
        index = {
            "directory": {
                "name": RECENT,
                "item": [],
            }
        }
        with self.assertRaises(StepFailed) as caught:
            abs_mod.loan_file_name(index)
        self.assertEqual(caught.exception.step, "fetch")
        self.assertEqual(
            caught.exception.reason,
            "expected one ex-102 XML in {0}, found 0".format(RECENT),
        )

    def test_loan_file_name_zero_or_two(self):
        zero = folder_index(RECENT, [RECENT + "-index.json"])
        with self.assertRaises(StepFailed) as caught:
            abs_mod.loan_file_name(zero)
        self.assertEqual(caught.exception.step, "fetch")
        self.assertEqual(
            caught.exception.reason,
            "expected one ex-102 XML in {0}, found 0".format(RECENT),
        )

        two = folder_index(RECENT, ["ex_102_a.xml", "EX102B.XML"])
        with self.assertRaises(StepFailed) as caught:
            abs_mod.loan_file_name(two)
        self.assertEqual(caught.exception.step, "fetch")
        self.assertEqual(
            caught.exception.reason,
            "expected one ex-102 XML in {0}, found 2".format(RECENT),
        )


class DecodeTests(unittest.TestCase):
    def test_decode_known_code(self):
        self.assertEqual(
            abs_mod.decode("loanStructureCode", "WL"),
            "Whole loan structure",
        )

    def test_decode_unknown_raises(self):
        with self.assertRaises(UnknownCode) as caught:
            abs_mod.decode("loanStructureCode", "ZZ")
        self.assertEqual(caught.exception.element, "loanStructureCode")
        self.assertEqual(caught.exception.code, "ZZ")


if __name__ == "__main__":
    unittest.main()
