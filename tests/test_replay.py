"""Tests for CRECREDIT_HTTP_REPLAY transport and FETCH replay edge cases."""

from __future__ import annotations

import hashlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from crecredit import fetch_steps, sec_http
from crecredit.errors import StepFailed
from tests.helpers import repo_root

REPO = repo_root()


def _write_replay(root: Path, entries: dict[str, list[tuple[int, str, bytes]]]) -> Path:
    bodies = root / "bodies"
    bodies.mkdir(parents=True, exist_ok=True)
    index = {}
    for url, responses in entries.items():
        items = []
        for status, content_type, data in responses:
            digest = hashlib.sha256(data).hexdigest()
            (bodies / digest).write_bytes(data)
            items.append({
                "status": status,
                "content_type": content_type,
                "body": "bodies/" + digest,
                "bytes": len(data),
                "recorded_utc": "2026-11-26T02:00:00Z",
            })
        index[url] = items
    (root / "index.json").write_text(json.dumps(index, indent=2), encoding="utf-8")
    return root


class ReplayTransportTests(unittest.TestCase):
    def test_replay_serves_in_order_and_repeats_last_including_504_retry(self):
        url = "https://data.sec.gov/submissions/CIK0009999901.json"
        payload = b'{"name":"Example Trust 2099-X1","filings":{"recent":{}}}'
        with tempfile.TemporaryDirectory() as td:
            rdir = _write_replay(Path(td), {
                url: [
                    (504, "text/html", b"<html>504 Gateway Timeout</html>"),
                    (200, "application/json", payload),
                ]
            })
            client = sec_http.Client(
                "Replay <replay@local>",
                min_interval=0.0,
                sleep=lambda _: None,
                opener=sec_http.replay_opener(rdir),
            )
            # First get() hits 504, retries, and receives 200 payload.
            self.assertEqual(client.get(url), payload)
            # Subsequent get() repeats the last recorded response (200).
            self.assertEqual(client.get(url), payload)

    def test_unrecorded_url_fails_fetch_exit1_with_exact_reason(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            rdir = _write_replay(tmp / "rec", {})
            wd = tmp / "cre-credit"
            env = dict(os.environ)
            env[sec_http.REPLAY_ENV] = str(rdir)
            env["CRE_CREDIT_WORKDIR"] = str(wd)
            env.pop("SEC_CONTACT", None)
            proc = subprocess.run(
                [sys.executable, "tools/fetch.py", "loan", "9999901", "13", "--as-of", "2026-11-26"],
                cwd=str(REPO),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 1)
            expected = "no recording for https://data.sec.gov/submissions/CIK0009999901.json"
            self.assertIn(expected, proc.stderr)
            failed_md = (wd / "run" / "FAILED.md").read_text(encoding="utf-8")
            self.assertIn(expected, failed_md)

    def test_replay_never_opens_network_and_non_json_fails_cleanly(self):
        url = "https://www.sec.gov/Archives/edgar/data/9999902/000999990299000001/index.json"
        html_body = b"<!DOCTYPE HTML><html><body>Not JSON</body></html>"
        with tempfile.TemporaryDirectory() as td:
            rdir = _write_replay(Path(td), {url: [(200, "text/html", html_body)]})
            old_env = os.environ.get(sec_http.REPLAY_ENV)
            old_socket = socket.socket

            def _no_network(*_args, **_kwargs):
                raise AssertionError("network socket opened during replay")

            os.environ[sec_http.REPLAY_ENV] = str(rdir)
            socket.socket = _no_network
            try:
                client = sec_http.client_from_env(None)
                raw = client.get(url)
                with self.assertRaises(StepFailed) as caught:
                    fetch_steps._as_json(raw, url)
                self.assertEqual(
                    caught.exception.reason,
                    "SEC returned non-JSON for {0}".format(url),
                )
            finally:
                socket.socket = old_socket
                if old_env is None:
                    os.environ.pop(sec_http.REPLAY_ENV, None)
                else:
                    os.environ[sec_http.REPLAY_ENV] = old_env


if __name__ == "__main__":
    unittest.main()
