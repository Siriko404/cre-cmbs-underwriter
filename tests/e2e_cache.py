"""E2E cache, repo-copy and pipeline helpers (stdlib only).

The shipped ``cache/`` is not used: every run points ``CRE_CREDIT_CACHE`` at a
fresh cache built here from the Task 15 mini cache, the Task 07 synthetic
workbook and the INT-01 answer fixtures.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FIXTURES = REPO / "tests" / "fixtures"
CACHE_MINI = FIXTURES / "cache_mini"
WORKBOOK = FIXTURES / "synthetic" / "cmhc_sample.xlsx"
INT01_DIR = FIXTURES / "property" / "int01"
INT01_CASES = (
    "usd_office",
    "cad_multifamily_ottawa",
    "cad_industrial_ottawa",
)
MODES = ("loan", "property", "watch", "market")
OUTPUTS = ("data.csv", "calcs.csv", "handoff.md")
CIK = "9999999"
ASSET = "6"
FILING_DATES = {
    "0009999999-26-000001.xml": "2026-08-31",
    "0009999999-26-000002.xml": "2026-09-30",
    "0009999999-26-000003.xml": "2026-10-31",
}


def _make_writable(root: Path) -> None:
    for path in [root, *root.rglob("*")]:
        os.chmod(path, path.stat().st_mode | stat.S_IWUSR)


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_index(cache: Path, index: dict) -> None:
    (cache / "index.json").write_text(
        json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def _write_sha256(cache: Path, index: dict) -> None:
    index["sha256"] = {
        path.relative_to(cache).as_posix(): sha256(path)
        for path in sorted(cache.rglob("*"))
        if path.is_file() and path.name != "index.json"
    }


def _normalize_loan_xml(cache: Path) -> None:
    for path in sorted((cache / "trusts" / CIK).glob("*.xml")):
        text = path.read_text(encoding="utf-8")
        text = text.replace(
            "<mostRecentDebtServiceCoverageCode>1</mostRecentDebtServiceCoverageCode>",
            "<mostRecentDebtServiceCoverageCode>F</mostRecentDebtServiceCoverageCode>",
        )
        if "<reportingPeriodEndDate>" not in text:
            text = text.replace(
                "</assets>",
                "<reportingPeriodEndDate>{0}</reportingPeriodEndDate>\n</assets>".format(
                    FILING_DATES[path.name]
                ),
            )
        path.write_text(text, encoding="utf-8")


def make_cache(tmp: Path) -> Path:
    """Build a writable offline cache from repo fixtures, never from cache/."""
    tmp = Path(tmp)
    cache = tmp / "cache"
    shutil.copytree(CACHE_MINI, cache)
    _make_writable(cache)

    market_dir = cache / "markets"
    market_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(WORKBOOK, market_dir / "synthetic-city.xlsx")

    answers_dir = cache / "properties" / "int01"
    answers_dir.mkdir(parents=True, exist_ok=True)
    for case in INT01_CASES:
        shutil.copyfile(INT01_DIR / (case + ".json"), answers_dir / (case + ".json"))

    _normalize_loan_xml(cache)

    index = json.loads((cache / "index.json").read_text(encoding="utf-8"))
    index.setdefault("markets", {})["synthetic-city"] = {
        "name": "Synthetic City",
        "workbook": "markets/synthetic-city.xlsx",
        "synthetic": True,
        "country": "Canada",
    }
    for case in INT01_CASES:
        index.setdefault("properties", {})[case] = (
            "properties/int01/" + case + ".json"
        )
    _write_sha256(cache, index)
    _write_index(cache, index)
    return cache


def perturb_xml(cache: Path) -> None:
    """Control: change one digit of the latest cached XML balance."""
    path = cache / "trusts" / CIK / "0009999999-26-000003.xml"
    text = path.read_text(encoding="utf-8")
    old = ">1000000<"
    assert old in text
    path.write_text(text.replace(old, ">1000001<", 1), encoding="utf-8")
    index = json.loads((cache / "index.json").read_text(encoding="utf-8"))
    _write_sha256(cache, index)
    _write_index(cache, index)


def clone_repo(target: Path) -> Path:
    """Clone HEAD twice, then overlay the working tree so local edits count."""
    target = Path(target)
    command = [
        "git", "-c", "safe.directory=*", "clone", "--quiet", "--no-hardlinks",
        str(REPO), str(target),
    ]
    result = subprocess.run(
        command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    if result.returncode:
        raise AssertionError("git clone failed: " + result.stderr)
    for name in ("src", "tools", "data"):
        shutil.copytree(
            REPO / name, target / name,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
    _make_writable(target)
    return target


def _run(command: list[str], cwd: Path, env: dict) -> None:
    result = subprocess.run(
        [sys.executable, *command], cwd=cwd, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    if result.returncode:
        raise AssertionError(
            "{0} exited {1}\nstdout:\n{2}\nstderr:\n{3}".format(
                " ".join(command), result.returncode, result.stdout, result.stderr
            )
        )


def run_pipeline(
    root: Path,
    cache: Path,
    mode: str,
    *,
    answers: Path | None = None,
    workbook: Path | None = None,
    workdir: Path | None = None,
    city: str = "Synthetic City",
    asset: str = ASSET,
    loans: str = ASSET,
    months: str = "3",
) -> Path:
    """Run FETCH, the AI READ stub where needed, CHECK and FINISH offline."""
    root = Path(root)
    target = Path(workdir) if workdir is not None else root / "cre-credit"
    env = dict(os.environ)
    env["CRE_CREDIT_CACHE"] = str(Path(cache).resolve())
    if workdir is not None:
        env["CRE_CREDIT_WORKDIR"] = str(target.resolve())
    else:
        env.pop("CRE_CREDIT_WORKDIR", None)

    fetch = ["tools/fetch.py", mode]
    if mode == "loan":
        fetch += [CIK, asset]
    elif mode == "watch":
        fetch += [CIK, "--loans", loans, "--months", months]
    elif mode == "market":
        fetch += [city]
    if answers is not None:
        fetch += ["--answers", str(Path(answers).resolve())]
    if workbook is not None:
        fetch += ["--workbook", str(Path(workbook).resolve())]
    fetch.append("--offline")

    _run(fetch, root, env)
    run_dir = target / "run"
    if mode == "loan":
        cached = run_dir / "sources" / "rows" / ("rows_L" + asset + ".json")
        if not cached.is_file():
            raise AssertionError("cached loan rows missing: " + str(cached))
        shutil.copyfile(cached, run_dir / "rows.json")
    _run(["tools/check.py"], root, env)
    _run(["tools/finish.py"], root, env)
    return run_dir


def digests(run_dir: Path) -> dict[str, str]:
    return {name: sha256(Path(run_dir) / name) for name in OUTPUTS}


def read_csv(path: Path) -> list[dict[str, str]]:
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def snapshot_tree(root: Path) -> dict[str, str]:
    root = Path(root)
    if not root.exists():
        return {}
    return {
        path.relative_to(root).as_posix(): sha256(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }
