"""SEC ABS-EE filing selection and the SEC ABS code tables.

The code tables are built by tools/abs_codes.py into data/abs_codes.json.
A code that the field's table does not list is an error, never a default.
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Callable

from . import paths
from .errors import StepFailed, UnknownCode

_LOAN_FILE = re.compile(r"ex.*102.*\.xml$", re.IGNORECASE)
_codes = None


def _load_codes() -> dict:
    global _codes
    if _codes is None:
        path = paths.data_dir() / "abs_codes.json"
        _codes = json.loads(path.read_text(encoding="utf-8"))
    return _codes


def decode(element: str, code: str) -> str:
    """Return the SEC description for code under element."""
    data = _load_codes()
    fields = data["fields"]
    if element not in fields:
        raise KeyError("no code type for element {0!r}".format(element))
    code_type = fields[element]
    table = data["codes"][code_type]
    value = str(code)
    if value not in table:
        raise UnknownCode(element, value)
    return table[value]


def _as_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def loan_filings(
    submissions: dict,
    as_of: date,
    months: int,
    load_shard: Callable[[str], dict] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Return ABS-EE filings up to and including as_of, newest first.

    Returns (filings, duplicates). Same-day filings keep the highest
    accession; the others are reported as duplicates of it. When the recent
    list does not reach back ``months`` filing dates, older filing shards are
    followed through ``load_shard`` until enough filings are found.
    """
    filings_root = submissions["filings"]
    by_date: dict[date, list[str]] = {}

    def collect(section) -> None:
        if isinstance(section, list):
            for item in section:
                collect(item)
            return
        if not isinstance(section, dict):
            return
        if "accessionNumber" not in section:
            inner = section.get("recent")
            if isinstance(inner, dict):
                collect(inner)
            return
        def as_list(value):
            if isinstance(value, list):
                return value
            return [value] if value is not None else []

        entries = zip(
            as_list(section.get("accessionNumber")),
            as_list(section.get("form")),
            as_list(section.get("filingDate")),
        )
        for accession, form, filed in entries:
            if form != "ABS-EE":
                continue
            filed_date = _as_date(filed)
            if filed_date > as_of:
                continue
            by_date.setdefault(filed_date, []).append(accession)

    collect(filings_root["recent"])
    files = filings_root.get("files", [])
    index = 0
    while len(by_date) < months and index < len(files) and load_shard is not None:
        collect(load_shard(files[index]["name"]))
        index += 1

    filings: list[dict] = []
    duplicates: list[dict] = []
    for filed in sorted(by_date, reverse=True):
        if len(filings) >= months:
            break
        accessions = sorted(by_date[filed], reverse=True)
        filings.append({
            "accession": accessions[0],
            "filing_date": filed,
            "form": "ABS-EE",
        })
        for duplicate in accessions[1:]:
            duplicates.append({
                "accession": duplicate,
                "duplicate_of": accessions[0],
                "filing_date": filed,
            })
    return filings, duplicates


def _accession_of(index: dict) -> str:
    name = str(index.get("directory", {}).get("name", ""))
    digits = re.sub(r"\D", "", name)
    if len(digits) == 18:
        return "{0}-{1}-{2}".format(digits[:10], digits[10:12], digits[12:])
    return name


def loan_file_name(index: dict) -> str:
    """Return the single ex-...102....xml exhibit named in an EDGAR index."""
    names = [item["name"] for item in index["directory"]["item"]]
    matches = [name for name in names if _LOAN_FILE.search(name)]
    if len(matches) != 1:
        raise StepFailed(
            "fetch",
            "expected one ex-102 XML in {0}, found {1}".format(
                _accession_of(index), len(matches)
            ),
        )
    return matches[0]
