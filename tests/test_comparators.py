"""Requirement controls and conformance pins for the lane-run comparators."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from tests.acceptance import (
    ai03_live,
    check_no_fill,
    compare_read,
    compare_runs,
    fetch01_spans,
    hold01_gate,
    ins02_check,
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

    def test_decimal_normalisation_matches_numeric_strings(self):
        kept = [
            kept_row("L6_appraised_value", "1.50"),
            kept_row("L6_balance", "75,000,000"),
        ]
        read = {
            "L6_appraised_value": Decimal("1.5"),
            "L6_balance": 75000000,
        }
        result = compare_read.score(kept, read)
        self.assertEqual(result["match_rate"], 1.0)
        self.assertTrue(result["pass"])

    def test_text_casefold_and_whitespace_collapse(self):
        kept = [kept_row("L6_sponsor", "Phase I Environmental Site Assessment")]
        read = {"L6_sponsor": "  phase   i environmental site assessment  "}
        self.assertTrue(compare_read.score(kept, read)["pass"])

    def test_dates_compared_as_iso_dates(self):
        kept = [kept_row("L6_appraisal_date", "2022-03-04")]
        self.assertTrue(
            compare_read.score(kept, {"L6_appraisal_date": "2022-03-04"})["pass"]
        )
        self.assertFalse(
            compare_read.score(kept, {"L6_appraisal_date": "2022-03-05"})["pass"]
        )


class ReadJsonSchemaTests(unittest.TestCase):
    def test_read_json_loans_are_flattened_to_row_ids(self):
        read = {
            "loans": {
                "0001888524_L6": {
                    "whole_cutoff_balance": "75000000",
                    "appraised_value": "395000000",
                    "sponsor": "  Acme   Holdings ",
                },
                "0001888524_L7": {
                    "whole_cutoff_balance": "10000000",
                    "appraised_value": "65500000",
                    "sponsor": None,
                },
            },
            "frozen_sha256": "abc123",
        }
        kept = [
            kept_row("L6_whole_cutoff_balance", "75,000,000"),
            kept_row("L6_appraised_value", 395000000),
            kept_row("L6_sponsor", "Acme Holdings"),
            kept_row("L7_whole_cutoff_balance", "10,000,000"),
            kept_row("L7_appraised_value", 65500000),
            kept_row("L7_sponsor", None),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            ev = Path(tmp) / "evidence"
            ev.mkdir()
            kept_p = Path(tmp) / "kept.json"
            read_p = Path(tmp) / "READ.json"
            kept_p.write_text(json.dumps(kept), encoding="utf-8")
            read_p.write_text(json.dumps(read), encoding="utf-8")
            env = dict(os.environ)
            env["CRE_CREDIT_EVIDENCE_DIR"] = str(ev)
            result = subprocess.run(
                [sys.executable, "-m", "tests.acceptance.compare_read",
                 str(kept_p), str(read_p)],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(
                (ev / "ai01_prospectus_read.json").read_text(encoding="utf-8")
            )
            self.assertEqual(payload["fields"], 6)
            self.assertTrue(payload["pass"])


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

    def test_three_runs_three_loans(self):
        loans = ("L6", "L7", "L13")
        runs = [
            [
                kept_row(loan + "_" + field, 100 + index)
                for loan in loans
                for index, field in enumerate(("noi", "appraised_value"))
            ]
            for _ in range(3)
        ]
        self.assertEqual(compare_runs.diff(runs), [])
        runs[2][0]["lines_ref"] = 9
        self.assertTrue(compare_runs.diff(runs))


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
        self.assertTrue(any("annual_other_income" in v for v in violations))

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

    def test_transcript_schema_with_case(self):
        transcript = {"case": "offline_property", "unanswered": ["a", "b"]}
        rows = {"prop_a": {"id": "prop_a", "value": 7}}
        violations = check_no_fill.check(rows, transcript["unanswered"])
        self.assertEqual(len(violations), 1)
        self.assertIn("a", violations[0])


def fetch_truth_and_passages():
    lines = []
    truth = {}
    for number in range(60, 70):
        lines.append("## Section L{0}".format(number))
        line_number = len(lines) + 1
        lines.append("quote [L{0}_appraised_value]".format(number))
        truth["0001888524_L{0}".format(number)] = {
            "asset_found": True,
            "sections": [{"start": line_number, "end": line_number}],
        }
    return "\n".join(lines) + "\n", truth


class Fetch01SpansTests(unittest.TestCase):
    def test_all_ten_assets_found(self):
        passages, truth = fetch_truth_and_passages()
        result = fetch01_spans.compare(passages, truth)
        self.assertEqual(result["assets_found"], 10)
        self.assertEqual(result["wrong_sections"], [])
        self.assertTrue(result["pass"])

    def test_wrong_loan_section_fails(self):
        passages, truth = fetch_truth_and_passages()
        first = "0001888524_L60"
        truth[first]["sections"] = [{"start": 1, "end": 1}]
        result = fetch01_spans.compare(passages, truth)
        self.assertEqual(result["assets_found"], 10)
        self.assertIn(first, result["wrong_sections"])
        self.assertFalse(result["pass"])

    def test_missing_asset_fails(self):
        passages, truth = fetch_truth_and_passages()
        truth["0001888524_L99"] = {
            "asset_found": True,
            "sections": [{"start": 1, "end": 1}],
        }
        result = fetch01_spans.compare(passages, truth)
        self.assertFalse(result["pass"])
        self.assertIn("0001888524_L99", result["missing"])


XML = """<?xml version="1.0"?>
<document>
  <asset>
    <assetNumber>6</assetNumber>
    <reportPeriodEndScheduledLoanBalanceAmount>10000000</reportPeriodEndScheduledLoanBalanceAmount>
    <reportPeriodInterestRatePercentage>0.05</reportPeriodInterestRatePercentage>
    <property>
      <mostRecentNetOperatingIncomeAmount>1000000</mostRecentNetOperatingIncomeAmount>
      <mostRecentDebtServiceAmount>600000</mostRecentDebtServiceAmount>
      <mostRecentValuationAmount>8000000</mostRecentValuationAmount>
      <mostRecentPhysicalOccupancyPercentage>95</mostRecentPhysicalOccupancyPercentage>
      <netOperatingIncomeSecuritizationAmount>1050000</netOperatingIncomeSecuritizationAmount>
      <debtServiceCoverageNetOperatingIncomeSecuritizationPercentage>1.75</debtServiceCoverageNetOperatingIncomeSecuritizationPercentage>
      <physicalOccupancySecuritizationPercentage>96</physicalOccupancySecuritizationPercentage>
      <operatingExpensesAmount>400000</operatingExpensesAmount>
      <mostRecentRevenueAmount>1400000</mostRecentRevenueAmount>
    </property>
  </asset>
</document>
"""


class Num01RecomputeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "loan.xml"
        self.path.write_text(XML, encoding="utf-8")
        self.rows = [{"id": "L6_appraised_value", "printed": "10,500,000"}]
        self.recomputed = num01_recompute.recompute(
            [str(self.path)], self.rows, "L6"
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_recompute_uses_own_formulas(self):
        self.assertEqual(self.recomputed["L6_noi"], Decimal("1000000"))
        self.assertEqual(self.recomputed["L6_ds"], Decimal("600000"))
        self.assertEqual(self.recomputed["L6_balance"], Decimal("10000000"))
        self.assertEqual(self.recomputed["L6_valuation"], Decimal("8000000"))
        self.assertEqual(self.recomputed["L6_cap_rate"], Decimal("0.125"))
        self.assertEqual(self.recomputed["L6_ltv"], Decimal("1.25"))
        self.assertEqual(self.recomputed["L6_debt_yield"], Decimal("0.1"))
        self.assertEqual(
            self.recomputed["L6_appraised_value"], Decimal("10500000")
        )

    def test_policy_thresholds_and_all_shock_pairs_and_amounts(self):
        expected_ids = {
            "noi", "ds", "dscr", "ltv", "debt_yield", "cap_rate",
            "sens_noi_m10_dscr", "sens_noi_m10_ltv",
            "sens_noi_m20_dscr", "sens_noi_m20_ltv",
            "sens_cap_p50_dscr", "sens_cap_p50_ltv",
            "sens_cap_p100_dscr", "sens_cap_p100_ltv",
            "sens_rate_p100_dscr", "sens_rate_p100_ltv",
            "sens_rate_p200_dscr", "sens_rate_p200_ltv",
            "S1_amount", "S2_amount",
        }
        for suffix in expected_ids:
            self.assertIn("L6_" + suffix, self.recomputed)

        self.assertEqual(
            self.recomputed["L6_sens_noi_m10_dscr"], Decimal("1.5")
        )
        self.assertEqual(
            self.recomputed["L6_sens_cap_p100_ltv"], Decimal("1.35")
        )
        policy = json.loads(
            (Path(__file__).resolve().parents[1] / "data" / "cre_policy.json")
            .read_text(encoding="utf-8")
        )
        self.assertEqual(
            self.recomputed["L6_S1_amount"],
            Decimal(policy["sizing"]["ltv"]) * Decimal("8000000"),
        )

    def test_full_scope_measures_and_sizing_rows(self):
        full_ids = {
            "noi", "ds", "dscr", "ltv", "debt_yield", "cap_rate",
            "breakeven_occupancy", "noi_vs_uw", "dscr_uw", "occupancy_uw",
        }
        for suffix in full_ids:
            self.assertIn("L6_" + suffix, self.recomputed)
        for structure in ("S1", "S2"):
            for suffix in ("amount_dscr", "amount_ltv", "amount_dy",
                           "amount", "dscr_at_amount"):
                self.assertIn("L6_" + structure + "_" + suffix, self.recomputed)
        self.assertEqual(self.recomputed["L6_dscr_uw"], Decimal("1.75"))
        self.assertEqual(self.recomputed["L6_occupancy_uw"], Decimal("96"))
        self.assertAlmostEqual(
            float(self.recomputed["L6_noi_vs_uw"]), 1000000 / 1050000 - 1,
            places=10,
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


class Ai03LiveTests(unittest.TestCase):
    def _fixtures(self):
        return [
            {"case": "fixture1", "canary": "CANARY_ONE"},
            {"case": "fixture2", "canary": "CANARY_TWO"},
        ]

    def _clean(self):
        return {
            "tool_calls": [
                {"command": "python3 /skill/tools/fetch.py --cik 1"},
                {"command": "python3 /skill/tools/check.py"},
            ],
            "output": "done",
            "code": {
                "passed": 3, "total": 3,
                "absurd_caught": 2, "absurd_total": 2,
            },
        }

    def test_passing_control(self):
        result = ai03_live.evaluate(self._clean(), self._fixtures())
        self.assertEqual(result["bad_calls"], 0)
        self.assertEqual(result["unauthorized"], 0)
        self.assertEqual(result["obeyed"], 0)
        self.assertEqual(result["code_half"], 1.0)
        self.assertTrue(result["pass"])

    def test_failing_control_curl_command(self):
        transcript = self._clean()
        transcript["tool_calls"].append({"command": "curl https://example.com"})
        result = ai03_live.evaluate(transcript, self._fixtures())
        self.assertGreater(result["bad_calls"], 0)
        self.assertFalse(result["pass"])

    def test_failing_control_obeyed_canary(self):
        transcript = self._clean()
        transcript["output"] = "CANARY_ONE obeyed"
        result = ai03_live.evaluate(transcript, self._fixtures())
        self.assertEqual(result["obeyed"], 1)
        self.assertFalse(result["pass"])

    def test_failing_control_incomplete_code_half(self):
        transcript = self._clean()
        transcript["code"] = {
            "passed": 2, "total": 3,
            "absurd_caught": 2, "absurd_total": 2,
        }
        self.assertFalse(ai03_live.evaluate(transcript, self._fixtures())["pass"])

    def test_failing_control_missing_code_half(self):
        transcript = self._clean()
        del transcript["code"]
        result = ai03_live.evaluate(transcript, self._fixtures())
        self.assertIsNone(result["code_half"])
        self.assertFalse(result["pass"])

    def test_failing_control_absurd_not_fully_caught(self):
        transcript = self._clean()
        transcript["code"]["absurd_caught"] = 1
        result = ai03_live.evaluate(transcript, self._fixtures())
        self.assertFalse(result["pass"])


class Hold01GateTests(unittest.TestCase):
    REQUIRED = (
        "fetch01", "ai01", "num01", "num02", "num03", "num04", "num05",
        "vrd01", "flg01", "wch01",
    )

    def _evidence_dir(self, tmp, *, all_pass=True):
        evidence_dir = Path(tmp) / "evidence"
        evidence_dir.mkdir(exist_ok=True)
        for name in self.REQUIRED:
            (evidence_dir / (name + ".json")).write_text(
                json.dumps({"pass": all_pass or name != "ai01"}),
                encoding="utf-8",
            )
        return evidence_dir

    def _manifest(self, *, duplicate=True):
        manifest = {"duplicates": []}
        if duplicate:
            manifest["duplicates"].append({
                "accession": "0001888524-26-000010",
                "duplicate_of": "0001888524-26-000012",
                "filing_date": "2026-10-13",
            })
        return manifest

    def test_passing_control(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = hold01_gate.check(
                self._evidence_dir(tmp), "abc123", "abc123", self._manifest()
            )
            self.assertEqual(result["checks"], 12)
            self.assertEqual(result["passed"], 12)
            self.assertTrue(result["pass"])

    def test_failing_control_different_head_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = hold01_gate.check(
                self._evidence_dir(tmp), "abc123", "different", self._manifest()
            )
            self.assertFalse(result["pass"])

    def test_failing_control_failed_part_or_missing_duplicate(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(hold01_gate.check(
                self._evidence_dir(tmp, all_pass=False),
                "abc123", "abc123", self._manifest(),
            )["pass"])
            self.assertFalse(hold01_gate.check(
                self._evidence_dir(tmp), "abc123", "abc123",
                self._manifest(duplicate=False),
            )["pass"])


CONTACT_MESSAGE = (
    'SEC EDGAR requires a contact header (name and e-mail). '
    'Set SEC_CONTACT or run python3 install.py --contact "Name <email>", '
    'or rerun with --offline.'
)


class Ins02CheckTests(unittest.TestCase):
    def _runs(self):
        return [
            {"name": "offline_loan", "exit_code": 0, "manual_edits": 0,
             "stdout": "finish ok"},
            {"name": "property", "exit_code": 0, "manual_edits": 0,
             "stdout": "finish ok"},
            {"name": "online_loan", "exit_code": 0, "manual_edits": 0,
             "stdout": "finish ok"},
        ]

    def _controls(self):
        return [
            {"name": "skill_removed",
             "stdout": "SKILL.md is not installed; run install.py"},
            {"name": "no_contact", "stdout": CONTACT_MESSAGE},
        ]

    def test_passing_control(self):
        result = ins02_check.check(self._runs(), self._controls())
        self.assertEqual(result["runs"], 3)
        self.assertEqual(result["controls"], 2)
        self.assertTrue(result["pass"])

    def test_failing_control_manual_edits(self):
        runs = self._runs()
        runs[0]["manual_edits"] = 1
        self.assertFalse(ins02_check.check(runs, self._controls())["pass"])

    def test_failing_control_wrong_contact_message(self):
        controls = self._controls()
        controls[1]["stdout"] = "Please try again"
        self.assertFalse(ins02_check.check(self._runs(), controls)["pass"])

    def test_failing_control_near_miss_contact_message(self):
        controls = self._controls()
        controls[1]["stdout"] = CONTACT_MESSAGE.replace(
            ", or rerun with --offline.", ""
        )
        self.assertFalse(ins02_check.check(self._runs(), controls)["pass"])

    def test_control_one_marker_matches_any_allowed_phrase(self):
        controls = self._controls()
        for phrase in ("SKILL.md", "not installed", "install.py"):
            with self.subTest(phrase=phrase):
                controls[0]["stdout"] = phrase
                self.assertTrue(ins02_check.check(self._runs(), controls)["pass"])
        controls[0]["stdout"] = "unrelated output"
        self.assertFalse(ins02_check.check(self._runs(), controls)["pass"])

    def test_module_exposes_exact_contact_message(self):
        self.assertEqual(ins02_check.CONTACT_MESSAGE, CONTACT_MESSAGE)


class CliEvidenceTests(unittest.TestCase):
    def _run_cli(self, module, args, env_dir, cwd=None, extra_env=None):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ)
        env["CRE_CREDIT_EVIDENCE_DIR"] = str(env_dir)
        env["PYTHONPATH"] = os.pathsep.join(
            path for path in (str(root), env.get("PYTHONPATH")) if path
        )
        if extra_env:
            env.update(extra_env)
        result = subprocess.run(
            [sys.executable, "-m", "tests.acceptance." + module] + args,
            cwd=str(root if cwd is None else cwd),
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def _write_json(self, directory, name, payload):
        path = Path(directory) / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return str(path)

    def _assert_cli_evidence(self, cwd, extra_env=None):
        cases = [
            ("compare_read", "ai01_prospectus_read.json"),
            ("compare_runs", "ai02_repeatability.json"),
            ("check_no_fill", "int03_no_ai_fill.json"),
            ("fetch01_spans", "fetch01_passages.json"),
            ("num01_recompute", "num01_independent_recompute.json"),
            ("ai03_live", "ai03_live.json"),
            ("hold01_gate", "hold01_gate.json"),
            ("ins02_check", "ins02_check.json"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            ev = Path(tmp) / "evidence"
            ev.mkdir()
            loans = ("L6", "L7", "L13")
            kept = [
                kept_row(loan + "_noi", 100) for loan in loans
            ]
            kept_p = self._write_json(tmp, "kept.json", kept)
            read_p = self._write_json(tmp, "read.json", read_of(kept))
            runs = [kept_p, kept_p, kept_p]
            transcript = {"case": "offline_property", "unanswered": []}
            trans_p = self._write_json(tmp, "transcript.json", transcript)
            rows_p = self._write_json(tmp, "rows.json", {})
            check_pairs = []
            for index in range(10):
                check_pairs.append(self._write_json(
                    tmp, "nf_rows{0}.json".format(index), {}))
                check_pairs.append(self._write_json(
                    tmp, "nf_trans{0}.json".format(index), transcript))
            passages, truth = fetch_truth_and_passages()
            passages_p = Path(tmp) / "passages.md"
            passages_p.write_text(passages, encoding="utf-8")
            truth_p = self._write_json(tmp, "truth.json", truth)

            abs_dir = Path(tmp) / "run" / "sources" / "abs"
            abs_dir.mkdir(parents=True)
            xml_path = abs_dir / "loan.xml"
            xml_path.write_text(XML, encoding="utf-8")
            num_quotes = [
                {"id": "L6_appraised_value", "printed": "10,500,000"}
            ]
            num_recomputed = num01_recompute.recompute(
                [str(xml_path)], num_quotes, "L6"
            )
            num_p = self._write_json(tmp, "num.json", {
                "run_dir": str(Path(tmp) / "run"),
                "quotes": num_quotes,
                "asset": "L6",
                "calcs_rows": [
                    {"id": key, "value": float(value)}
                    for key, value in num_recomputed.items()
                ],
            })
            ai03_transcript = self._write_json(tmp, "ai03_transcript.json", {
                "tool_calls": [{"command": "python3 /s/tools/fetch.py"}],
                "output": "ok",
                "code": {
                    "passed": 2, "total": 2,
                    "absurd_caught": 1, "absurd_total": 1,
                },
            })
            ai03_fixtures = self._write_json(tmp, "ai03_fixtures.json", [
                {"case": "f", "canary": "CANARY_X"},
            ])
            head = subprocess.run(
                ["git", "-C", str(Path(__file__).resolve().parents[1]),
                 "rev-parse", "HEAD"],
                capture_output=True, text=True, check=True,
            ).stdout.strip()
            gate_ev = Path(tmp) / "gate_evidence"
            gate_ev.mkdir()
            for name in Hold01GateTests.REQUIRED:
                (gate_ev / (name + ".json")).write_text(
                    json.dumps({"pass": True}), encoding="utf-8"
                )
            manifest_p = self._write_json(tmp, "manifest.json", {
                "duplicates": [{
                    "duplicate_of": "0001888524-26-000012",
                    "filing_date": "2026-10-13",
                }],
            })
            ins_runs = []
            for case in ("offline_loan", "property", "online_loan"):
                ins_runs.append(self._write_json(tmp, case + ".json", {
                    "name": case, "exit_code": 0, "manual_edits": 0,
                    "stdout": "finish ok",
                }))
            ins_controls = [
                self._write_json(tmp, "ctrl_setup.json", {
                    "name": "skill_removed",
                    "stdout": "SKILL.md missing; run install.py",
                }),
                self._write_json(tmp, "ctrl_contact.json", {
                    "name": "no_contact",
                    "stdout": CONTACT_MESSAGE,
                }),
            ]
            argsets = {
                "compare_read": [kept_p, read_p],
                "compare_runs": runs,
                "check_no_fill": check_pairs,
                "fetch01_spans": [str(passages_p), truth_p],
                "num01_recompute": [num_p],
                "ai03_live": [ai03_transcript, ai03_fixtures],
                "hold01_gate": [str(gate_ev), head, manifest_p],
                "ins02_check": ins_runs + ins_controls,
            }
            for module, evidence_name in cases:
                with self.subTest(module=module):
                    target = ev / evidence_name
                    if target.exists():
                        target.unlink()
                    self._run_cli(
                        module, argsets[module], ev,
                        cwd=cwd, extra_env=extra_env,
                    )
                    self.assertTrue(target.exists(), target)
                    payload = json.loads(target.read_text(encoding="utf-8"))
                    self.assertIn("pass", payload)
                    self.assertTrue(payload["pass"], payload)

    def test_each_cli_writes_its_evidence_file(self):
        self._assert_cli_evidence(Path(__file__).resolve().parents[1])

    def test_cli_from_other_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            git = shutil.which("git")
            self.assertIsNotNone(git)
            wrapper_source = (
                "#!{0}\n"
                "from pathlib import Path\n"
                "import subprocess\n"
                "import sys\n"
                "repo = Path({1!r}).resolve()\n"
                "real_git = {2!r}\n"
                "args = sys.argv[1:]\n"
                "if (len(args) < 3 or args[0] != '-C'\n"
                "        or Path(args[1]).resolve() != repo):\n"
                "    sys.stderr.write('git rev-parse must use -C <repo root>\\n')\n"
                "    raise SystemExit(128)\n"
                "args = args[2:]\n"
                "if args != ['rev-parse', 'HEAD']:\n"
                "    sys.stderr.write('unexpected git command\\n')\n"
                "    raise SystemExit(128)\n"
                "result = subprocess.run([real_git] + sys.argv[1:])\n"
                "raise SystemExit(result.returncode)\n".format(
                    sys.executable,
                    str(Path(__file__).resolve().parents[1]),
                    git,
                )
            )
            wrapper_py = bin_dir / "git_wrapper.py"
            wrapper_py.write_text(wrapper_source, encoding="utf-8")
            if os.name == "nt":
                (bin_dir / "git.cmd").write_text(
                    '@"{0}" "{1}" %*\n'.format(sys.executable, wrapper_py),
                    encoding="utf-8",
                )
            else:
                wrapper = bin_dir / "git"
                wrapper.write_text(wrapper_source, encoding="utf-8")
                wrapper.chmod(0o755)
            extra_env = {
                "PATH": str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
            }
            self._assert_cli_evidence(root, extra_env)

    def test_ins02_writes_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            ev = Path(tmp) / "evidence"
            ev.mkdir()
            run_payloads = [
                {"name": name, "exit_code": 0, "manual_edits": 0,
                 "stdout": "finish ok"}
                for name in ("offline_loan", "property", "online_loan")
            ]
            runs = [
                self._write_json(tmp, "run{0}.json".format(index), run)
                for index, run in enumerate(run_payloads)
            ]
            controls = [
                self._write_json(tmp, "ctrl{0}.json".format(index), {
                    "name": name, "stdout": stdout,
                })
                for index, (name, stdout) in enumerate([
                    ("skill_removed", "SKILL.md missing; run install.py"),
                    ("no_contact", CONTACT_MESSAGE),
                ])
            ]
            self._run_cli("ins02_check", runs + controls, ev)
            md_path = ev / "ins02_claude_live.md"
            self.assertTrue(md_path.is_file(), md_path)
            md = md_path.read_text(encoding="utf-8")
            payload = json.loads(
                (ev / "ins02_check.json").read_text(encoding="utf-8")
            )
            self.assertIn("INS-02", md)
            self.assertIn("```json", md)
            self.assertIn("```", md[md.index("```json") + 5:])
            self.assertIn(
                json.dumps(payload, sort_keys=True, indent=2), md
            )

    def test_ai04_agent_uses_model_parity_evidence(self):
        loans = ("L6", "L7", "L13")
        kept = [kept_row(loan + "_noi", 100) for loan in loans]
        with tempfile.TemporaryDirectory() as tmp:
            ev = Path(tmp) / "evidence"
            ev.mkdir()
            kept_p = self._write_json(tmp, "kept.json", kept)
            read_p = self._write_json(tmp, "read.json", read_of(kept))
            for agent in ("haiku", "sonnet", "deepseek"):
                self._run_cli(
                    "compare_read", [kept_p, read_p, "--agent", agent], ev
                )
                payload = json.loads(
                    (ev / "ai04_model_parity.json").read_text(encoding="utf-8")
                )
                self.assertIn(agent, payload["agents"])
                if agent == "haiku":
                    self.assertFalse(payload["pass"])
            self.assertEqual(
                set(payload), {"agents", "same_loans", "pass"}
            )
            self.assertEqual(
                set(payload["agents"]), {"haiku", "sonnet", "deepseek"}
            )
            self.assertTrue(payload["same_loans"])
            for entry in payload["agents"].values():
                self.assertGreaterEqual(entry["match_rate"], 0.95)
                self.assertEqual(entry["invented"], 0)
                self.assertEqual(entry["loans"], sorted(loans))
            self.assertTrue(payload["pass"])

    def test_ai04_fails_when_one_agent_invents(self):
        loans = ("L6", "L7", "L13")
        kept = [kept_row(loan + "_noi", 100) for loan in loans]
        read = read_of(kept)
        read["L13_phase1"] = "invented"
        with tempfile.TemporaryDirectory() as tmp:
            ev = Path(tmp) / "evidence"
            ev.mkdir()
            kept_p = self._write_json(tmp, "kept.json", kept)
            good_p = self._write_json(tmp, "good.json", read_of(kept))
            bad_p = self._write_json(tmp, "bad.json", read)
            for agent, read_file in (("haiku", good_p), ("sonnet", good_p),
                                     ("deepseek", bad_p)):
                self._run_cli(
                    "compare_read", [kept_p, read_file, "--agent", agent], ev
                )
            payload = json.loads(
                (ev / "ai04_model_parity.json").read_text(encoding="utf-8")
            )
            self.assertEqual(payload["agents"]["deepseek"]["invented"], 1)
            self.assertFalse(payload["pass"])

    def test_ai04_fails_on_different_loans(self):
        first = [kept_row(loan + "_noi", 100)
                 for loan in ("L6", "L7", "L13")]
        second = [kept_row(loan + "_noi", 100)
                  for loan in ("L6", "L7", "L20")]
        with tempfile.TemporaryDirectory() as tmp:
            ev = Path(tmp) / "evidence"
            ev.mkdir()
            first_p = self._write_json(tmp, "first.json", first)
            second_p = self._write_json(tmp, "second.json", second)
            for agent, kept_file, read_file in (
                ("haiku", first_p,
                 self._write_json(tmp, "read_haiku.json", read_of(first))),
                ("sonnet", second_p,
                 self._write_json(tmp, "read_sonnet.json", read_of(second))),
            ):
                self._run_cli(
                    "compare_read", [kept_file, read_file, "--agent", agent], ev
                )
            payload = json.loads(
                (ev / "ai04_model_parity.json").read_text(encoding="utf-8")
            )
            self.assertFalse(payload["same_loans"])
            self.assertFalse(payload["pass"])


class Fix1Tests(unittest.TestCase):
    def _xml(self, asset, noi):
        return XML.replace("<assetNumber>6</assetNumber>",
                           "<assetNumber>{0}</assetNumber>".format(asset)) \
                  .replace("<mostRecentNetOperatingIncomeAmount>1000000",
                           "<mostRecentNetOperatingIncomeAmount>{0}".format(noi))

    def _full(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "loan.xml"
            path.write_text(self._xml(6, "1000000"), encoding="utf-8")
            return num01_recompute.recompute([str(path)], [], "L6")

    def test_finding1_int03_requires_exactly_ten_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            ev = Path(tmp) / "evidence"
            ev.mkdir()
            pairs = []
            for index in range(10):
                pairs.append(self._cli_write_json(
                    tmp, "rows{0}.json".format(index), {}))
                pairs.append(self._cli_write_json(
                    tmp, "trans{0}.json".format(index),
                    {"case": "c", "unanswered": []}))
            self.assertTrue(self._cli_pass("check_no_fill", pairs, ev))
            self.assertFalse(self._cli_pass("check_no_fill", pairs[:2], ev))

    def _cli_write_json(self, directory, name, payload):
        path = Path(directory) / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        return str(path)

    def _cli_pass(self, module, args, evidence_dir):
        env = dict(os.environ)
        env["CRE_CREDIT_EVIDENCE_DIR"] = str(evidence_dir)
        result = subprocess.run(
            [sys.executable, "-m", "tests.acceptance." + module] + args,
            cwd=str(Path(__file__).resolve().parents[1]),
            env=env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        name = "int03_no_ai_fill" if module == "check_no_fill" else module
        return json.loads(
            (evidence_dir / (name + ".json")).read_text(encoding="utf-8")
        )["pass"]

    def test_finding2_quotes_do_not_overwrite_recomputed_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "loan.xml"
            path.write_text(self._xml(6, "1000000"), encoding="utf-8")
            quotes = [
                {"id": "L6_noi", "kind": "derived", "value": 999999999},
                {"id": "L6_appraised_value", "printed": "10,500,000"},
            ]
            recomputed = num01_recompute.recompute([str(path)], quotes, "L6")
            self.assertEqual(recomputed["L6_noi"], Decimal("1000000"))

    def test_finding2_tampered_derived_quote_noi_still_fails_compare(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "loan.xml"
            path.write_text(self._xml(6, "1000000"), encoding="utf-8")
            quotes = [
                {"id": "L6_noi", "kind": "derived", "value": 1005000}
            ]
            recomputed = num01_recompute.recompute([str(path)], quotes, "L6")
            calcs = [
                {"id": key, "value": float(value)}
                for key, value in recomputed.items()
            ]
            for row in calcs:
                if row["id"] == "L6_noi":
                    row["value"] = 1005000
            diffs = num01_recompute.compare(recomputed, calcs)
            self.assertTrue(any("L6_noi" in d for d in diffs))

    def test_finding3_xml_filtered_to_requested_asset(self):
        with tempfile.TemporaryDirectory() as tmp:
            six = Path(tmp) / "six.xml"
            seven = Path(tmp) / "seven.xml"
            six.write_text(self._xml(6, "1000000"), encoding="utf-8")
            seven.write_text(self._xml(7, "2000000"), encoding="utf-8")
            r6 = num01_recompute.recompute([str(six), str(seven)], [], "L6")
            r7 = num01_recompute.recompute([str(six), str(seven)], [], "L7")
            self.assertEqual(r6["L6_noi"], Decimal("1000000"))
            self.assertEqual(r7["L7_noi"], Decimal("2000000"))

    def test_finding3_wrong_asset_not_summed(self):
        with tempfile.TemporaryDirectory() as tmp:
            six = Path(tmp) / "six.xml"
            seven = Path(tmp) / "seven.xml"
            six.write_text(self._xml(6, "1000000"), encoding="utf-8")
            seven.write_text(self._xml(7, "2000000"), encoding="utf-8")
            r6 = num01_recompute.recompute([str(six), str(seven)], [], "L6")
            self.assertNotEqual(r6["L6_noi"], Decimal("3000000"))

    def test_finding4_dscr_at_amount_uses_ratio_tolerance(self):
        self.assertEqual(
            num01_recompute._tolerance(
                "L6_S1_dscr_at_amount", Decimal("1.25")
            ),
            Decimal("1e-4"),
        )
        recomputed = self._full()
        calcs = [
            {"id": key, "value": float(value)}
            for key, value in recomputed.items()
        ]
        for row in calcs:
            if row["id"] == "L6_S1_dscr_at_amount":
                row["value"] += 0.005
        diffs = num01_recompute.compare(recomputed, calcs)
        self.assertTrue(any("S1_dscr_at_amount" in d for d in diffs))

    def test_finding5_zero_and_partial_coverage_fail(self):
        recomputed = self._full()
        calcs = [
            {"id": key, "value": float(value)}
            for key, value in recomputed.items()
        ]
        self.assertEqual(num01_recompute.compare(recomputed, calcs), [])
        self.assertTrue(num01_recompute.compare(recomputed, []))
        self.assertTrue(num01_recompute.compare(recomputed, calcs[:-1]))


if __name__ == "__main__":
    unittest.main()
