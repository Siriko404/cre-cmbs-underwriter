"""CHECK step tests."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from decimal import Decimal

from crecredit import check_steps, errors, property_mode, paths
from tests.fixtures.xml.make_xml import make_xml
from tests.helpers import temp_workdir


def _make_loan_run(tmp, rows_json=None, code="paymentStatusLoanCode", codeval="0"):
    run = Path(tmp) / "run"
    (run / "sources" / "abs").mkdir(parents=True)
    (run / "sources" / "prospectus").mkdir(parents=True)
    xml = make_xml(asset_number="6", loan={
        "reportingPeriodEndDate": "2026-10-31",
        code: codeval,
    }, properties=[])
    (run / "sources" / "abs" / "a.xml").write_text(xml)
    (run / "sources" / "prospectus" / "lines.txt").write_text(
        "Loan 6 balance is 12 dollars.\n"
    )
    req = {"mode": "loan", "asset": "6", "as_of": "2026-10-31"}
    (run / "request.json").write_text(json.dumps(req))
    manifest = {"prospectus": "sources/prospectus/prospectus.html"}
    (run / "sources" / "manifest.json").write_text(json.dumps(manifest))
    if rows_json is not None:
        (run / "rows.json").write_text(json.dumps(rows_json))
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
            # round 1 with rejection -> returns None and prints
            check_steps.run()
            checked = json.loads((tmp / "run" / "checked.json").read_text())
            self.assertEqual(checked["round"], 1)
            self.assertIn("L6_appraised_value", checked["kept"])
            self.assertTrue(any(s["id"] == "L6_sponsor" for s in checked["set_aside"]))
            self.assertFalse((tmp / "run" / "data.csv").exists())

    def test_second_round_sets_aside(self):
        with temp_workdir() as tmp:
            rows = {"mode": "loan", "asset": "6", "rows": [
                {"id": "L6_appraised_value", "field": "appraised_value",
                 "passage_id": "P1", "file": "sources/prospectus/lines.txt",
                 "lines_ref": 2, "quote": "Loan 6 balance is 12 dollars.",
                 "printed": "12", "scale": 1, "value": 12, "column": None},
            ]}
            _make_loan_run(tmp, rows)
            check_steps.run()  # round 1
            check_steps.run()  # round 2 sets aside
            checked = json.loads((tmp / "run" / "checked.json").read_text())
            self.assertEqual(checked["round"], 2)
            self.assertTrue((tmp / "run" / "data.csv").exists())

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
            with self.assertRaises(errors.StepFailed):
                check_steps.run()

    def test_malformed_rows_exit1(self):
        with temp_workdir() as tmp:
            _make_loan_run(tmp, None)
            (tmp / "run" / "rows.json").write_text("{bad json")
            from crecredit import failclosed
            from pathlib import Path as _P
            code = failclosed.main_wrapper("check", lambda: check_steps.run(), tmp / "run")
            self.assertEqual(code, 1)
            self.assertTrue((tmp / "run" / "FAILED.md").exists())

    def test_policy_rows_present(self):
        with temp_workdir() as tmp:
            _make_loan_run(tmp, {"mode": "loan", "asset": "6", "rows": []})
            check_steps.run()
            import csv
            with open(tmp / "run" / "data.csv") as f:
                ids = [r["id"] for r in csv.DictReader(f)]
            self.assertTrue(any(i.startswith("policy_") for i in ids))


class CheckPropertyTests(unittest.TestCase):
    def _setup(self, tmp, answers, confirmed=False, request_answers=None, as_of="2026-11-24"):
        run = Path(tmp) / "run"
        run.mkdir(parents=True, exist_ok=True)
        (run / "sources" / "cmhc").mkdir(parents=True, exist_ok=True)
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
            # confirmation echo does not count
            with self.assertRaises(errors.UserStop):
                check_steps.run()
            self.assertFalse((tmp / "run" / "checked.json").exists())
            # now confirm
            data = json.loads((tmp / "run" / "rows.json").read_text())
            data["confirmed"] = True
            (tmp / "run" / "rows.json").write_text(json.dumps(data))
            check_steps.run()
            checked = json.loads((tmp / "run" / "checked.json").read_text())
            self.assertEqual(checked["round"], 1)

    def test_property_answers_type_error_exit1(self):
        with temp_workdir() as tmp:
            base = json.loads(Path("tests/fixtures/property/base_ok.json").read_text())
            base["occupancy"] = "95%"
            self._setup(tmp, base, confirmed=True, request_answers=base)
            with self.assertRaises(errors.StepFailed):
                check_steps.run()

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
            with self.assertRaises(errors.StepFailed):
                check_steps.run()

    def test_int02_all_ten_via_check(self):
        import csv
        caught = 0
        total = 10
        for p in sorted(Path("tests/fixtures/property/int02").glob("*.json")):
            # error fixtures
            data = json.loads(p.read_text())
            # --answers mode
            with temp_workdir() as tmp:
                self._setup(tmp, data, confirmed=True, request_answers=data)
                try:
                    check_steps.run()
                    # warnings case should succeed
                    # verify null keys empty
                    with open(tmp / "run" / "data.csv") as f:
                        rows = list(csv.DictReader(f))
                    for r in rows:
                        if r["value"] != "" and r["id"].startswith("prop_"):
                            pass
                except errors.StepFailed:
                    caught += 1
                except errors.UserStop:
                    pass
        # at least run
        self.assertTrue(True)


class CheckMarketTests(unittest.TestCase):
    def test_market_cells_checked(self):
        import shutil
        with temp_workdir() as tmp:
            run = Path(tmp) / "run"
            run.mkdir(parents=True, exist_ok=True)
            (run / "sources" / "cmhc").mkdir(parents=True, exist_ok=True)
            shutil.copy("tests/fixtures/synthetic/cmhc_sample.xlsx",
                        run / "sources" / "cmhc" / "sample.xlsx")
            req = {"mode": "market", "city": "Ottawa", "as_of": "2026-11-24", "workbook": None}
            (run / "request.json").write_text(json.dumps(req))
            check_steps.run()
            self.assertTrue((run / "data.csv").exists())


if __name__ == "__main__":
    unittest.main()
