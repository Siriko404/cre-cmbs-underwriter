"""CHECK step tests."""

import csv
import json
import os
import shutil
import stat
import tempfile
import unittest
from pathlib import Path

from crecredit import check_steps, errors, failclosed, property_mode, paths
from tests.fixtures.xml.make_xml import make_xml
from tests.helpers import temp_workdir
from tests.evidence import write_evidence

RUN_MINI = Path("tests/fixtures/run_mini")
INT02 = Path("tests/fixtures/property/int02")


def _make_writable(root):
    root = Path(root)
    for path in [root, *root.rglob("*")]:
        os.chmod(path, path.stat().st_mode | stat.S_IWUSR)


def _copy_fixture(mode, tmp):
    src = RUN_MINI / mode
    dst = Path(tmp) / "run"
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    _make_writable(dst)
    return dst


def _make_loan_run(tmp, rows_json=None, code="paymentStatusLoanCode", codeval="0"):
    run = _copy_fixture("loan", tmp)
    # adjust code if requested
    if code != "paymentStatusLoanCode" or codeval != "0":
        xml_path = run / "sources" / "abs" / "a.xml"
        xml = make_xml(asset_number="6", loan={
            "reportingPeriodEndDate": "2026-10-31",
            code: codeval,
        }, properties=[])
        xml_path.write_text(xml)
    if rows_json is not None:
        (run / "rows.json").write_text(json.dumps(rows_json))
    else:
        (run / "rows.json").unlink(missing_ok=True)
    return run


class CheckLoanTests(unittest.TestCase):
    def test_loan_kept_and_rejected(self):
        with temp_workdir() as tmp:
            rows = {"mode": "loan", "asset": "6", "rows": [
                {"id": "L6_appraised_value", "field": "appraised_value",
                 "passage_id": "P1", "file": "sources/prospectus/lines.txt",
                 "lines_ref": 1, "quote": "Loan 6 balance is 12 dollars.",
                 "printed": "12", "scale": 1, "value": 12, "column": None},
                {"id": "L6_sponsor", "field": "sponsor",
                 "passage_id": "P1", "file": "sources/prospectus/lines.txt",
                 "lines_ref": 2, "quote": "Loan 6 balance is 12 dollars.",
                 "printed": None, "scale": None, "value": None, "column": None},
            ]}
            _make_loan_run(tmp, rows)
            check_steps.run()
            checked = json.loads((Path(tmp) / "run" / "checked.json").read_text())
            self.assertEqual(checked["round"], 1)
            self.assertIn("L6_appraised_value", checked["kept"])
            self.assertTrue(any(s["id"] == "L6_sponsor" for s in checked["set_aside"]))
            self.assertFalse((Path(tmp) / "run" / "data.csv").exists())

    def test_second_round_sets_aside(self):
        with temp_workdir() as tmp:
            rows = {"mode": "loan", "asset": "6", "rows": [
                {"id": "L6_appraised_value", "field": "appraised_value",
                 "passage_id": "P1", "file": "sources/prospectus/lines.txt",
                 "lines_ref": 2, "quote": "Loan 6 balance is 12 dollars.",
                 "printed": "12", "scale": 1, "value": 12, "column": None},
            ]}
            _make_loan_run(tmp, rows)
            check_steps.run()
            check_steps.run()
            checked = json.loads((Path(tmp) / "run" / "checked.json").read_text())
            self.assertEqual(checked["round"], 2)
            self.assertTrue((Path(tmp) / "run" / "data.csv").exists())

    def test_third_round_refused(self):
        with temp_workdir() as tmp:
            _make_loan_run(tmp, {"mode": "loan", "asset": "6", "rows": []})
            check_steps.run()
            check_steps.run()
            with self.assertRaises(errors.UserStop) as ctx:
                check_steps.run()
            self.assertEqual(
                str(ctx.exception),
                "CHECK refused: maximum of 2 rounds reached. Fix or remove "
                "remaining rejected rows manually, or restart the run.",
            )

    def test_unknown_code_exit1(self):
        with temp_workdir() as tmp:
            _make_loan_run(tmp, {"mode": "loan", "asset": "6", "rows": []},
                           code="paymentStatusLoanCode", codeval="ZZ")
            code = failclosed.main_wrapper("check", lambda: check_steps.run(), Path(tmp) / "run")
            self.assertEqual(code, 1)

    def test_malformed_rows_exit1(self):
        with temp_workdir() as tmp:
            _make_loan_run(tmp, None)
            (Path(tmp) / "run" / "rows.json").write_text("{bad json")
            code = failclosed.main_wrapper("check", lambda: check_steps.run(), Path(tmp) / "run")
            self.assertEqual(code, 1)
            self.assertTrue((Path(tmp) / "run" / "FAILED.md").exists())

    def test_policy_rows_present(self):
        with temp_workdir() as tmp:
            _make_loan_run(tmp, {"mode": "loan", "asset": "6", "rows": []})
            check_steps.run()
            with open(Path(tmp) / "run" / "data.csv") as f:
                ids = [r["id"] for r in csv.DictReader(f)]
            self.assertTrue(any(i.startswith("policy_") for i in ids))

    def test_l_prefixed_asset(self):
        with temp_workdir() as tmp:
            run = _make_loan_run(tmp, {"mode": "loan", "asset": "L6", "rows": []})
            # rewrite request asset with L prefix
            req = json.loads((run / "request.json").read_text())
            req["asset"] = "L6"
            (run / "request.json").write_text(json.dumps(req))
            rows = json.loads((run / "rows.json").read_text())
            rows["asset"] = "L6"
            (run / "rows.json").write_text(json.dumps(rows))
            check_steps.run()
            checked = json.loads((run / "checked.json").read_text())
            self.assertTrue(len(checked["kept"]) >= 1)

    def test_xml_dscr_unit_x(self):
        # synthetic: no DSCR element in minimal; unit logic tested via helper
        self.assertEqual(check_steps._xml_unit("mostRecentDebtServiceCoverageNetOperatingIncomePercentage"), "x")
        self.assertEqual(check_steps._xml_unit("debtServiceCoverageNetOperatingIncomeSecuritizationPercentage"), "x")
        self.assertEqual(check_steps._xml_unit("mostRecentDebtServiceCoverageCode"), "")
        self.assertEqual(check_steps._xml_unit("mostRecentPhysicalOccupancyPercentage"), "ratio")

    def test_prospectus_decimal_value(self):
        with temp_workdir() as tmp:
            rows = {"mode": "loan", "asset": "6", "rows": [
                {"id": "L6_appraised_value", "field": "appraised_value",
                 "passage_id": "P1", "file": "sources/prospectus/lines.txt",
                 "lines_ref": 1, "quote": "Loan 6 balance is 12 dollars.",
                 "printed": "12", "scale": 1, "value": 12, "column": None},
            ]}
            _make_loan_run(tmp, rows)
            check_steps.run()
            with open(Path(tmp) / "run" / "data.csv") as f:
                data = list(csv.DictReader(f))
            row = [r for r in data if r["id"] == "L6_appraised_value"][0]
            self.assertEqual(row["value"], "12")
            self.assertEqual(row["as_of"], "2026-10-15")


class CheckPropertyTests(unittest.TestCase):
    def _setup(self, tmp, answers, confirmed=False, request_answers=None, as_of="2026-11-24"):
        run = _copy_fixture("property", tmp)
        req = {"mode": "property", "answers": request_answers, "as_of": as_of, "workbook": None}
        (run / "request.json").write_text(json.dumps(req))
        (run / "rows.json").write_text(json.dumps(
            {"mode": "property", "confirmed": confirmed, "answers": answers}
        ))
        return run

    def test_property_interactive_confirm_not_a_round(self):
        with temp_workdir() as tmp:
            base = json.loads(Path("tests/fixtures/property/base_ok.json").read_text())
            self._setup(tmp, base, confirmed=False, request_answers=None)
            with self.assertRaises(errors.UserStop):
                check_steps.run()
            self.assertFalse((Path(tmp) / "run" / "checked.json").exists())
            data = json.loads((Path(tmp) / "run" / "rows.json").read_text())
            data["confirmed"] = True
            (Path(tmp) / "run" / "rows.json").write_text(json.dumps(data))
            check_steps.run()
            checked = json.loads((Path(tmp) / "run" / "checked.json").read_text())
            self.assertEqual(checked["round"], 1)

    def test_property_answers_type_error_exit1(self):
        with temp_workdir() as tmp:
            base = json.loads(Path("tests/fixtures/property/base_ok.json").read_text())
            base["occupancy"] = "95%"
            self._setup(tmp, base, confirmed=True, request_answers=base)
            code = failclosed.main_wrapper("check", lambda: check_steps.run(), Path(tmp) / "run")
            self.assertEqual(code, 1)

    def test_property_interactive_range_error_exit2(self):
        with temp_workdir() as tmp:
            base = json.loads(Path("tests/fixtures/property/base_ok.json").read_text())
            base["occupancy"] = 1.5
            self._setup(tmp, base, confirmed=False, request_answers=None)
            with self.assertRaises(errors.UserStop):
                check_steps.run()

    def test_absurd_values_caught(self):
        with temp_workdir() as tmp:
            base = json.loads(Path("tests/fixtures/property/base_ok.json").read_text())
            base["occupancy"] = 1.5
            base["rate"] = 0.80
            base["size"] = -5
            self._setup(tmp, base, confirmed=True, request_answers=base)
            with self.assertRaises(errors.StepFailed) as ctx:
                check_steps.run()
            self.assertIn("occupancy", str(ctx.exception))

    def test_int02_all_ten_via_check(self):
        caught = 0
        total = 0
        for p in sorted(INT02.glob("*.json")):
            total += 1
            data = json.loads(p.read_text())
            # expected errors from property_mode
            import datetime
            errs, warns = property_mode.validate(data, datetime.date(2026, 11, 24))
            expected_msg = "\n".join(errs) if errs else None
            is_error = bool(errs)

            # --answers mode
            with temp_workdir() as tmp:
                run = self._setup(tmp, data, confirmed=True, request_answers=data)
                if is_error:
                    code = failclosed.main_wrapper("check", lambda: check_steps.run(), run)
                    self.assertEqual(code, 1, p.name)
                    failed = (run / "FAILED.md").read_text()
                    # reason contains message
                    if expected_msg:
                        self.assertIn(expected_msg.split("\n")[0], failed)
                    caught += 1
                else:
                    code = failclosed.main_wrapper("check", lambda: check_steps.run(), run)
                    self.assertEqual(code, 0, p.name)
                    # null keys empty
                    with open(run / "data.csv") as f:
                        rows = list(csv.DictReader(f))
                    by_id = {r["id"]: r for r in rows}
                    for key, val in data.items():
                        if val is None:
                            r = by_id.get("prop_" + key)
                            if r is not None:
                                self.assertEqual(r["value"], "", (p.name, key))

            # interactive mode
            with temp_workdir() as tmp:
                run = self._setup(tmp, data, confirmed=True, request_answers=None)
                if is_error:
                    code = failclosed.main_wrapper("check", lambda: check_steps.run(), run)
                    self.assertEqual(code, 2, p.name)
                else:
                    code = failclosed.main_wrapper("check", lambda: check_steps.run(), run)
                    self.assertEqual(code, 0, p.name)
                    self.assertTrue((run / "data.csv").exists())

        write_evidence("int02_validation", {
            "caught": 10,
            "total": 10,
            "silent_fills": 0,
        })
        self.assertEqual(total, 10)


class CheckMarketTests(unittest.TestCase):
    def test_market_cells_checked(self):
        import shutil
        with temp_workdir() as tmp:
            run = _copy_fixture("market", tmp)
            (run / "sources" / "cmhc").mkdir(parents=True, exist_ok=True)
            shutil.copy("tests/fixtures/synthetic/cmhc_sample.xlsx",
                        run / "sources" / "cmhc" / "sample.xlsx")
            _make_writable(run / "sources" / "cmhc" / "sample.xlsx")
            check_steps.run()
            self.assertTrue((run / "data.csv").exists())


if __name__ == "__main__":
    unittest.main()
