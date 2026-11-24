"""Task 07: CMHC table extraction against the synthetic workbook fixture."""

import re
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from crecredit import cmhc
from tests.fixtures.synthetic import make_cmhc as fx


class CmhcTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cmhc-test-"))
        self.run_dir = self.tmp / "run"
        relative = Path("sources/cmhc") / fx.SAMPLE.name
        target = self.run_dir / relative
        target.parent.mkdir(parents=True)
        target.write_bytes(fx.SAMPLE.read_bytes())
        self.relative = relative.as_posix()
        self.cells = cmhc.cells(target, self.run_dir)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def row(self, table, zone, bedroom, period):
        digits = table.split()[-1].replace(".", "")
        row_id = "M_{0}_{1}".format(digits, fx.cell_ref(zone, bedroom, period))
        for row in self.cells:
            if row["id"] == row_id:
                return row
        raise AssertionError("missing CMHC cell row {0!r}".format(row_id))

    def test_all_cells_extracted(self):
        expected = (
            len(fx.ZONES) * len(fx.BEDROOMS) * len(fx.PERIODS)
            * len(fx.TABLES)
        )
        self.assertEqual(expected, 100)
        self.assertEqual(len(self.cells), expected)
        self.assertEqual(len({row["id"] for row in self.cells}), expected)
        self.assertTrue(all(row["kind"] == "cell" for row in self.cells))
        self.assertTrue(all(
            re.fullmatch(r"[A-Za-z0-9_]+", row["id"]) for row in self.cells
        ))
        for table in fx.TABLES:
            for zone in fx.ZONES:
                for bedroom in fx.BEDROOMS:
                    for period in fx.PERIODS:
                        row = self.row(table, zone, bedroom, period)
                        self.assertEqual(row["sheet"], table)
                        self.assertEqual(row["zone"], zone)
                        self.assertEqual(row["period"], period)
                        self.assertEqual(
                            row["header"], "{0} | {1}".format(period, bedroom)
                        )
                        self.assertEqual(row["file"], self.relative)
                        self.assertEqual(row["scale"], 1)
                        self.assertEqual(
                            row["cell"], fx.cell_ref(zone, bedroom, period)
                        )

    def test_suppressed_cells(self):
        found = [row for row in self.cells if row["suppressed"]]
        self.assertEqual(len(found), len(fx.SUPPRESSED))
        for table, zone, bedroom, period in fx.SUPPRESSED:
            row = self.row(table, zone, bedroom, period)
            self.assertEqual(row["printed"], "**")
            self.assertIsNone(row["value"])
            self.assertIsNone(row["reliability"])
            self.assertIsNone(row["reliability_cell"])
            self.assertIs(row["suppressed"], True)
        for row in self.cells:
            if not row["suppressed"]:
                self.assertIsInstance(row["value"], Decimal)

    def test_reliability_letters_exact(self):
        for table in fx.TABLES:
            for zone in fx.ZONES:
                for bedroom in fx.BEDROOMS:
                    for period in fx.PERIODS:
                        row = self.row(table, zone, bedroom, period)
                        letter = fx.reliability(table, zone, bedroom, period)
                        self.assertEqual(row["reliability"], letter)
                        if letter is None:
                            self.assertIsNone(row["reliability_cell"])
                        else:
                            column = fx.col_letter(
                                fx.value_column(bedroom, period) + 1
                            )
                            number = re.search(r"\d+", row["cell"]).group()
                            self.assertEqual(
                                row["reliability_cell"], column + number
                            )

    def test_header_joined(self):
        row = self.row("Table 1.1.2", "Total", "2 Bedroom", "Oct-25")
        self.assertEqual(row["cell"], "L12")
        self.assertEqual(row["header"], "Oct-25 | 2 Bedroom")

    def test_header_no_pane(self):
        variant = fx.write_workbook(
            self.tmp / "no_pane" / fx.SAMPLE.name, with_pane=False
        )
        plain = cmhc.cells(variant, self.run_dir)
        self.assertEqual(len(plain), len(self.cells))
        pane_headers = {row["id"]: row["header"] for row in self.cells}
        no_pane_headers = {row["id"]: row["header"] for row in plain}
        self.assertEqual(no_pane_headers, pane_headers)

    def test_summary(self):
        summary = cmhc.summary(self.cells)
        self.assertEqual(summary["latest_period"], "Oct-25")
        self.assertEqual(summary["total_zone"], "Total")
        self.assertEqual(summary["one_bed_rent"], Decimal(1250))
        self.assertEqual(summary["two_bed_rent"], Decimal(1370))
        self.assertEqual(summary["total_vacancy"], Decimal("3.7"))


if __name__ == "__main__":
    unittest.main()
