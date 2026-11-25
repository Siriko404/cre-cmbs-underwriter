"""NUM-03/NUM-04 e2e: handoff audit and user-stated separation on real outputs."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from crecredit import cmhc, handoff, render_market

from tests.e2e_cache import INT01_CASES, MODES, REPO, make_cache, read_csv, run_pipeline
from tests.evidence import write_evidence


class HandoffAuditE2ETests(unittest.TestCase):
    results: dict[str, bool] = {}

    @classmethod
    def tearDownClass(cls) -> None:
        write_evidence("num03_handoff_audit", {
            "cases": list(MODES),
            "cases_checked": sum(
                1 for key in cls.results if key in MODES
            ),
            "all_pass": all(
                cls.results.get(mode, False) for mode in MODES
            ),
        })
        write_evidence("num04_user_label", {
            "cases": [INT01_CASES[0]],
            "cases_checked": 1 if cls.results.get("user_labels") else 0,
            "all_pass": bool(cls.results.get("user_labels")),
        })

    def _outputs(self, tmp: Path, cache: Path, mode: str) -> Path:
        answers = (
            cache / "properties" / "int01" / (INT01_CASES[0] + ".json")
            if mode == "property" else None
        )
        return run_pipeline(
            REPO, cache, mode, answers=answers, workdir=tmp / mode
        )

    def _register_market_labels(self, run: Path) -> None:
        books = sorted((run / "sources" / "cmhc").glob("*.xlsx"))
        if not books:
            return
        labels = list(dict.fromkeys(
            cell["row_label"] for cell in cmhc.cells(books[0], run)
        ))
        render_market._register_labels(labels)

    def test_every_mode_audits_clean(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cache = make_cache(tmp / "cache")
            for mode in MODES:
                run = self._outputs(tmp, cache, mode)
                data_rows = read_csv(run / "data.csv")
                calcs_rows = read_csv(run / "calcs.csv")
                page = (run / "handoff.md").read_text(encoding="utf-8")
                if mode == "market":
                    self._register_market_labels(run)
                self.assertEqual(
                    handoff.audit(page, data_rows, calcs_rows), [], mode
                )
                for row in data_rows:
                    self.assertTrue(row["class"], (mode, row["id"]))
                    self.assertTrue(row["source"], (mode, row["id"]))
                type(self).results[mode] = True

    def test_property_user_figures_carry_user_stated(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cache = make_cache(tmp / "cache")
            answers = cache / "properties" / "int01" / (INT01_CASES[0] + ".json")
            run = run_pipeline(
                REPO, cache, "property", answers=answers,
                workdir=tmp / "property",
            )
            data_rows = read_csv(run / "data.csv")
            page = (run / "handoff.md").read_text(encoding="utf-8")
            user_rows = [
                row for row in data_rows
                if row["class"] == "user" and row["value"]
            ]
            self.assertTrue(user_rows)
            found = 0
            for row in user_rows:
                tag = "[" + row["id"] + "]"
                for line in page.splitlines():
                    if tag not in line:
                        continue
                    found += 1
                    self.assertIn("(user-stated)", line, (row["id"], line))
                    self.assertNotIn("[cited]", line, (row["id"], line))
            self.assertGreater(found, 0)
            self.assertEqual(
                handoff.audit(page, data_rows, read_csv(run / "calcs.csv")), []
            )
            type(self).results["user_labels"] = True

    def test_cited_label_control_fails(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cache = make_cache(tmp / "cache")
            answers = cache / "properties" / "int01" / (INT01_CASES[0] + ".json")
            source = run_pipeline(
                REPO, cache, "property", answers=answers,
                workdir=tmp / "source",
            )
            target = tmp / "control"
            target.mkdir()
            for name in ("data.csv", "calcs.csv"):
                shutil.copyfile(source / name, target / name)
            page = (source / "handoff.md").read_text(encoding="utf-8")
            user_ids = {
                "[" + row["id"] + "]"
                for row in read_csv(target / "data.csv")
                if row["class"] == "user" and row["value"]
            }
            lines = page.splitlines()
            changed = False
            for index, line in enumerate(lines):
                if "(user-stated)" in line and any(tag in line for tag in user_ids):
                    lines[index] = line.replace("(user-stated)", "[cited]", 1)
                    changed = True
                    break
            self.assertTrue(changed)
            page = "\n".join(lines) + "\n"
            (target / "handoff.md").write_text(page, encoding="utf-8")
            problems = handoff.audit(
                page, read_csv(target / "data.csv"), read_csv(target / "calcs.csv")
            )
            self.assertTrue(
                any("printed as [cited]" in item for item in problems), problems
            )


if __name__ == "__main__":
    unittest.main()
