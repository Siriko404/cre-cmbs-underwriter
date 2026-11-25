"""Trust resolution by CIK, NAME=CIK, alias, and SEC entity search."""

from __future__ import annotations

import json
import re
import urllib.parse
from pathlib import Path
from typing import Any

from . import errors, paths
from .errors import UserStop

_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"


def _as_json(response: Any) -> Any:
    if hasattr(response, "json") and callable(getattr(response, "json")):
        try:
            return response.json()
        except Exception:
            pass
    if isinstance(response, (bytes, bytearray)):
        text = response.decode("utf-8")
    elif isinstance(response, str):
        text = response
    elif hasattr(response, "read"):
        raw = response.read()
        if isinstance(raw, (bytes, bytearray)):
            text = raw.decode("utf-8")
        else:
            text = str(raw)
    else:
        return response
    return json.loads(text)


def _load_aliases(aliases: dict | None) -> dict:
    if aliases is not None:
        return aliases
    path = paths.data_dir() / "trust_aliases.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _load_endpoints() -> dict:
    path = paths.data_dir() / "sec_endpoints.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"entity_search": None}


def _normalize_key(value: Any) -> str:
    return re.sub(r"[\s-]+", "-", str(value).strip().upper())


def _strip_cik(value: Any) -> str:
    text = str(value).strip()
    stripped = text.lstrip("0")
    return stripped if stripped != "" else "0"


def _path_get(obj: Any, dotted: str) -> Any:
    if dotted == "":
        return obj
    current = obj
    for part in dotted.split("."):
        current = current[part]
    return current


def _print_trust(input_text: str, name: str, cik: str) -> None:
    print("trust: {0} = {1}, CIK {2}".format(input_text, name, cik))


def resolve(text: str, client, aliases: dict | None = None) -> tuple[str, str]:
    # NAME=CIK
    if "=" in text:
        name_part, cik_part = text.split("=", 1)
        if name_part.strip() != "" and cik_part.strip().isdigit():
            cik_raw = cik_part.strip()
            if 1 <= len(cik_raw) <= 10:
                name = name_part.strip()
                cik = _strip_cik(cik_raw)
                _print_trust(text, name, cik)
                return (name, cik)

    # all digits (1-10)
    if text.isdigit() and 1 <= len(text) <= 10:
        padded = text.zfill(10)
        url = _SUBMISSIONS_URL.format(cik=padded)
        data = _as_json(client.get(url))
        name = data["name"]
        cik = _strip_cik(data.get("cik", text))
        _print_trust(text, name, cik)
        return (name, cik)

    # alias lookup
    alias_map = _load_aliases(aliases)
    normalized = _normalize_key(text)
    matched_entry = None
    for key, value in alias_map.items():
        if _normalize_key(key) == normalized:
            matched_entry = value
            break
    if matched_entry is not None:
        cik_raw = str(matched_entry["cik"])
        padded = cik_raw.zfill(10) if cik_raw.isdigit() else cik_raw
        url = _SUBMISSIONS_URL.format(cik=padded)
        data = _as_json(client.get(url))
        name = data["name"]
        cik = _strip_cik(data.get("cik", cik_raw))
        _print_trust(text, name, cik)
        return (name, cik)

    # no alias match
    if " " not in text:
        raise UserStop("Give the trust's SEC name or CIK")

    endpoints = _load_endpoints()
    entity_search = (endpoints or {}).get("entity_search")
    if entity_search is None:
        raise UserStop("Give the trust's SEC name or CIK")

    url = str(entity_search["url"]).replace("{q}", text)
    data = _as_json(client.get(url))
    names_path = entity_search.get("names", "")
    if names_path:
        results = _path_get(data, names_path)
    else:
        results = data
    if not isinstance(results, list):
        results = list(results)

    name_key = entity_search["name_key"]
    cik_key = entity_search["cik_key"]

    if len(results) == 0:
        raise UserStop(
            "No SEC entity matched '{0}'. Provide the trust's SEC CIK or exact SEC name.".format(text)
        )
    if len(results) > 1:
        lines = ["Multiple SEC trusts match '{0}':".format(text)]
        for item in results:
            item_name = _path_get(item, name_key)
            item_cik = _strip_cik(_path_get(item, cik_key))
            lines.append("{0} (CIK {1})".format(item_name, item_cik))
        lines.append("Rerun with the exact CIK or NAME=CIK.")
        raise UserStop("\n".join(lines))

    item = results[0]
    name = _path_get(item, name_key)
    cik = _strip_cik(_path_get(item, cik_key))
    _print_trust(text, name, cik)
    return (name, cik)


def depositor_cik(client, cik: str, accession: str) -> str | None:
    cleaned_accession = accession.replace("-", "")
    try:
        numeric_cik = int(str(cik).strip())
    except (TypeError, ValueError):
        return None
    url = "https://www.sec.gov/Archives/edgar/data/{0}/{1}/{2}-index-headers.html".format(
        numeric_cik, cleaned_accession, accession
    )
    try:
        response = client.get(url)
    except Exception:
        return None
    text = response.decode("utf-8") if isinstance(response, (bytes, bytearray)) else str(response)
    start = text.upper().find("DEPOSITOR")
    if start == -1:
        return None
    segment = text[start:start + 2000]
    match = re.search(r"CENTRAL INDEX KEY[^0-9]*([0-9]+)", segment, re.IGNORECASE)
    if match is None:
        match = re.search(r"CENTRAL INDEX KEY[^0-9]*([0-9]+)", text, re.IGNORECASE)
    if match is None:
        return None
    return _strip_cik(match.group(1))
