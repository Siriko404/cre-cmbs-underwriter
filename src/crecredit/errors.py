"""Standard-library exceptions for cre-credit steps.

Exit codes (s.4.5): StepFailed -> 1, UserStop -> 2.
"""

from __future__ import annotations


class StepFailed(Exception):
    """A step could not complete; its failure is recorded in FAILED.md."""

    def __init__(self, step: str, reason: str):
        super().__init__(reason)
        self.step = step
        self.reason = reason


class UserStop(Exception):
    """An intentional stop requested by the user; no FAILED.md is written."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class UnknownCode(StepFailed):
    """An ABS code element carried a value absent from the code tables."""

    def __init__(self, element: str, code: str):
        super().__init__("check", "unknown code {0} for {1}".format(code, element))
        self.element = element
        self.code = code
