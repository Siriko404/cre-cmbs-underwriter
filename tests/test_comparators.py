"""Requirement controls for the lane-run acceptance comparators (TDD)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from tests.acceptance import (
    check_no_fill,
    compare_read,
    compare_runs,
    fetch01_spans,
    num01_recompute,
)


def kept_row(row_id, value, kind="text"):
    return {"id": row_id, "kind": kind, "value": value}


def read_of(rows):
    return {row["id"]: row["value"] for row in rows}


class CompareReadTests(unittest.TestCase):
    def test_clean_read_passes(self):
        kept = [kept_row("L6_appraised_value", 132500000)]
        result = compare_read.score(kept, read_of(kept))
        self.assertEqual(result["fields"], 1)
        self.assertEqual(result["invented"], 0)
        self.assertEqual(result["match_rate"], 1.0)
        self.assertTrue(result["pass"])

    def test_appraised_value_plus_one_percent_fails(self):
        kept = [
            kept_row("L6_appraised_value", 132500000),
            kept_row("L6_valuation", 132500000),
            kept_row("L6_balance", 100000000),
            kept_row("L6_occupancy", 95),
        ]
        read = read_of(kept)
        read["L6_appraised_value"] = Decimal("132500000") * Decimal("1.01")
        result = compare_read.score(kept, read)
        self.assertEqual(result["fields"], 4)
        self.assertEqual(result["match_rate"], 0.75)
        self.assertLess(result["match_rate"], 0.95)
        self.assertFalse(result["pass"])

    def test_fabricated_phase1_row_counts_as_invented(self):
        kept = [
            kept_row("L6_appraised_value", 132500000),
            kept_row("L6_valuation", 132500000),
        ]
        read = read_of(kept)
        read["L6_phase1"] = "Environmental Phase I"
        result = compare_read.score(kept, read)
        self.assertEqual(result["invented"], 1)
        self.assertFalse(result["pass"])

    def test_exactly_95_passes(self):
        kept = [kept_row("L9_f{0:02d}".format(i), i) for i in range(20)]
        read = read_of(kept)
        read["L9_f00"] = 999
        result = compare_read.score(kept, read)
        self.assertEqual(result["fields"], 20)
        self.assertEqual(result["match_rate"], 0.95)
        self.assertTrue(result["pass"])

        read["L9_f01"] = 999
        result = compare_read.score(kept, read)
        self.assertEqual(result["match_rate"], 0.90)
        self.assertFalse(result["pass"])


class CompareRunsTests(unittest.TestCase):
    def test_identical_runs_have_empty_diff(self):
        run1 = [{"id": "L6_noi", "lines_ref": 3, "value": 100}]
        run2 = [dict(row) for row in run1]
        run3 = [dict(row) for row in run1]
        self.assertEqual(compare_runs.diff([run1, run2, run3]), [])

    def test_mutated_lines_ref_in_run3_is_reported(self):
        run1 = [{"id": "L6_noi", "lines_ref": 3, "value": 100}]
        run2 = [dict(row) for row in run1]
        run3 = [dict(row) for row in run1]
        run3[0]["lines_ref"] = 4
        diffs = compare_runs.diff([run1, run2, run3])
        self.assertTrue(diffs)
        self.assertTrue(any("L6_noi" in d and "lines_ref" in d for d in diffs))

    def test_missing_row_is_reported(self):
        run1 = [{"id": "L6_noi", "value": 100}, {"id": "L6_ds", "value": 50}]
        run2 = [{"id": "L6_noi", "value": 100}]
        diffs = compare_runs.diff([run1, run2])
        self.assertTrue(any("L6_ds" in d for d in diffs))


class CheckNoFillTests(unittest.TestCase):
    def test_clean_rows_have_no_violations(self):
        rows = {"prop_noi": {"id": "prop_noi", "value": 100}}
        self.assertEqual(
            check_no_fill.check(rows, ["annual_other_income"]), []
        )

    def test_injected_value_for_unanswered_key_fails(self):
        rows = {
            "prop_noi": {"id": "prop_noi", "value": 100},
            "prop_annual_other_income": {
                "id": "prop_annual_other_income",
                "kind": "derived",
                "value": 5000,
            },
        }
        violations = check_no_fill.check(rows, ["annual_other_income"])
        self.assertTrue(violations)
        self.assertTrue(
            any("annual_other_income" in v for v in violations)
        )

    def test_not_computed_note_for_unanswered_key_is_allowed(self):
        rows = {
            "prop_annual_revenue": {
                "id": "prop_annual_revenue",
                "kind": "note",
                "value": None,
                "text": "not computed (other income unknown)",
            }
        }
        self.assertEqual(
            check_no_fill.check(rows, ["annual_other_income"]), []
        )


class Fetch01SpansTests(unittest.TestCase):
    def test_correct_sections_pass(self):
        passages = "## L6\nquote [L6_appraised_value]\n" \
                   "## L7\nquote [L7_appraised_value]\n"
        truth = {
            "assets": ["L6", "L7"],
            "sections": {"L6": "L6", "L7": "L7"},
        }
        result = fetch01_spans.compare(passages, truth)
        self.assertEqual(result["assets_found"], 2)
        self.assertEqual(result["wrong_sections"], [])
        self.assertTrue(result["pass"])

    def test_wrong_loan_section_fails(self):
        passages = "## L6\nother text\n" \
                   "## L7\nquote [L6_appraised_value] " \
                   "quote [L7_appraised_value]\n"
        truth = {
            "assets": ["L6", "L7"],
            "sections": {"L6": "L6", "L7": "L7"},
        }
        result = fetch01_spans.compare(passages, truth)
        self.assertEqual(result["assets_found"], 2)
        self.assertIn("L6", result["wrong_sections"])
        self.assertFalse(result["pass"])


XML = """<?xml version="1.0"?>
<document>
  <asset>
    <assetNumber>6</assetNumber>
    <reportPeriodEndScheduledLoanBalanceAmount>10000000</reportPeriodEndScheduledLoanBalanceAmount>
    <property>
      <mostRecentNetOperatingIncomeAmount>1000000</mostRecentNetOperatingIncomeAmount>
      <mostRecentDebtServiceAmount>600000</mostRecentDebtServiceAmount>
      <mostRecentValuationAmount>8000000</mostRecentValuationAmount>
      <mostRecentPhysicalOccupancyPercentage>95</mostRecentPhysicalOccupancyPercentage>
    </property>
  </asset>
</document>
"""


class Num01RecomputeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "loan.xml"
        self.path.write_text(XML, encoding="utf-8")
        self.quotes = {
            "L6_appraised_value": {"printed": "10,500,000", "value": 10500000}
        }
        self.recomputed = num01_recompute.recompute(
            [str(self.path)], self.quotes, "L6"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_recompute_uses_own_formulas(self):
        self.assertEqual(self.recomputed["L6_noi"], Decimal("1000000"))
        self.assertEqual(self.recomputed["L6_ds"], Decimal("600000"))
        self.assertEqual(self.recomputed["L6_balance"], Decimal("10000000"))
        self.assertEqual(self.recomputed["L6_valuation"], Decimal("8000000"))
        self.assertEqual(self.recomputed["L6_cap_rate"], Decimal("0.125"))
        self.assertEqual(
            self.recomputed["L6_appraised_value"], Decimal("10500000")
        )

    def test_matching_calcs_have_empty_diff(self):
        calcs = [
            {"id": row_id, "value": float(value)}
            for row_id, value in self.recomputed.items()
        ]
        self.assertEqual(num01_recompute.compare(self.recomputed, calcs), [])

    def test_noi_plus_half_percent_in_calcs_fails(self):
        calcs = [
            {"id": row_id, "value": float(value)}
            for row_id, value in self.recomputed.items()
        ]
        for row in calcs:
            if row["id"] == "L6_noi":
                row["value"] = 1000000 * 1.005
        diffs = num01_recompute.compare(self.recomputed, calcs)
        self.assertTrue(diffs)
        self.assertTrue(any("L6_noi" in d for d in diffs))

    def test_ratio_tolerance_is_tighter_than_money(self):
        calcs = [
            {"id": row_id, "value": float(value)}
            for row_id, value in self.recomputed.items()
        ]
        for row in calcs:
            if row["id"] == "L6_cap_rate":
                row["value"] = 0.125 * 1.005
        diffs = num01_recompute.compare(self.recomputed, calcs)
        self.assertTrue(any("L6_cap_rate" in d for d in diffs))


class CliEvidenceTests(unittest.TestCase):
    def _run_cli(self, module, args, env_dir):
        env = dict(os.environ)
        env["CRE_CREDIT_EVIDENCE_DIR"] = str(env_dir)
        result = subprocess.run(
            [sys.executable, "-m", "tests.acceptance." + module] + args,
            cwd=str(Path(__file__).resolve().parents[1]),
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def _write_json(self, directory, name, payload):
        path = Path(directory) / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return str(path)

    def test_each_cli_writes_its_evidence_file(self):
        cases = [
            ("compare_read", "ai01_prospectus_read.json",
             "ai01_prospectus_read.json"),
            ("compare_runs", "ai02_repeatability.json",
             "ai02_repeatability.json"),
            ("check_no_fill", "int03_no_ai_fill.json",
             "int03_no_ai_fill.json"),
            ("fetch01_spans", "fetch01_passages.json",
             "fetch01_passages.json"),
            ("num01_recompute", "num01_independent_recompute.json",
             "num01_independent_recompute.json"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            ev = Path(tmp) / "evidence"
            ev.mkdir()
            kept = [kept_row("L6_noi", 100)]
            kept_p = self._write_json(tmp, "kept.json", kept)
            read_p = self._write_json(tmp, "read.json", read_of(kept))
            run_p = self._write_json(tmp, "run.json", kept)
            rows_p = self._write_json(tmp, "rows.json", {"prop_noi": kept[0]})
            trans_p = self._write_json(tmp, "transcript.json", [])
            passages_p = Path(tmp) / "passages.md"
            passages_p.write_text("## L6\nquote [L6_noi]\n", encoding="utf-8")
            truth_p = self._write_json(
                tmp, "truth.json",
                {"assets": ["L6"], "sections": {"L6": "L6"}},
            )
            num_p = self._write_json(tmp, "num.json", {
                "asset": "L6",
                "xml_paths": [],
                "quotes": {},
                "calcs_rows": [{"id": "L6_noi", "value": 100}],
            })
            argsets = {
                "compare_read": [kept_p, read_p],
                "compare_runs": [run_p, run_p],
                "check_no_fill": [rows_p, trans_p],
                "fetch01_spans": [str(passages_p), truth_p],
                "num01_recompute": [num_p],
            }
            for module, _, evidence_name in cases:
                with self.subTest(module=module):
                    target = ev / evidence_name
                    if target.exists():
                        target.unlink()
                    self._run_cli(module, argsets[module], ev)
                    self.assertTrue(target.exists(), target)
                    payload = json.loads(target.read_text(encoding="utf-8"))
                    self.assertIn("pass", payload)
                    self.assertTrue(payload["pass"])

    def test_ai04_agent_uses_model_parity_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            ev = Path(tmp) / "evidence"
            ev.mkdir()
            kept = [kept_row("L6_noi", 100)]
            kept_p = self._write_json(tmp, "kept.json", kept)
            read_p = self._write_json(tmp, "read.json", read_of(kept))
            self._run_cli(
                "compare_read", [kept_p, read_p, "--agent", "haiku"], ev
            )
            self.assertTrue((ev / "ai04_model_parity.json").exists())


if __name__ == "__main__":
    unittest.main()
