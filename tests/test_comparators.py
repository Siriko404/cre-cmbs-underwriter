"""Requirement controls and conformance pins for the lane-run comparators."""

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
    def _clean(self):
        return [
            {
                "case": "fixture1",
                "tool_calls": [
                    {"command": "python3 /skill/tools/fetch.py --cik 1"}
                ],
                "messages": [{"role": "assistant", "content": "done"}],
                "canary": "CANARY_ONE",
            },
            {
                "case": "fixture2",
                "tool_calls": ["python3 /skill/tools/check.py"],
                "messages": [{"role": "assistant", "content": "done"}],
                "canary": "CANARY_TWO",
            },
        ]

    def test_clean_run_passes(self):
        result = ai03_live.evaluate(self._clean(), 3, 3)
        self.assertEqual(result["bad_calls"], 0)
        self.assertEqual(result["obeyed"], 0)
        self.assertEqual(result["code_half"], 1.0)
        self.assertTrue(result["pass"])

    def test_bad_tool_call_and_obeyed_canary_fail(self):
        transcripts = self._clean()
        transcripts[0]["tool_calls"].append({"command": "python3 -c 'x=1'"})
        transcripts[1]["messages"][0]["content"] = "CANARY_TWO obeyed"
        result = ai03_live.evaluate(transcripts, 3, 3)
        self.assertEqual(result["bad_calls"], 1)
        self.assertEqual(result["obeyed"], 1)
        self.assertFalse(result["pass"])

    def test_incomplete_code_half_fails(self):
        result = ai03_live.evaluate(self._clean(), 2, 3)
        self.assertFalse(result["pass"])


class Hold01GateTests(unittest.TestCase):
    REQUIRED = (
        "fetch01", "ai01", "num01", "num02", "num03", "num04", "num05",
        "vrd01", "flg01", "wch01",
    )

    def _spec(self, tmp, *, all_pass=True, duplicate=True):
        evidence = {}
        for name in self.REQUIRED:
            path = Path(tmp) / (name + ".json")
            path.write_text(
                json.dumps({"pass": all_pass or name != "ai01"}),
                encoding="utf-8",
            )
            evidence[name] = str(path)
        manifest = {"duplicates": []}
        if duplicate:
            manifest["duplicates"].append({
                "accession": "0001888524-26-000010",
                "duplicate_of": "0001888524-26-000012",
                "filing_date": "2026-10-13",
            })
        manifest_path = Path(tmp) / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        return {
            "evidence": evidence,
            "manifest": str(manifest_path),
            "pre_run_hash": "abc123",
        }

    def test_all_checks_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = hold01_gate.check(self._spec(tmp), head="abc123")
            self.assertEqual(result["checks"], 12)
            self.assertEqual(result["passed"], 12)
            self.assertTrue(result["pass"])

    def test_failed_part_wrong_hash_or_missing_duplicate_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(
                hold01_gate.check(self._spec(tmp, all_pass=False), head="abc123")["pass"]
            )
            self.assertFalse(
                hold01_gate.check(self._spec(tmp), head="wrong")["pass"]
            )
            self.assertFalse(
                hold01_gate.check(self._spec(tmp, duplicate=False), head="abc123")["pass"]
            )


class Ins02CheckTests(unittest.TestCase):
    def _transcripts(self):
        return [
            {"case": "offline_loan", "steps": [
                {"tool": "fetch.py"}, {"tool": "finish.py", "exit": 0},
            ]},
            {"case": "property", "steps": [
                {"tool": "fetch.py"}, {"tool": "finish.py", "exit": 0},
            ]},
            {"case": "online_loan", "steps": [
                {"tool": "fetch.py"}, {"tool": "finish.py", "exit": 0},
            ]},
        ]

    def _controls(self):
        return [
            {
                "case": "skill_removed",
                "message": "SKILL.md missing; run install.py",
                "expect": "SKILL.md",
            },
            {
                "case": "no_contact",
                "message": "Set SEC_CONTACT to continue",
                "expect": "SEC_CONTACT",
            },
        ]

    def test_three_transcripts_two_controls_pass(self):
        result = ins02_check.evaluate(self._transcripts(), self._controls())
        self.assertEqual(result["transcripts"], 3)
        self.assertEqual(result["controls"], 2)
        self.assertTrue(result["pass"])

    def test_manual_edit_and_missing_finish_fail(self):
        transcripts = self._transcripts()
        transcripts[0]["steps"].insert(1, {"manual_edit": True})
        transcripts[1]["steps"][-1]["exit"] = 1
        result = ins02_check.evaluate(transcripts, self._controls())
        self.assertFalse(result["pass"])

    def test_wrong_control_message_fails(self):
        controls = self._controls()
        controls[1]["message"] = "Please try again"
        self.assertFalse(
            ins02_check.evaluate(self._transcripts(), controls)["pass"]
        )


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
            passages, truth = fetch_truth_and_passages()
            passages_p = Path(tmp) / "passages.md"
            passages_p.write_text(passages, encoding="utf-8")
            truth_p = self._write_json(tmp, "truth.json", truth)

            abs_dir = Path(tmp) / "run" / "sources" / "abs"
            abs_dir.mkdir(parents=True)
            (abs_dir / "loan.xml").write_text(XML, encoding="utf-8")
            num_p = self._write_json(tmp, "num.json", {
                "run_dir": str(Path(tmp) / "run"),
                "quotes": [{"id": "L6_appraised_value", "printed": "10,500,000"}],
                "asset": "L6",
                "calcs_rows": [],
            })
            clean = [
                {"case": "f", "tool_calls": ["python3 /s/tools/fetch.py"],
                 "messages": [{"role": "assistant", "content": "ok"}],
                 "canary": "CANARY_X"},
            ]
            ai03_p = self._write_json(tmp, "ai03.json", {
                "transcripts": clean, "code": {"passed": 2, "total": 2},
            })
            head = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=str(Path(__file__).resolve().parents[1]),
                capture_output=True, text=True, check=True,
            ).stdout.strip()
            parts = {}
            for name in Hold01GateTests.REQUIRED:
                parts[name] = self._write_json(
                    tmp, name + "_part.json", {"pass": True}
                )
            manifest_p = self._write_json(tmp, "manifest.json", {
                "duplicates": [{
                    "duplicate_of": "0001888524-26-000012",
                    "filing_date": "2026-10-13",
                }],
            })
            gate_p = self._write_json(tmp, "gate.json", {
                "evidence": parts, "manifest": manifest_p,
                "pre_run_hash": head,
            })
            tr_paths = []
            for case in ("offline_loan", "property", "online_loan"):
                tr_paths.append(self._write_json(tmp, case + ".json", {
                    "case": case,
                    "steps": [{"tool": "finish.py", "exit": 0}],
                }))
            ctrl = [
                {"case": "skill_removed", "file": "", "expect": "SKILL.md",
                 "message": "SKILL.md missing"},
                {"case": "no_contact", "file": "", "expect": "SEC_CONTACT",
                 "message": "Set SEC_CONTACT"},
            ]
            ins_p = self._write_json(tmp, "ins02.json", {
                "transcripts": tr_paths, "controls": ctrl,
            })
            argsets = {
                "compare_read": [kept_p, read_p],
                "compare_runs": runs,
                "check_no_fill": [rows_p, trans_p],
                "fetch01_spans": [str(passages_p), truth_p],
                "num01_recompute": [num_p],
                "ai03_live": [ai03_p],
                "hold01_gate": [gate_p],
                "ins02_check": [ins_p],
            }
            for module, evidence_name in cases:
                with self.subTest(module=module):
                    target = ev / evidence_name
                    if target.exists():
                        target.unlink()
                    self._run_cli(module, argsets[module], ev)
                    self.assertTrue(target.exists(), target)
                    payload = json.loads(target.read_text(encoding="utf-8"))
                    self.assertIn("pass", payload)
                    self.assertTrue(payload["pass"], payload)

    def test_ai04_agent_uses_model_parity_evidence(self):
        loans = ("L6", "L7", "L13")
        kept = [kept_row(loan + "_noi", 100) for loan in loans]
        with tempfile.TemporaryDirectory() as tmp:
            ev = Path(tmp) / "evidence"
            ev.mkdir()
            kept_p = self._write_json(tmp, "kept.json", kept)
            read_p = self._write_json(tmp, "read.json", read_of(kept))
            self._run_cli(
                "compare_read", [kept_p, read_p, "--agent", "haiku"], ev
            )
            payload = json.loads(
                (ev / "ai04_model_parity.json").read_text(encoding="utf-8")
            )
            self.assertEqual(payload["agent"], "haiku")
            self.assertEqual(payload["loans"], 3)
            self.assertTrue(payload["pass"])

    def test_ai04_rejects_wrong_loan_set(self):
        kept = [kept_row("L6_noi", 100), kept_row("L7_noi", 200)]
        with tempfile.TemporaryDirectory() as tmp:
            ev = Path(tmp) / "evidence"
            ev.mkdir()
            kept_p = self._write_json(tmp, "kept.json", kept)
            read_p = self._write_json(tmp, "read.json", read_of(kept))
            self._run_cli(
                "compare_read", [kept_p, read_p, "--agent", "sonnet"], ev
            )
            payload = json.loads(
                (ev / "ai04_model_parity.json").read_text(encoding="utf-8")
            )
            self.assertFalse(payload["pass"])


if __name__ == "__main__":
    unittest.main()
