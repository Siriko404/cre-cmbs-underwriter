#!/usr/bin/env python3
"""Installer and offline verification runner for /cre-credit (stdlib only)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
_SRC_DIR = REPO_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from crecredit import contact  # noqa: E402
from crecredit.errors import UserStop  # noqa: E402

SUPPORTED_AGENTS = ("claude", "opencode", "codex")
SMOKE_LOAN_TRUST = "CGCMT-2022-GC48"
SMOKE_LOAN_ASSET = "6"
SMOKE_PROPERTY_FILE = "cache/property/usd_office.json"
SMOKE_MARKET_CITY = "Synthetic City"


def _os_key() -> str:
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        return "macos"
    if sys_name == "windows":
        return "windows"
    return "linux"


def _load_agent_paths() -> dict:
    path = REPO_ROOT / "data" / "agent_paths.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_agents(raw: str | None) -> tuple[list[str], str | None]:
    if raw is None:
        found = [a for a in SUPPORTED_AGENTS if shutil.which(a) is not None]
        if found:
            return found, None
        return ["claude"], "No supported agent found on PATH; defaulting to claude."
    text = raw.strip().lower()
    if not text:
        raise ValueError("Empty --agents value.")
    if text == "all":
        return list(SUPPORTED_AGENTS), None
    chosen: list[str] = []
    for item in text.split(","):
        name = item.strip()
        if name not in SUPPORTED_AGENTS:
            raise ValueError(
                f"Unknown agent '{name}'. Choose from: {', '.join(SUPPORTED_AGENTS)}, all."
            )
        if name not in chosen:
            chosen.append(name)
    return chosen, None


def _expand_path(template: str, home: Path) -> Path:
    expanded = template.replace("%USERPROFILE%", str(home))
    if expanded.startswith("~/") or expanded == "~":
        return home / expanded[2:] if len(expanded) > 2 else home
    return Path(expanded)


def _target_skill_dir(
    agent: str,
    agent_paths: dict,
    *,
    home: Path,
    project_dir: Path | None,
) -> Path:
    os_entry = agent_paths[agent][_os_key()]
    if project_dir is not None:
        return project_dir / os_entry["project"] / "cre-credit"
    return _expand_path(os_entry["user"], home) / "cre-credit"


def _ignore_pycache(_src: str, names: list[str]) -> set[str]:
    return {n for n in names if n == "__pycache__" or n.endswith(".pyc")}


def _make_user_writable(root: Path) -> None:
    for path in (root, *root.rglob("*")):
        mode = stat.S_IMODE(path.stat().st_mode)
        if not mode & stat.S_IWUSR:
            path.chmod(mode | stat.S_IWUSR)


def install_to(dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO_ROOT / "skills" / "cre-credit" / "SKILL.md", dest / "SKILL.md")
    for sub in ("tools", "src", "data", "cache"):
        src_sub = REPO_ROOT / sub
        if src_sub.is_dir():
            shutil.copytree(src_sub, dest / sub, ignore=_ignore_pycache)
    _make_user_writable(dest)


def uninstall_from(dest: Path) -> tuple[bool, str]:
    if not dest.exists():
        return True, f"not installed ({dest})"
    if not (dest / "SKILL.md").is_file():
        return True, f"skipped (no SKILL.md in {dest})"
    shutil.rmtree(dest)
    return True, f"removed ({dest})"


def _run_step(cmd: list[str], env: dict[str, str], cwd: Path) -> tuple[bool, str]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        msg = detail[-1] if detail else f"exit {proc.returncode}"
        return False, msg
    return True, "ok"


def _run_smoke_loan(installed: Path, base_tmp: Path) -> tuple[bool, str]:
    workdir = base_tmp / "smoke_loan" / "cre-credit"
    env = dict(os.environ)
    env["CRE_CREDIT_WORKDIR"] = str(workdir)
    env.pop("CRE_CREDIT_CACHE", None)
    env.pop("SEC_CONTACT", None)
    tools = installed / "tools"

    ok, msg = _run_step(
        [sys.executable, str(tools / "fetch.py"), "loan", SMOKE_LOAN_TRUST, SMOKE_LOAN_ASSET, "--offline"],
        env,
        base_tmp,
    )
    if not ok:
        return False, f"fetch failed: {msg}"

    cached_rows = workdir / "run" / "sources" / "rows" / f"rows_L{SMOKE_LOAN_ASSET}.json"
    if not cached_rows.is_file():
        return False, f"cached rows missing: {cached_rows.name}"
    shutil.copy2(cached_rows, workdir / "run" / "rows.json")

    ok, msg = _run_step([sys.executable, str(tools / "check.py")], env, base_tmp)
    if not ok:
        return False, f"check failed: {msg}"

    ok, msg = _run_step([sys.executable, str(tools / "finish.py")], env, base_tmp)
    if not ok:
        return False, f"finish failed: {msg}"

    for fname in ("data.csv", "calcs.csv", "handoff.md"):
        if not (workdir / "run" / fname).is_file():
            return False, f"missing output {fname}"
    return True, "ok"


def _run_smoke_property(installed: Path, base_tmp: Path) -> tuple[bool, str]:
    workdir = base_tmp / "smoke_property" / "cre-credit"
    env = dict(os.environ)
    env["CRE_CREDIT_WORKDIR"] = str(workdir)
    env.pop("CRE_CREDIT_CACHE", None)
    env.pop("SEC_CONTACT", None)
    tools = installed / "tools"
    answers = installed / SMOKE_PROPERTY_FILE

    ok, msg = _run_step(
        [sys.executable, str(tools / "fetch.py"), "property", "--answers", str(answers), "--offline"],
        env,
        base_tmp,
    )
    if not ok:
        return False, f"fetch failed: {msg}"

    ok, msg = _run_step([sys.executable, str(tools / "check.py")], env, base_tmp)
    if not ok:
        return False, f"check failed: {msg}"

    ok, msg = _run_step([sys.executable, str(tools / "finish.py")], env, base_tmp)
    if not ok:
        return False, f"finish failed: {msg}"

    for fname in ("data.csv", "calcs.csv", "handoff.md"):
        if not (workdir / "run" / fname).is_file():
            return False, f"missing output {fname}"
    return True, "ok"


def _run_smoke_market(installed: Path, base_tmp: Path) -> tuple[bool, str]:
    workdir = base_tmp / "smoke_market" / "cre-credit"
    env = dict(os.environ)
    env["CRE_CREDIT_WORKDIR"] = str(workdir)
    env.pop("CRE_CREDIT_CACHE", None)
    env.pop("SEC_CONTACT", None)
    tools = installed / "tools"

    ok, msg = _run_step(
        [sys.executable, str(tools / "fetch.py"), "market", SMOKE_MARKET_CITY, "--offline"],
        env,
        base_tmp,
    )
    if not ok:
        return False, f"fetch failed: {msg}"

    ok, msg = _run_step([sys.executable, str(tools / "check.py")], env, base_tmp)
    if not ok:
        return False, f"check failed: {msg}"

    ok, msg = _run_step([sys.executable, str(tools / "finish.py")], env, base_tmp)
    if not ok:
        return False, f"finish failed: {msg}"

    for fname in ("data.csv", "calcs.csv", "handoff.md"):
        if not (workdir / "run" / fname).is_file():
            return False, f"missing output {fname}"
    return True, "ok"


def _verify_cache_hashes(installed: Path) -> tuple[bool, str]:
    cache_root = installed / "cache"
    index_path = cache_root / "index.json"
    if not index_path.is_file():
        return False, "cache/index.json missing"
    index = json.loads(index_path.read_text(encoding="utf-8"))
    for rel, expected in sorted(index.get("sha256", {}).items()):
        candidate = installed / rel if rel.startswith("cache/") else cache_root / rel
        if not candidate.is_file():
            return False, f"missing cached file: {rel}"
        actual = hashlib.sha256(candidate.read_bytes()).hexdigest()
        if actual != expected:
            return False, f"cache file corrupted: {rel}"
    return True, "ok"


def _run_checks() -> tuple[bool, list[tuple[str, bool, str]]]:
    results: list[tuple[str, bool, str]] = []
    with tempfile.TemporaryDirectory(prefix="cre_credit_check_") as tmp_str:
        tmp = Path(tmp_str)
        installed = tmp / "agent_skills" / "cre-credit"
        try:
            install_to(installed)
            results.append(("install_copy", True, "ok"))
        except Exception as exc:  # pragma: no cover
            results.append(("install_copy", False, str(exc)))
            return False, results

        ok_hash, msg_hash = _verify_cache_hashes(installed)
        results.append(("cache_integrity", ok_hash, msg_hash))

        if os.environ.get("CRE_CREDIT_IN_INSTALL_CHECK") == "1":
            results.append(("unit_tests", True, "skipped (nested inside test suite)"))
        else:
            unit_env = dict(os.environ)
            unit_env["CRE_CREDIT_IN_INSTALL_CHECK"] = "1"
            unit_env["CRE_CREDIT_EVIDENCE_DIR"] = str(tmp / "evidence")
            ok, msg = _run_step(
                [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                unit_env,
                REPO_ROOT,
            )
            results.append(("unit_tests", ok, msg))

        for name, fn in (
            ("smoke_loan_offline", _run_smoke_loan),
            ("smoke_property_offline", _run_smoke_property),
            ("smoke_market_offline", _run_smoke_market),
        ):
            ok, msg = fn(installed, tmp)
            results.append((name, ok, msg))

    all_ok = all(item[1] for item in results)
    return all_ok, results


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="install.py",
        description="Install, verify, or uninstall the /cre-credit skill.",
    )
    parser.add_argument(
        "--agents",
        default=None,
        help="Comma-separated subset of claude,opencode,codex, or 'all'.",
    )
    parser.add_argument(
        "--project",
        default=None,
        metavar="DIR",
        help="Install into project-level skill directory under DIR.",
    )
    parser.add_argument(
        "--skip-model",
        action="store_true",
        help="Accepted for compatibility; /cre-credit has no local model.",
    )
    parser.add_argument(
        "--contact",
        default=None,
        metavar='"Name <email>"',
        help="Save SEC EDGAR contact header to ~/.config/cre-credit/contact.txt.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Run unit tests and offline smoke checks against an installed copy.",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="Remove installed cre-credit skill folders containing SKILL.md.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.skip_model:
        print("no model in /cre-credit")

    home = Path.home()
    if args.contact is not None:
        try:
            contact.save(args.contact, home)
        except UserStop as exc:
            print(str(exc))
            return 2
        print("SEC contact saved.")

    try:
        agents, default_note = _resolve_agents(args.agents)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if default_note:
        print(default_note)

    agent_paths = _load_agent_paths()
    project_dir = Path(args.project).resolve() if args.project else None

    if args.uninstall:
        print("INSTALL SUMMARY")
        for agent in agents:
            dest = _target_skill_dir(agent, agent_paths, home=home, project_dir=project_dir)
            ok, msg = uninstall_from(dest)
            status = "PASS" if ok else "FAIL"
            print(f"{status}: uninstall {agent} ({msg})")
        return 0

    if args.check:
        all_ok, check_results = _run_checks()
        print("INSTALL SUMMARY")
        for name, ok, msg in check_results:
            status = "PASS" if ok else "FAIL"
            print(f"{status}: {name} ({msg})")
        return 0 if all_ok else 1

    # Default action: install into selected agent skill directories
    install_results: list[tuple[str, bool, str]] = []
    for agent in agents:
        dest = _target_skill_dir(agent, agent_paths, home=home, project_dir=project_dir)
        try:
            install_to(dest)
            install_results.append((f"install {agent}", True, str(dest)))
        except Exception as exc:  # pragma: no cover
            install_results.append((f"install {agent}", False, str(exc)))

    print("INSTALL SUMMARY")
    for name, ok, msg in install_results:
        status = "PASS" if ok else "FAIL"
        print(f"{status}: {name} ({msg})")
    return 0 if all(r[1] for r in install_results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
