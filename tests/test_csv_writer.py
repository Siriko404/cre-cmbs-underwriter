"""Row constructors and RFC 4180 data/calcs CSV contract."""

import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from crecredit import csv_writer, rows


class RowsTests(unittest.TestCase):
    def test_fmt_decimal(self):
        self.assertEqual(rows.fmt_decimal(Decimal("132500000.000")), "132500000")
        self.assertEqual(rows.fmt_decimal(Decimal("0.6550940")), "0.655094")
        self.assertEqual(rows.fmt_decimal(Decimal("1E+3")), "1000")
        self.assertEqual(rows.fmt_decimal(None), "")

    def test_data_row_keys(self):
        row = rows.data_row(
            "L6_1", Decimal("1.5"), "USD", "user", "src", "loc", "q", "2026-01-01"
        )
        self.assertEqual(
            list(row.keys()),
            ["id", "value", "unit", "class", "source", "locator", "quote", "as_of"],
        )
        self.assertEqual(row["class"], "user")
        self.assertNotIn("cls", row)

    def test_derived_and_note_shapes(self):
        derived = rows.derived(
            "L6_noi", Decimal("100"), ["L6_a", "L6_b"], "a+b",
            unit="USD", policy_line="P4",
        )
        self.assertEqual(derived["kind"], "derived")
        self.assertEqual(derived["inputs"], ["L6_a", "L6_b"])
        self.assertEqual(derived["unit"], "USD")
        note = rows.note("L6_note", "not computed (data missing)", ["L6_a"])
        self.assertEqual(note["kind"], "note")
        self.assertIsNone(note["value"])
        self.assertEqual(note["text"], "not computed (data missing)")
        self.assertEqual(note["refs"], ["L6_a"])


class CsvWriterTests(unittest.TestCase):
    def test_headers_and_lf(self):
        with TemporaryDirectory() as tmp:
            data_path = Path(tmp) / "data.csv"
            csv_writer.write_data(
                data_path,
                [rows.data_row(
                    "L6_1", Decimal("132500000.000"), "USD", "user",
                    "src", "loc", 'a "quote", comma', "2026-01-01",
                )],
            )
            content = data_path.read_bytes()
            self.assertEqual(
                content.split(b"\n")[0],
                b"id,value,unit,class,source,locator,quote,as_of",
            )
            self.assertNotIn(b"\r\n", content)
            self.assertTrue(content.endswith(b"\n"))
            back = csv_writer.read_data(data_path)
            self.assertEqual(back[0]["id"], "L6_1")
            self.assertEqual(back[0]["value"], "132500000")
            self.assertEqual(back[0]["quote"], 'a "quote", comma')

            calcs_path = Path(tmp) / "calcs.csv"
            csv_writer.write_calcs(
                calcs_path,
                [
                    rows.note(
                        "L6_note", "not computed (data missing)", ["L6_1"],
                        policy_line="P4",
                    ),
                    rows.derived(
                        "L6_ds", Decimal("2"), ["L6_a", "L6_b"], "a+b", unit="USD"
                    ),
                ],
            )
            ccontent = calcs_path.read_bytes()
            self.assertEqual(
                ccontent.split(b"\n")[0],
                b"id,value,unit,formula,inputs,policy_line,note",
            )
            self.assertNotIn(b"\r\n", ccontent)
            cback = csv_writer.read_calcs(calcs_path)
            self.assertEqual(cback[0]["value"], "")
            self.assertEqual(cback[0]["note"], "not computed (data missing)")
            self.assertEqual(cback[1]["inputs"], "L6_a;L6_b")
            self.assertEqual(cback[1]["value"], "2")

    def test_write_calcs_note_row(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "calcs.csv"
            csv_writer.write_calcs(path, [
                rows.note(
                    "L6_annualization", "not computed (financial period missing)",
                    ["L6_start", "L6_end"], policy_line="F4",
                ),
            ])
            back = csv_writer.read_calcs(path)
            self.assertEqual(back[0]["formula"], "")
            self.assertEqual(back[0]["inputs"], "L6_start;L6_end")
            self.assertEqual(back[0]["value"], "")
            self.assertEqual(
                back[0]["note"], "not computed (financial period missing)"
            )
            self.assertEqual(back[0]["policy_line"], "F4")

    def test_columns(self):
        self.assertEqual(
            csv_writer.DATA_COLUMNS,
            ["id", "value", "unit", "class", "source", "locator", "quote", "as_of"],
        )
        self.assertEqual(
            csv_writer.CALCS_COLUMNS,
            ["id", "value", "unit", "formula", "inputs", "policy_line", "note"],
        )


if __name__ == "__main__":
    unittest.main()
