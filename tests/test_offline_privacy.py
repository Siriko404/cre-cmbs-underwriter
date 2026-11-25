"""INS-03: offline network-blocked run, canary contact privacy, and placeholder refusal."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from crecredit import check_steps, contact, fetch_steps, finish_steps, sec_http
from tests.evidence import write_evidence
from tests.helpers import repo_root

EVIDENCE_NAME = "ins03_offline_privacy"
CANARY = "Canary User <canary@example.org>"
CANARY_PARTS = ("Canary User", "canary@example.org")


def _record(**fields):
    target = Path(__file__).resolve().parents[1] / "evidence" / (EVIDENCE_NAME + ".json")
    payload = json.loads(target.read_text(encoding="utf-8")) if target.is_file() else {}
    payload.update(fields)
    write_evidence(EVIDENCE_NAME, payload)


class _FakeResp:
    def __init__(self, body: bytes):
        self._buf = io.BytesIO(body)

    def read(self) -> bytes:
        return self._buf.read()

    def close(self) -> None:
        self._buf.close()


class OfflinePrivacyTests(unittest.TestCase):
    def test_offline_with_sockets_blocked(self):
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            site_dir = tmp_path / "block_net"
            site_dir.mkdir()
            (site_dir / "sitecustomize.py").write_text(
                "import socket\n"
                "def _blocked(*args, **kwargs):\n"
                "    raise RuntimeError('network blocked by INS-03 test')\n"
                "socket.socket.connect = _blocked\n"
                "socket.create_connection = _blocked\n",
                encoding="utf-8",
            )
            workdir = tmp_path / "cre-credit"
            env = dict(os.environ)
            env["PYTHONPATH"] = str(site_dir) + os.pathsep + env.get("PYTHONPATH", "")
            env["CRE_CREDIT_WORKDIR"] = str(workdir)
            env.pop("SEC_CONTACT", None)
            env.pop("CRE_CREDIT_CACHE", None)

            root = repo_root()
            for cmd in (
                [sys.executable, str(root / "tools" / "fetch.py"), "property", "--answers", str(root / "cache" / "property" / "usd_office.json"), "--offline"],
                [sys.executable, str(root / "tools" / "check.py")],
                [sys.executable, str(root / "tools" / "finish.py")],
            ):
                proc = subprocess.run(cmd, cwd=str(root), env=env, capture_output=True, text=True)
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue((workdir / "run" / "handoff.md").is_file())
        _record(offline_sockets_blocked_pass=True)

    def test_canary_contact_never_leaks(self):
        fixture_dir = repo_root() / "tests" / "fixtures" / "cache_mini" / "trusts" / "9999999"
        xml1 = (fixture_dir / "0009999999-26-000001.xml").read_bytes()
        xml2 = (fixture_dir / "0009999999-26-000002.xml").read_bytes()
        xml3 = (fixture_dir / "0009999999-26-000003.xml").read_bytes()
        html_bytes = (fixture_dir / "mini_424b2.html").read_bytes()

        submissions = {
            "cik": "0009999999",
            "name": "Mini Test CMBS Trust 2026-T1",
            "filings": {
                "recent": {
                    "accessionNumber": [
                        "0009999999-26-000003",
                        "0009999999-26-000002",
                        "0009999999-26-000001",
                        "0009999999-22-000010",
                    ],
                    "filingDate": [
                        "2026-10-15",
                        "2026-09-15",
                        "2026-08-15",
                        "2022-06-01",
                    ],
                    "form": ["ABS-EE", "ABS-EE", "ABS-EE", "424B2"],
                    "primaryDocument": ["", "", "", "mini_424b2.html"],
                },
                "files": [],
            },
        }
        index_json_1 = {"directory": {"item": [{"name": "ex102.xml"}]}}
        index_json_2 = {"directory": {"item": [{"name": "ex102.xml"}]}}
        index_json_3 = {"directory": {"item": [{"name": "ex102.xml"}]}}

        seen_ua: list[str] = []

        def mock_opener(req, timeout=30):
            seen_ua.append(req.get_header("User-agent") or "")
            url = req.full_url
            if url.endswith("/CIK0009999999.json"):
                return _FakeResp(json.dumps(submissions).encode("utf-8"))
            if "000999999926000001/" in url and url.endswith("index.json"):
                return _FakeResp(json.dumps(index_json_1).encode("utf-8"))
            if "000999999926000002/" in url and url.endswith("index.json"):
                return _FakeResp(json.dumps(index_json_2).encode("utf-8"))
            if "000999999926000003/" in url and url.endswith("index.json"):
                return _FakeResp(json.dumps(index_json_3).encode("utf-8"))
            if "000999999926000001/ex102.xml" in url:
                return _FakeResp(xml1)
            if "000999999926000002/ex102.xml" in url:
                return _FakeResp(xml2)
            if "000999999926000003/ex102.xml" in url:
                return _FakeResp(xml3)
            if url.endswith("-index-headers.html"):
                return _FakeResp(b"")
            if "000999999922000010/" in url and url.endswith("index.json"):
                return _FakeResp(json.dumps({"directory": {"item": [{"name": "mini_424b2.html"}]}}).encode("utf-8"))
            if "000999999922000010/mini_424b2.html" in url:
                return _FakeResp(html_bytes)
            raise AssertionError(f"Unexpected URL in mock opener: {url}")

        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            workdir = tmp_path / "cre-credit"
            old_wd = os.environ.get("CRE_CREDIT_WORKDIR")
            old_sc = os.environ.get("SEC_CONTACT")
            os.environ["CRE_CREDIT_WORKDIR"] = str(workdir)
            os.environ["SEC_CONTACT"] = CANARY
            try:
                resolved = contact.resolve()
                self.assertEqual(resolved, CANARY)
                client = sec_http.Client(resolved, min_interval=0.0, opener=mock_opener)

                out_buf, err_buf = io.StringIO(), io.StringIO()
                with redirect_stdout(out_buf), redirect_stderr(err_buf):
                    fetch_steps.run(
                        ["loan", "Mini=9999999", "6", "--as-of", "2026-10-20"],
                        client=client,
                    )
                    (workdir / "run" / "rows.json").write_text(
                        json.dumps({"mode": "loan", "asset": "6", "rows": []}),
                        encoding="utf-8",
                    )
                    check_steps.run()
                    finish_steps.run()
            finally:
                if old_wd is None:
                    os.environ.pop("CRE_CREDIT_WORKDIR", None)
                else:
                    os.environ["CRE_CREDIT_WORKDIR"] = old_wd
                if old_sc is None:
                    os.environ.pop("SEC_CONTACT", None)
                else:
                    os.environ["SEC_CONTACT"] = old_sc

            self.assertTrue(len(seen_ua) > 0)
            self.assertTrue(all(ua == CANARY for ua in seen_ua))

            # Also check installer --contact + --check output
            env = dict(os.environ)
            env["HOME"] = str(tmp_path / "home")
            env["SEC_CONTACT"] = CANARY
            env["CRE_CREDIT_IN_INSTALL_CHECK"] = "1"
            p_inst = subprocess.run(
                [sys.executable, str(repo_root() / "install.py"), "--contact", CANARY, "--check"],
                cwd=str(repo_root()),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(p_inst.returncode, 0, p_inst.stdout + p_inst.stderr)

            texts_to_scan = [
                out_buf.getvalue(),
                err_buf.getvalue(),
                p_inst.stdout,
                p_inst.stderr,
            ]
            for file_path in (workdir / "run").rglob("*"):
                if file_path.is_file():
                    texts_to_scan.append(file_path.read_text(encoding="utf-8", errors="replace"))

            leaks = 0
            for blob in texts_to_scan:
                for part in CANARY_PARTS:
                    if part in blob:
                        leaks += 1
            self.assertEqual(leaks, 0)
        _record(canary_leaks=0)

    def test_placeholder_contact_refused_exit2(self):
        with TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env["HOME"] = tmp
            env.pop("SEC_CONTACT", None)
            proc = subprocess.run(
                [sys.executable, str(repo_root() / "install.py"), "--contact", "Your Name <you@example.com>"],
                cwd=str(repo_root()),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn("SEC EDGAR requires a contact header", proc.stdout)
        _record(placeholder_exit_code=2, pass_all=True)


if __name__ == "__main__":
    unittest.main()
