"""Errors, FAILED.md template and wrapper exit codes."""

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from crecredit import errors, failclosed


class ErrorsTests(unittest.TestCase):
    def test_unknown_code_is_step_failed_check(self):
        exc = errors.UnknownCode("propertyTypeCode", "ZZZ")
        self.assertIsInstance(exc, errors.StepFailed)
        self.assertEqual(exc.step, "check")
        self.assertIsInstance(exc, Exception)


class FailClosedTests(unittest.TestCase):
    def test_fail_writes_template_and_deletes_outputs(self):
        with TemporaryDirectory() as tmp:
            run = Path(tmp)
            for name in failclosed.OUTPUTS:
                (run / name).write_text("stale", encoding="utf-8")
            failclosed.fail(
                run, "finish", "audit mismatch",
                now=datetime(2026, 11, 24, tzinfo=timezone.utc),
            )
            self.assertEqual(
                (run / "FAILED.md").read_text(encoding="utf-8"),
                "# FAILED\n- step: finish\n- reason: audit mismatch\n"
                "- utc_time: 2026-11-24T00:00:00Z\n",
            )
            for name in failclosed.OUTPUTS:
                self.assertFalse((run / name).exists(), name)

    def test_wrapper_exit_codes(self):
        with TemporaryDirectory() as tmp:
            run = Path(tmp)
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = failclosed.main_wrapper("finish", lambda: None, run)
            self.assertEqual(code, 0)
            self.assertFalse((run / "FAILED.md").exists())

        with TemporaryDirectory() as tmp:
            run = Path(tmp)

            def stop():
                raise errors.UserStop("Give the trust's SEC name or CIK")

            buf = io.StringIO()
            with redirect_stdout(buf):
                code = failclosed.main_wrapper("finish", stop, run)
            self.assertEqual(code, 2)
            self.assertIn("Give the trust's SEC name or CIK", buf.getvalue())
            self.assertFalse((run / "FAILED.md").exists())

        for exc, reason, step in [
            (errors.StepFailed("check", "bad code"), "bad code", "check"),
            (ValueError("boom"), "boom", "finish"),
        ]:
            with TemporaryDirectory() as tmp:
                run = Path(tmp)

                def raise_it(error=exc):
                    raise error

                err = io.StringIO()
                with redirect_stderr(err):
                    code = failclosed.main_wrapper("finish", raise_it, run)
                self.assertEqual(code, 1)
                self.assertIn("FAILED: " + reason, err.getvalue())
                failed = (run / "FAILED.md").read_text(encoding="utf-8")
                self.assertIn("- step: " + step + "\n", failed)
                self.assertIn("- reason: " + reason + "\n", failed)

    def test_wrapper_streams(self):
        with TemporaryDirectory() as tmp:
            run = Path(tmp)

            def stop():
                raise errors.UserStop("Give the trust's SEC name or CIK")

            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = failclosed.main_wrapper("fetch", stop, run)
            self.assertEqual(code, 2)
            self.assertIn("Give the trust's SEC name or CIK", out.getvalue())
            self.assertEqual(err.getvalue(), "")

            reason = "network error from data.sec.gov after 3 retries: URLError"

            def fail_it():
                raise errors.StepFailed("fetch", reason)

            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = failclosed.main_wrapper("fetch", fail_it, run)
            self.assertEqual(code, 1)
            self.assertEqual(out.getvalue(), "")
            self.assertEqual(err.getvalue(), "FAILED: " + reason + "\n")


if __name__ == "__main__":
    unittest.main()
