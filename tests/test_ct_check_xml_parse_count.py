"""C-T: CHECK parses each ABS-EE XML file at most once on a 50-property loan."""

import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from crecredit import check_steps, fetch_steps
from tests.fixtures.synthetic.make_synthetic_loan import (
    base_loan_fields,
    base_prop_fields,
    build_cache,
)


class CheckXmlParseCountTests(unittest.TestCase):
    def test_check_parses_each_xml_at_most_once_50_properties(self):
        props50 = []
        for i in range(1, 51):
            p = base_prop_fields(i)
            p["mostRecentDebtServiceCoverageCode"] = "W" if i == 1 else None
            p["mostRecentNetOperatingIncomeAmount"] = "2500000" if i == 1 else "50000"
            p["mostRecentDebtServiceAmount"] = "1500000" if i == 1 else "30000"
            props50.append(p)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = build_cache(root, "8880004", "Synthetic Trust 2026-S4", [("10", base_loan_fields(), props50)])
            wdir = root / "workdir"
            wdir.mkdir()
            env_patch = {"CRE_CREDIT_CACHE": str(cdir), "CRE_CREDIT_WORKDIR": str(wdir)}
            with mock.patch.dict(os.environ, env_patch):
                fetch_steps.run(["loan", "8880004", "10", "--offline"])
                (wdir / "run" / "rows.json").write_text(json.dumps({"rows": []}), encoding="utf-8")
                real_parse = ET.parse
                calls = 0

                def counting_parse(*args, **kwargs):
                    nonlocal calls
                    calls += 1
                    return real_parse(*args, **kwargs)

                with mock.patch.object(ET, "parse", side_effect=counting_parse):
                    check_steps.run()
                self.assertLessEqual(calls, 3, f"Expected <= 3 ET.parse calls for 3 XML files, got {calls}")
                self.assertTrue((wdir / "run" / "data.csv").is_file())


if __name__ == "__main__":
    unittest.main()
