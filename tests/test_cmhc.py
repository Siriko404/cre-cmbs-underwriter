"""Task 07: CMHC table extraction against the synthetic workbook fixture."""

import re
import shutil
import tempfile
import unittest
from unittest import mock
from decimal import Decimal
from pathlib import Path

from crecredit import cite, cmhc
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
                        self.assertNotIn("zone", row)
                        self.assertNotIn("header", row)
                        self.assertEqual(row["sheet"], table)
                        self.assertEqual(row["row_label"], zone)
                        self.assertEqual(row["period"], period)
                        self.assertEqual(
                            row["column_header"],
                            "{0} | {1}".format(period, bedroom),
                        )
                        self.assertEqual(row["file"], self.relative)
                        self.assertEqual(
                            row["scale"],
                            Decimal("0.01") if table == fx.TABLES[0]
                            else Decimal(1),
                        )
                        self.assertEqual(
                            row["cell"], fx.cell_ref(zone, bedroom, period)
                        )

    def test_scale_and_units(self):
        vacancy = self.row(
            fx.TABLES[0], fx.ZONES[0], fx.BEDROOMS[0], fx.PERIODS[0]
        )
        self.assertEqual(vacancy["printed"], "0.7")
        self.assertEqual(vacancy["scale"], Decimal("0.01"))
        self.assertEqual(vacancy["value"], Decimal("0.007"))
        self.assertEqual(vacancy["unit"], "ratio")
        self.assertEqual(vacancy["reliability_cell"], "C8")

        rent = self.row(fx.TABLES[1], "Total", "1 Bedroom", "Oct-25")
        self.assertEqual(rent["printed"], "1,250")
        self.assertEqual(rent["scale"], Decimal(1))
        self.assertEqual(rent["value"], Decimal(1250))
        self.assertEqual(rent["unit"], "CAD")
        self.assertEqual(rent["reliability_cell"], "I12")

        for table in fx.TABLES:
            scale = Decimal("0.01") if table == fx.TABLES[0] else Decimal(1)
            unit = "ratio" if table == fx.TABLES[0] else "CAD"
            for zone in fx.ZONES:
                for bedroom in fx.BEDROOMS:
                    for period in fx.PERIODS:
                        row = self.row(table, zone, bedroom, period)
                        self.assertEqual(row["scale"], scale)
                        self.assertEqual(row["unit"], unit)
                        if not row["suppressed"]:
                            printed = Decimal(
                                fx.printed(
                                    table, zone, bedroom, period
                                ).replace(",", "")
                            )
                            self.assertEqual(row["value"], printed * scale)

    def test_file_outside_run_dir(self):
        outside = self.tmp / "outside" / fx.SAMPLE.name
        outside.parent.mkdir(parents=True)
        outside.write_bytes(fx.SAMPLE.read_bytes())
        same_name = self.run_dir / fx.SAMPLE.name
        same_name.write_bytes(fx.SAMPLE.read_bytes())
        rows = cmhc.cells(outside, self.run_dir)
        self.assertEqual(len(rows), 100)
        self.assertTrue(all(row["file"] == str(outside) for row in rows))

    def test_x_suffix_uses_cite_parser(self):
        original = fx.sheet_cells
        cells = original(fx.TABLES[0])
        cells["B8"] = "0.7x"
        run_dir = self.tmp / "x_run"
        target = run_dir / self.relative
        target.parent.mkdir(parents=True)
        with mock.patch.object(
            fx, "sheet_cells",
            side_effect=lambda table: cells if table == fx.TABLES[0]
            else original(table),
        ):
            fx.write_workbook(target)
        rows = cmhc.cells(target, run_dir)
        row = next(row for row in rows if row["cell"] == "B8")
        self.assertEqual(row["printed"], "0.7x")
        self.assertEqual(
            row["value"], cite.parse_printed("0.7x") * Decimal("0.01")
        )
        self.assertEqual(cite.check_cell(row, run_dir), (True, ""))

    def test_rows_pass_check_cell(self):
        run_dir = self.tmp / "check_run"
        target = run_dir / self.relative
        target.parent.mkdir(parents=True)
        target.write_bytes(fx.SAMPLE.read_bytes())
        rows = cmhc.cells(target, run_dir)
        self.assertEqual(len(rows), 100)
        failures = [
            (row["id"], result)
            for row, result in zip(
                rows, (cite.check_cell(row, run_dir) for row in rows)
            )
            if result != (True, "")
        ]
        self.assertEqual(failures, [])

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
        self.assertEqual(row["column_header"], "Oct-25 | 2 Bedroom")

    def test_header_no_pane(self):
        variant = fx.write_workbook(
            self.tmp / "no_pane" / fx.SAMPLE.name, with_pane=False
        )
        plain = cmhc.cells(variant, self.run_dir)
        self.assertEqual(len(plain), len(self.cells))
        pane_headers = {
            row["id"]: row["column_header"] for row in self.cells
        }
        no_pane_headers = {
            row["id"]: row["column_header"] for row in plain
        }
        self.assertEqual(no_pane_headers, pane_headers)

    def test_summary_bedroom_is_last_header_part(self):
        rows = list(self.cells)
        decoy = dict(self.row(fx.TABLES[1], "Total", "1 Bedroom", "Oct-25"))
        decoy["id"] = "M_112_DECOY"
        decoy["column_header"] = "1 Bedroom | Other"
        rows.append(decoy)
        summary = cmhc.summary(rows)
        self.assertEqual(summary["one_bed_rent"]["id"], "M_112_H12")
        self.assertEqual(
            summary["one_bed_rent"]["column_header"].split(" | ")[-1],
            "1 Bedroom",
        )
        self.assertEqual(
            summary["total_vacancy"]["column_header"].split(" | ")[-1],
            "Total",
        )

    def test_summary_latest_period_by_year(self):
        rows = [dict(row) for row in self.cells]
        for row in rows:
            if row["period"] == "Oct-24":
                row["period"] = "Oct-9"
        summary = cmhc.summary(rows)
        self.assertEqual(summary["latest_period"], "Oct-25")
        self.assertEqual(summary["one_bed_rent"]["period"], "Oct-25")

    def test_summary(self):
        summary = cmhc.summary(self.cells)
        self.assertEqual(summary["latest_period"], "Oct-25")
        self.assertEqual(summary["total_zone"], "Total")
        expected = {
            "one_bed_rent": self.row(
                fx.TABLES[1], "Total", "1 Bedroom", "Oct-25"
            ),
            "two_bed_rent": self.row(
                fx.TABLES[1], "Total", "2 Bedroom", "Oct-25"
            ),
            "total_vacancy": self.row(
                fx.TABLES[0], "Total", "Total", "Oct-25"
            ),
        }
        for key, row in expected.items():
            self.assertEqual(summary[key], row, key)
            self.assertEqual(summary[key]["id"], row["id"])
            self.assertEqual(summary[key]["kind"], "cell")
        self.assertEqual(summary["one_bed_rent"]["value"], Decimal(1250))
        self.assertEqual(summary["two_bed_rent"]["value"], Decimal(1370))
        self.assertEqual(summary["total_vacancy"]["value"], Decimal("0.037"))


if __name__ == "__main__":
    unittest.main()
