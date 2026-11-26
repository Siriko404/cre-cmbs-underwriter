"""C-T2: FINISH parse count on 50-property loan, watch CHECK parse count, and lines.txt single-read."""

import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from crecredit import check_steps, cite, fetch_steps, finish_steps
from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
)


class FinishAndTextParseCountTests(unittest.TestCase):
    def test_finish_does_not_reparse_xml_on_50_property_loan(self):
        props50 = []
        for i in range(1, 51):
            p = base_prop_fields(i)
            p["mostRecentDebtServiceCoverageCode"] = "W" if i == 1 else None
            p["mostRecentNetOperatingIncomeAmount"] = "2500000" if i == 1 else "50000"
            p["mostRecentDebtServiceAmount"] = "1500000" if i == 1 else "30000"
            props50.append(p)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(root, "8880005", "Synthetic Trust 2026-S5", [("10", base_loan_fields(), props50)])
            wdir = root / "workdir"
            wdir.mkdir()
            env_patch = {"CRE_CREDIT_CACHE": str(cdir), "CRE_CREDIT_WORKDIR": str(wdir)}
            with mock.patch.dict(os.environ, env_patch):
                fetch_steps.run(["loan", "8880005", "10", "--offline"])
                (wdir / "run" / "rows.json").write_text(json.dumps({"rows": []}), encoding="utf-8")
                check_steps.run()
                real_parse = ET.parse
                calls = 0

                def counting_parse(*args, **kwargs):
                    nonlocal calls
                    calls += 1
                    return real_parse(*args, **kwargs)

                with mock.patch.object(ET, "parse", side_effect=counting_parse):
                    finish_steps.run()
                self.assertEqual(calls, 0, f"Expected 0 ET.parse calls in FINISH, got {calls}")

    def test_check_text_reads_lines_txt_once_for_many_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            pdir = run_dir / "sources" / "prospectus"
            pdir.mkdir(parents=True)
            lines_file = pdir / "lines.txt"
            lines_file.write_text("\n".join(f"Line {i} sponsor Alpha {i}" for i in range(1, 25)) + "\n", encoding="utf-8")
            rows = [
                {
                    "id": f"L1_row_{i}", "kind": "text",
                    "file": "sources/prospectus/lines.txt",
                    "lines_ref": i, "quote": f"Line {i} sponsor Alpha {i}",
                    "printed": None, "scale": 1, "value": None,
                }
                for i in range(1, 21)
            ]
            real_read = Path.read_text
            reads = 0

            def counting_read(self_path, *args, **kwargs):
                nonlocal reads
                if self_path.resolve() == lines_file.resolve():
                    reads += 1
                return real_read(self_path, *args, **kwargs)

            with mock.patch.object(Path, "read_text", counting_read):
                kept, rejected = cite.check_rows(rows, run_dir)
            self.assertEqual(len(kept), 20)
            self.assertEqual(rejected, [])
            self.assertEqual(reads, 1, f"Expected 1 read of lines.txt, got {reads}")

    def test_watch_check_parses_each_xml_once_across_multiple_loans(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(
                root, "8880005", "Synthetic Trust 2026-S5",
                [
                    ("10", base_loan_fields(), [base_prop_fields(1)]),
                    ("11", base_loan_fields(), [base_prop_fields(2)]),
                ],
            )
            wdir = root / "workdir_w"
            wdir.mkdir()
            env_patch = {"CRE_CREDIT_CACHE": str(cdir), "CRE_CREDIT_WORKDIR": str(wdir)}
            with mock.patch.dict(os.environ, env_patch):
                fetch_steps.run(["watch", "8880005", "--loans", "10,11", "--offline"])
                real_parse = ET.parse
                calls = 0

                def counting_parse(*args, **kwargs):
                    nonlocal calls
                    calls += 1
                    return real_parse(*args, **kwargs)

                with mock.patch.object(ET, "parse", side_effect=counting_parse):
                    check_steps.run()
                self.assertLessEqual(calls, 3, f"Expected <= 3 ET.parse calls for 3 XML files, got {calls}")


if __name__ == "__main__":
    unittest.main()
