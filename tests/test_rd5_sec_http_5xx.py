"""RD-5: SEC HTTP 504 / 5xx retries, exponential back-off, recovery, and rate-limit compliance."""

from __future__ import annotations

import unittest
import urllib.error

from crecredit import errors, sec_http


class _OkResp:
    def __init__(self, body: bytes = b"ok"):
        self._body = body

    def read(self) -> bytes:
        return self._body

    def close(self) -> None:
        pass


class Rd5SecHttp5xxTests(unittest.TestCase):
    def test_504_retries_three_times_with_exponential_backoff_then_fails(self):
        attempts = []
        sleeps = []

        def opener(req, timeout=None):
            attempts.append(req.full_url)
            raise urllib.error.HTTPError(
                req.full_url, 504, "Gateway Timeout", {}, None
            )

        client = sec_http.Client(
            "Synthetic Analyst <analyst@synthetic.invalid>",
            min_interval=0.5,
            sleep=sleeps.append,
            clock=lambda: 0.0,
            opener=opener,
        )
        with self.assertRaises(errors.StepFailed) as ctx:
            client.get("https://data.sec.gov/submissions/CIK0008880501.json")
        self.assertEqual(len(attempts), 4)
        self.assertEqual(sleeps, [1, 2, 4])
        self.assertEqual(ctx.exception.step, "fetch")
        self.assertEqual(
            ctx.exception.reason,
            "HTTP 504 from data.sec.gov after 3 retries",
        )

    def test_504_transient_recovers_on_retry(self):
        calls = [0]
        sleeps = []

        def opener(req, timeout=None):
            calls[0] += 1
            if calls[0] <= 2:
                raise urllib.error.HTTPError(
                    req.full_url, 504, "Gateway Timeout", {}, None
                )
            return _OkResp(b'{"ok":true}')

        client = sec_http.Client(
            "Synthetic Analyst <analyst@synthetic.invalid>",
            min_interval=0.5,
            sleep=sleeps.append,
            clock=lambda: 0.0,
            opener=opener,
        )
        data = client.get("https://www.sec.gov/Archives/edgar/data/8880501/ex.xml")
        self.assertEqual(data, b'{"ok":true}')
        self.assertEqual(calls[0], 3)
        self.assertEqual(sleeps, [1, 2])

    def test_5xx_retries_and_consecutive_requests_respect_rate_limit(self):
        now = [0.0]
        sends = []

        def clock():
            return now[0]

        def fake_sleep(delay):
            now[0] += delay

        def opener(req, timeout=None):
            sends.append(clock())
            if len(sends) == 2:
                raise urllib.error.HTTPError(
                    req.full_url, 503, "Service Unavailable", {}, None
                )
            return _OkResp(b"ok")

        client = sec_http.Client(
            "Synthetic Analyst <analyst@synthetic.invalid>",
            min_interval=0.5,
            sleep=fake_sleep,
            clock=clock,
            opener=opener,
        )
        for idx in range(5):
            client.get(f"https://data.sec.gov/item/{idx}")
        diffs = [b - a for a, b in zip(sends, sends[1:])]
        self.assertTrue(diffs)
        # Every consecutive request is >= 0.5s apart (<= 2 req/s, well under 10 req/s ceiling)
        self.assertGreaterEqual(min(diffs), 0.5)


if __name__ == "__main__":
    unittest.main()
