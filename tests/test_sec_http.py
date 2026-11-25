"""SEC HTTP client: User-Agent, throttling, retries, host gating."""

import http.server
import socketserver
import threading
import time
import unittest
import urllib.error

from crecredit import contact, errors, sec_http


class _FakeResponse:
    def read(self):
        return b"ok"

    def close(self):
        pass


class _ThreadingServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class _Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append(self.headers.get("User-Agent"))
        self.server.times.append(time.monotonic())
        if getattr(self.server, "status", 200) == 429:
            self.send_response(429)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class _LocalServer:
    def __init__(self, status=200):
        self.httpd = _ThreadingServer(("127.0.0.1", 0), _Handler)
        self.httpd.status = status
        self.httpd.requests = []
        self.httpd.times = []
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return "http://127.0.0.1:{0}/".format(self.httpd.server_address[1])

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class SecHttpTests(unittest.TestCase):
    def test_user_agent_on_every_request(self):
        srv = _LocalServer()
        try:
            client = sec_http.Client(
                "Canary User <canary@example.org>",
                allowed_hosts={"127.0.0.1"},
                sec_hosts={"127.0.0.1"},
                min_interval=0.0,
            )
            for _ in range(10):
                client.get(srv.url)
            self.assertEqual(len(srv.httpd.requests), 10)
            for ua in srv.httpd.requests:
                self.assertEqual(ua, "Canary User <canary@example.org>")
        finally:
            srv.close()

    def test_spacing_at_least_half_second(self):
        moment = [0.0]
        sends = []

        def clock():
            return moment[0]

        def fake_sleep(delay):
            moment[0] += delay

        def opener(req, timeout=None):
            sends.append(clock())
            return _FakeResponse()

        client = sec_http.Client(
            "Canary User <canary@example.org>",
            min_interval=0.5,
            clock=clock,
            sleep=fake_sleep,
            opener=opener,
        )
        for _ in range(10):
            client.get("https://data.sec.gov/x")
        diffs = [b - a for a, b in zip(sends, sends[1:])]
        self.assertTrue(diffs, "no requests recorded")
        self.assertGreaterEqual(min(diffs), 0.5)
        from tests.evidence import write_evidence

        write_evidence(
            "dat03_sec_http",
            {
                "header_ok": 10,
                "min_spacing_s": float(min(diffs)),
                "retries_before_exit": 3,
            },
        )

    def test_network_errors_retried(self):
        calls = []

        def opener(req, timeout=None):
            calls.append(1)
            raise urllib.error.URLError("dns failure")

        client = sec_http.Client("x", sleep=lambda delay: None, opener=opener)
        with self.assertRaises(errors.StepFailed) as ctx:
            client.get("https://data.sec.gov/x")
        self.assertEqual(len(calls), 4)
        self.assertEqual(ctx.exception.step, "fetch")
        self.assertEqual(
            ctx.exception.reason,
            "network error from data.sec.gov after 3 retries: URLError",
        )

    def test_403_not_retried(self):
        calls = []

        def opener(req, timeout=None):
            calls.append(1)
            raise urllib.error.HTTPError(
                req.full_url, 403, "Forbidden", {}, None
            )

        client = sec_http.Client("x", sleep=lambda delay: None, opener=opener)
        with self.assertRaises(errors.StepFailed) as ctx:
            client.get("https://data.sec.gov/x")
        self.assertEqual(len(calls), 1)
        self.assertEqual(ctx.exception.step, "fetch")
        self.assertEqual(ctx.exception.reason, "HTTP 403 from data.sec.gov")

    def test_timeout_30(self):
        seen = []

        def opener(req, timeout=None):
            seen.append(timeout)
            return _FakeResponse()

        client = sec_http.Client("x", opener=opener)
        client.get("https://data.sec.gov/x")
        self.assertEqual(seen, [30])

    def test_429_retried_three_times_then_fails(self):
        srv = _LocalServer(status=429)
        sleeps = []

        def fake_sleep(delay):
            sleeps.append(delay)

        try:
            client = sec_http.Client(
                "x",
                allowed_hosts={"127.0.0.1"},
                sec_hosts={"127.0.0.1"},
                sleep=fake_sleep,
                min_interval=0.0,
            )
            with self.assertRaises(errors.StepFailed) as ctx:
                client.get(srv.url)
            self.assertEqual(len(srv.httpd.requests), 4)
            self.assertEqual(sleeps, [1, 2, 4])
            self.assertEqual(ctx.exception.step, "fetch")
            self.assertIn("HTTP 429", ctx.exception.reason)
            self.assertIn("after 3 retries", ctx.exception.reason)
        finally:
            srv.close()

    def test_host_not_allowed(self):
        client = sec_http.Client("x")
        with self.assertRaises(errors.StepFailed) as ctx:
            client.get("https://example.org/")
        self.assertEqual(ctx.exception.step, "fetch")
        self.assertEqual(ctx.exception.reason, "host not allowed: example.org")

    def test_no_contact_for_sec_host(self):
        client = sec_http.Client(None)
        with self.assertRaises(errors.UserStop) as ctx:
            client.get("https://data.sec.gov/x")
        self.assertEqual(ctx.exception.message, contact.MESSAGE)

    def test_cmhc_uses_cre_credit_ua(self):
        srv = _LocalServer()
        try:
            client = sec_http.Client(
                "Canary User <canary@example.org>",
                allowed_hosts={"127.0.0.1"},
                sec_hosts=set(),  # treat as non-SEC
                min_interval=0.0,
            )
            client.get(srv.url)
            self.assertEqual(srv.httpd.requests, ["cre-credit"])
        finally:
            srv.close()


if __name__ == "__main__":
    unittest.main()