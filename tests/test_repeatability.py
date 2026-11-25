"""REP-01: end-to-end determinism across two clean repo copies."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.e2e_cache import (
    INT01_CASES,
    MODES,
    clone_repo,
    digests,
    make_cache,
    perturb_xml,
    run_pipeline,
    snapshot_tree,
)
from tests.evidence import write_evidence


class RepeatabilityTests(unittest.TestCase):
    results: dict[str, bool] = {}

    @classmethod
    def tearDownClass(cls) -> None:
        write_evidence("rep01_determinism", {
            "cases": sorted(cls.results),
            "cases_checked": len(cls.results),
            "all_pass": bool(cls.results) and all(cls.results.values()),
        })

    def test_two_copies_byte_identical_for_all_modes(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            clones = [clone_repo(tmp / ("clone" + str(i))) for i in (1, 2)]
            caches = [make_cache(tmp / ("cache" + str(i))) for i in (1, 2)]
            for mode in MODES:
                answers = (
                    caches[0] / "properties" / "int01" / (INT01_CASES[0] + ".json")
                    if mode == "property" else None
                )
                first = run_pipeline(clones[0], caches[0], mode, answers=answers)
                second = run_pipeline(clones[1], caches[1], mode, answers=answers)
                self.assertEqual(digests(first), digests(second), mode)
            type(self).results["two_copies_all_modes"] = True

    def test_second_case_does_not_change_prior_archive(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            clone = clone_repo(tmp / "clone")
            cache = make_cache(tmp / "cache")
            answers = cache / "properties" / "int01" / (INT01_CASES[0] + ".json")
            for mode in MODES:
                run_pipeline(
                    clone, cache, mode,
                    answers=answers if mode == "property" else None,
                )
            archive = clone / "cre-credit" / "runs"
            before = snapshot_tree(archive)
            self.assertTrue(before)
            run_pipeline(clone, cache, "property", answers=answers)
            after = snapshot_tree(archive)
            unchanged = {key: value for key, value in after.items() if key in before}
            self.assertEqual(unchanged, before)
            type(self).results["archive_immutable"] = True

    def test_one_xml_digit_control_differs(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            clones = [clone_repo(tmp / ("clone" + str(i))) for i in (1, 2)]
            caches = [make_cache(tmp / ("cache" + str(i))) for i in (1, 2)]
            perturb_xml(caches[1])
            first = run_pipeline(clones[0], caches[0], "loan")
            second = run_pipeline(clones[1], caches[1], "loan")
            first_digests = digests(first)
            second_digests = digests(second)
            self.assertNotEqual(
                first_digests["data.csv"], second_digests["data.csv"]
            )
            type(self).results["xml_digit_control"] = True


if __name__ == "__main__":
    unittest.main()
