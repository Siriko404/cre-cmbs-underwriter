"""Tests that finish.py fails cleanly with 'data.csv missing' when CHECK round 1 sets rows aside."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from crecredit import finish_steps
from crecredit.errors import StepFailed


class FinishMissingDataCsvTests(unittest.TestCase):
    def test_missing_data_csv_raises_step_failed_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            wd = Path(td)
            run_dir = wd / "run"
            (run_dir / "sources").mkdir(parents=True)
            (run_dir / "request.json").write_text(
                json.dumps({"mode": "loan", "cik": "9999901", "asset": "11", "as_of": "2026-11-26"}),
                encoding="utf-8",
            )
            (run_dir / "sources" / "manifest.json").write_text(
                json.dumps({"files": [], "fallbacks": [], "duplicates": []}),
                encoding="utf-8",
            )
            (run_dir / "checked.json").write_text(
                json.dumps({"round": 1, "kept": [], "set_aside": [{"id": "L11_whole_cutoff_balance", "reason": "quote differs from line"}]}),
                encoding="utf-8",
            )
            old = os.environ.get("CRE_CREDIT_WORKDIR")
            os.environ["CRE_CREDIT_WORKDIR"] = str(wd)
            try:
                with self.assertRaises(StepFailed) as caught:
                    finish_steps.run()
                self.assertEqual(caught.exception.reason, "data.csv missing")
            finally:
                if old is None:
                    os.environ.pop("CRE_CREDIT_WORKDIR", None)
                else:
                    os.environ["CRE_CREDIT_WORKDIR"] = old


if __name__ == "__main__":
    unittest.main()
