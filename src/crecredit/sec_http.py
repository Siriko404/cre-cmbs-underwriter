"""SEC/CMHC HTTP client with User-Agent, throttling, retries and replay."""

from __future__ import annotations

import io
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from .errors import StepFailed, UserStop
from . import contact

DEFAULT_HOSTS = {
    "sec.gov", "www.sec.gov", "data.sec.gov", "efts.sec.gov",
    "cmhc-schl.gc.ca", "www.cmhc-schl.gc.ca", "assets.cmhc-schl.gc.ca",
}

_SEC_HOSTS = {"sec.gov", "www.sec.gov", "data.sec.gov", "efts.sec.gov"}

REPLAY_ENV = "CRECREDIT_HTTP_REPLAY"


class _ReplayResponse:
    def __init__(self, data: bytes, status: int, content_type: str = ""):
        self._data = data
        self.status = status
        self.code = status
        self.headers = {"Content-Type": content_type}

    def read(self) -> bytes:
        return self._data

    def close(self) -> None:
        return None


def replay_opener(replay_dir: str | Path):
    """Build an opener that serves recorded HTTP responses from replay_dir."""
    base = Path(replay_dir)
    index_path = base / "index.json"
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise StepFailed(
            "fetch", "replay index missing or unreadable: {0}".format(index_path)
        ) from exc
    if not isinstance(index, dict):
        raise StepFailed(
            "fetch", "replay index invalid: {0}".format(index_path)
        )
    counts: dict[str, int] = {}

    def _open(req, timeout=30):
        del timeout
        url = req.full_url if hasattr(req, "full_url") else str(req)
        entries = index.get(url)
        if not isinstance(entries, list) or not entries:
            raise StepFailed("fetch", "no recording for {0}".format(url))
        idx = counts.get(url, 0)
        counts[url] = idx + 1
        entry = entries[idx] if idx < len(entries) else entries[-1]
        body_rel = entry.get("body", "")
        body_path = base / body_rel
        try:
            body = body_path.read_bytes()
        except OSError as exc:
            raise StepFailed(
                "fetch", "replay body missing for {0}".format(url)
            ) from exc
        status = int(entry.get("status", 200))
        if status >= 400:
            raise urllib.error.HTTPError(
                url,
                status,
                "recorded HTTP {0}".format(status),
                {},
                io.BytesIO(body),
            )
        return _ReplayResponse(body, status, str(entry.get("content_type", "")))

    return _open


def client_from_env(contact_value: str | None) -> "Client":
    """Return a replay Client if CRECREDIT_HTTP_REPLAY is set, else live Client."""
    replay_dir = os.environ.get(REPLAY_ENV)
    if replay_dir:
        return Client(
            contact_value or "replay <replay@local>",
            min_interval=0.0,
            sleep=lambda _seconds: None,
            opener=replay_opener(replay_dir),
        )
    return Client(contact_value, retries=6)


class Client:
    def __init__(
        self,
        contact: str | None,
        min_interval: float = 0.5,
        retries: int = 3,
        allowed_hosts: set[str] = DEFAULT_HOSTS,
        sleep=time.sleep,
        clock=time.monotonic,
        opener=urllib.request.urlopen,
        sec_hosts: set[str] = _SEC_HOSTS,
    ):
        self.contact = contact
        self.min_interval = min_interval
        self.retries = retries
        self.allowed_hosts = allowed_hosts
        self.sleep = sleep
        self.clock = clock
        self.opener = opener
        self.sec_hosts = sec_hosts
        self._last_request = None

    def get(self, url: str) -> bytes:
        parsed = urllib.parse.urlparse(url)
        host = parsed.hostname
        if host is None:
            host = ""
        if host not in self.allowed_hosts:
            raise StepFailed("fetch", "host not allowed: {0}".format(host))

        if host in self.sec_hosts:
            if self.contact is None:
                raise UserStop(contact.MESSAGE)
            user_agent = self.contact
        else:
            user_agent = "cre-credit"

        if self._last_request is not None:
            elapsed = self.clock() - self._last_request
            if elapsed < self.min_interval:
                self.sleep(self.min_interval - elapsed)

        backoffs = (1, 2, 4, 8, 12, 16)
        last_code = None
        for attempt in range(self.retries + 1):
            if attempt > 0:
                idx = attempt - 1
                delay = backoffs[idx] if idx < len(backoffs) else backoffs[-1]
                self.sleep(delay)
            self._last_request = self.clock()
            req = urllib.request.Request(url, headers={"User-Agent": user_agent})
            try:
                resp = self.opener(req, timeout=30)
            except urllib.error.HTTPError as exc:
                last_code = exc.code
                retryable = exc.code == 429 or 500 <= exc.code <= 599
                if retryable and attempt < self.retries:
                    continue
                if retryable:
                    raise StepFailed(
                        "fetch",
                        "HTTP {0} from {1} after 3 retries".format(exc.code, host),
                    )
                raise StepFailed(
                    "fetch", "HTTP {0} from {1}".format(exc.code, host)
                )
            except urllib.error.URLError as exc:
                if attempt < self.retries:
                    continue
                raise StepFailed(
                    "fetch",
                    "network error from {0} after 3 retries: {1}".format(
                        host, type(exc).__name__
                    ),
                ) from exc
            try:
                data = resp.read()
            finally:
                closer = getattr(resp, "close", None)
                if closer is not None:
                    closer()
            return data

        raise StepFailed(
            "fetch", "HTTP {0} from {1} after 3 retries".format(last_code, host)
        )
