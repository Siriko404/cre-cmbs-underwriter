"""RD-6: end-to-end loan-mode tests for real-loan edge cases in spec sections 4 & 5."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from crecredit import handoff
from tests.fixtures.synthetic.make_synthetic_loan import (
    REPO,
    base_loan_fields,
    base_prop_fields,
    build_cache,
    run_loan_cli,
)


def _read_calcs(wdir: Path) -> dict[str, dict]:
    with (wdir / "run" / "calcs.csv").open(newline="", encoding="utf-8") as fh:
        return {row["id"]: row for row in csv.DictReader(fh)}


def _read_data(wdir: Path) -> list[dict]:
    with (wdir / "run" / "data.csv").open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


class Rd6LoanEdgeCaseTests(unittest.TestCase):
    def test_defeased_loan_rule_line_2_no_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880601", "Synthetic Trust RD6 Defeased",
                [("21", base_loan_fields(), [base_prop_fields(DefeasedStatusCode="F")])],
                acc_prefix="0008880601",
            )
            p_fetch, p_check, p_finish, wdir = run_loan_cli(root, cdir, "8880601", "21")
            self.assertEqual(p_fetch.returncode, 0, p_fetch.stderr)
            self.assertEqual(p_check.returncode, 0, p_check.stderr)
            self.assertEqual(p_finish.returncode, 0, p_finish.stderr)
            calcs = _read_calcs(wdir)
            self.assertEqual(calcs["L21_defeased"]["note"], "defeased")
            self.assertEqual(calcs["L21_outcome"]["note"], "not graded (defeased)")
            self.assertEqual(D(calcs["L21_rule_line"]["value"]), D("2"))
            self.assertEqual(calcs["L21_label_M202610"]["note"], "not graded (defeased)")

    def test_liquidated_by_code_rule_line_1_no_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lf = base_loan_fields(liquidationPrepaymentCode="3")
            cdir = build_cache(
                root, "8880602", "Synthetic Trust RD6 Liquidated",
                [("22", lf, [base_prop_fields()])],
                acc_prefix="0008880602",
            )
            p_fetch, p_check, p_finish, wdir = run_loan_cli(root, cdir, "8880602", "22")
            self.assertEqual(p_fetch.returncode, 0, p_fetch.stderr)
            self.assertEqual(p_check.returncode, 0, p_check.stderr)
            self.assertEqual(p_finish.returncode, 0, p_finish.stderr)
            calcs = _read_calcs(wdir)
            self.assertEqual(calcs["L22_liquidated"]["note"], "liquidated")
            self.assertEqual(calcs["L22_outcome"]["note"], "not graded (liquidated)")
            self.assertEqual(D(calcs["L22_rule_line"]["value"]), D("1"))

    def test_modified_by_report_period_indicator_and_code_raises_f7(self):
        for label, overrides in (
            ("period_mod_ind", {"reportPeriodModificationIndicator": "true"}),
            ("mod_code", {"modificationCode": "1"}),
        ):
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    lf = base_loan_fields(**overrides)
                    cdir = build_cache(
                        root, "8880603", "Synthetic Trust RD6 Mod",
                        [("23", lf, [base_prop_fields()])],
                        acc_prefix="0008880603",
                    )
                    p_fetch, p_check, p_finish, wdir = run_loan_cli(root, cdir, "8880603", "23")
                    self.assertEqual(p_finish.returncode, 0, p_finish.stderr)
                    calcs = _read_calcs(wdir)
                    self.assertEqual(calcs["L23_modified"]["note"], "modified")
                    self.assertEqual(calcs["L23_F7_M202610"]["note"], "raised")
                    self.assertEqual(calcs["L23_outcome"]["note"], "watch-list")
                    self.assertEqual(D(calcs["L23_rule_line"]["value"]), D("5"))

    def test_missing_maturity_date_sets_f4_not_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lf = base_loan_fields(maturityDate=None)
            cdir = build_cache(
                root, "8880604", "Synthetic Trust RD6 NoMat",
                [("24", lf, [base_prop_fields()])],
                acc_prefix="0008880604",
            )
            p_fetch, p_check, p_finish, wdir = run_loan_cli(root, cdir, "8880604", "24")
            self.assertEqual(p_finish.returncode, 0, p_finish.stderr)
            calcs = _read_calcs(wdir)
            self.assertEqual(calcs["L24_F4_M202610"]["note"], "not reported")

    def test_split_loan_amortizing_blocks_balance_and_ltv(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lf = base_loan_fields(
                loanStructureCode="PP",
                interestOnlyIndicator="false",
                scheduledPrincipalAmount="15000",
                originalAmortizationTermNumber="360",
            )
            cdir = build_cache(
                root, "8880605", "Synthetic Trust RD6 Split",
                [("25", lf, [base_prop_fields()])],
                acc_prefix="0008880605",
            )
            p_fetch, p_check, p_finish, wdir = run_loan_cli(root, cdir, "8880605", "25")
            self.assertEqual(p_finish.returncode, 0, p_finish.stderr)
            calcs = _read_calcs(wdir)
            self.assertEqual(calcs["L25_split"]["note"], "split loan")
            self.assertEqual(calcs["L25_balance"]["value"], "")
            self.assertIn("split, amortizing or modified", calcs["L25_balance"]["note"])
            self.assertEqual(calcs["L25_ltv"]["value"], "")

    def test_multi_property_staggered_periods_and_full_summed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p0 = base_prop_fields(
                1, mostRecentDebtServiceCoverageCode="F",
                mostRecentFinancialsStartDate="2025-07-01",
                mostRecentFinancialsEndDate="2026-06-30",
            )
            p1 = base_prop_fields(
                2, mostRecentDebtServiceCoverageCode="F",
                mostRecentFinancialsStartDate="2025-01-01",
                mostRecentFinancialsEndDate="2025-12-31",
            )
            cdir = build_cache(
                root, "8880606", "Synthetic Trust RD6 Staggered",
                [("26", base_loan_fields(), [p0, p1])],
                acc_prefix="0008880606",
            )
            p_fetch, p_check, p_finish, wdir = run_loan_cli(root, cdir, "8880606", "26")
            self.assertEqual(p_finish.returncode, 0, p_finish.stderr)
            calcs = _read_calcs(wdir)
            self.assertEqual(calcs["L26_dscr"]["value"], "")
            self.assertEqual(calcs["L26_noi_basis"]["note"], "underwritten at securitization")
            self.assertEqual(calcs["L26_outcome"]["note"], "not completed (data missing)")

    def test_asset_numbers_with_dots_and_letters_full_pipeline(self):
        for xml_asset, cli_asset in (("14A", "L14A"), ("12.3", "12.3"), ("16-02B", "16-02B")):
            with self.subTest(xml_asset=xml_asset, cli_asset=cli_asset):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    cdir = build_cache(
                        root, "8880607", "Synthetic Trust RD6 AssetIds",
                        [(xml_asset, base_loan_fields(), [base_prop_fields()])],
                        acc_prefix="0008880607",
                    )
                    p_fetch, p_check, p_finish, wdir = run_loan_cli(root, cdir, "8880607", cli_asset)
                    self.assertEqual(p_fetch.returncode, 0, p_fetch.stderr)
                    self.assertEqual(p_check.returncode, 0, p_check.stderr)
                    self.assertEqual(p_finish.returncode, 0, p_finish.stderr)
                    calcs = _read_calcs(wdir)
                    prefix = "L" + xml_asset
                    self.assertIn(f"{prefix}_dscr", calcs)
                    self.assertNotEqual(calcs[f"{prefix}_dscr"]["value"], "")
                    data_rows = _read_data(wdir)
                    with (wdir / "run" / "calcs.csv").open(newline="", encoding="utf-8") as fh:
                        calcs_list = list(csv.DictReader(fh))
                    page = (wdir / "run" / "handoff.md").read_text(encoding="utf-8")
                    self.assertEqual(handoff.audit(page, data_rows, calcs_list), [])


if __name__ == "__main__":
    unittest.main()
