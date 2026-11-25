"""SEC/CMHC HTTP client with User-Agent, throttling and retries."""

from __future__ import annotations

import time
import urllib.error
import urllib.parse
import urllib.request
from .errors import StepFailed, UserStop
from . import contact

DEFAULT_HOSTS = {
    "sec.gov", "www.sec.gov", "data.sec.gov", "efts.sec.gov",
    "cmhc-schl.gc.ca", "www.cmhc-schl.gc.ca", "assets.cmhc-schl.gc.ca",
}

_SEC_HOSTS = {"sec.gov", "www.sec.gov", "data.sec.gov", "efts.sec.gov"}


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

        backoffs = (1, 2, 4)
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