"""SEC contact resolution and persistence (never printed or logged)."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Mapping

from .errors import UserStop

MESSAGE = (
    'SEC EDGAR requires a contact header (name and e-mail). '
    'Set SEC_CONTACT or run python3 install.py --contact "Name <email>", '
    'or rerun with --offline.'
)

_PATTERN = re.compile(r"^\S.* <?[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+>?$")


def _validate(value: str) -> str:
    if value.strip() == "":
        raise UserStop(MESSAGE)
    lowered = value.lower()
    if "your name" in lowered or "example.com" in lowered or "test@test" in lowered:
        raise UserStop(MESSAGE)
    if _PATTERN.match(value) is None:
        raise UserStop(MESSAGE)
    return value


def resolve(env: Mapping = os.environ, home: Path = Path.home()) -> str:
    value = env.get("SEC_CONTACT")
    if value is None:
        path = home / ".config" / "cre-credit" / "contact.txt"
        try:
            value = path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            value = ""
    return _validate(value)


def save(value: str, home: Path) -> None:
    validated = _validate(value)
    directory = home / ".config" / "cre-credit"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    directory.chmod(0o700)
    path = directory / "contact.txt"
    path.write_text(validated, encoding="utf-8")
    path.chmod(0o600)