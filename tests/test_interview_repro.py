"""INT-01: scripted property answers are byte-reproducible."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.e2e_cache import INT01_CASES, REPO, digests, make_cache, run_pipeline
from tests.evidence import write_evidence


class InterviewReproTests(unittest.TestCase):
    results: dict[str, bool] = {}

    @classmethod
    def tearDownClass(cls) -> None:
        write_evidence("int01_interview_repro", {
            "cases": list(INT01_CASES),
            "cases_checked": len(cls.results),
            "all_pass": bool(cls.results) and all(cls.results.values()),
        })

    def test_three_cases_twice_byte_identical(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cache = make_cache(tmp / "cache")
            for case in INT01_CASES:
                answers = cache / "properties" / "int01" / (case + ".json")
                self.assertTrue(answers.is_file(), case)
                pair = []
                first_run = None
                for index in (1, 2):
                    workdir = tmp / case / ("run" + str(index))
                    run = run_pipeline(
                        REPO, cache, "property", answers=answers, workdir=workdir
                    )
                    if index == 1:
                        first_run = run
                    pair.append(digests(run))
                self.assertEqual(pair[0], pair[1], case)
                text = (first_run / "handoff.md").read_text(encoding="utf-8")
                self.assertTrue(
                    "CMHC data not attached" in text
                    or "no market data attached" in text,
                    case,
                )
                type(self).results[case] = True

    def test_rent_plus_one_control_differs(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cache = make_cache(tmp / "cache")
            case = INT01_CASES[0]
            source = cache / "properties" / "int01" / (case + ".json")
            payload = json.loads(source.read_text(encoding="utf-8"))
            answers = payload.get("answers", payload)
            answers["annual_gross_rent"] += 1
            changed = tmp / "changed.json"
            changed.write_text(
                json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            base = run_pipeline(
                REPO, cache, "property", answers=source,
                workdir=tmp / "base",
            )
            control = run_pipeline(
                REPO, cache, "property", answers=changed,
                workdir=tmp / "control",
            )
            self.assertNotEqual(
                digests(base)["calcs.csv"], digests(control)["calcs.csv"]
            )
            type(self).results["rent_control"] = True


if __name__ == "__main__":
    unittest.main()
