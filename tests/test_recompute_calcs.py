"""NUM-02 e2e: independent AST recomputation of every derived calcs row."""

from __future__ import annotations

import ast
import csv
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from tests.e2e_cache import INT01_CASES, MODES, REPO, make_cache, read_csv, run_pipeline
from tests.evidence import write_evidence

ZERO = Decimal(0)
TOL_FLOOR = Decimal("0.00005")
TOL_RATIO = Decimal("0.002")


def constant(rate: Decimal, years: Decimal) -> Decimal:
    if rate == 0:
        return Decimal(1) / years
    monthly = rate / Decimal(12)
    exponent = -12 * int(years)
    return Decimal(12) * monthly / (1 - (1 + monthly) ** exponent)


def evaluate(node, values: dict[str, Decimal]) -> Decimal:
    if isinstance(node, ast.Expression):
        return evaluate(node.body, values)
    if isinstance(node, ast.Name):
        if node.id not in values:
            raise ValueError("name not an input: " + node.id)
        return values[node.id]
    if isinstance(node, ast.Constant):
        if type(node.value) not in (int, float):
            raise ValueError("constant not numeric")
        return Decimal(str(node.value))
    if isinstance(node, ast.UnaryOp):
        value = evaluate(node.operand, values)
        if isinstance(node.op, ast.USub):
            return -value
        if isinstance(node.op, ast.UAdd):
            return value
        raise ValueError("unary operator not allowed")
    if isinstance(node, ast.Call):
        if (
            not isinstance(node.func, ast.Name)
            or node.func.id not in ("min", "max", "constant")
            or node.keywords
            or not node.args
        ):
            raise ValueError("call not allowed")
        args = [evaluate(arg, values) for arg in node.args]
        if node.func.id == "constant":
            if len(args) != 2:
                raise ValueError("constant needs two arguments")
            return constant(args[0], args[1])
        return min(args) if node.func.id == "min" else max(args)
    if isinstance(node, ast.BinOp):
        left = evaluate(node.left, values)
        right = evaluate(node.right, values)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.Pow):
            if right == right.to_integral_value():
                return left ** int(right)
            return left ** right
        raise ValueError("binary operator not allowed")
    raise ValueError("node not allowed: " + type(node).__name__)


def check_run(run: Path) -> tuple[list[str], int]:
    data_rows = read_csv(run / "data.csv")
    calcs_rows = read_csv(run / "calcs.csv")
    values: dict[str, Decimal] = {}
    for row in data_rows + calcs_rows:
        if row.get("value"):
            values[row["id"]] = Decimal(row["value"])
    problems: list[str] = []
    checked = 0
    for row in calcs_rows:
        if not row.get("value") or not row.get("formula"):
            continue
        row_id = row["id"]
        deps = [item for item in row["inputs"].split(";") if item]
        env: dict[str, Decimal] = {
            dep: values[dep] for dep in deps if dep in values
        }
        try:
            computed = evaluate(ast.parse(row["formula"], mode="eval"), env)
        except Exception as exc:
            problems.append("{0}: {1}".format(row_id, exc))
            continue
        expected = Decimal(row["value"])
        tolerance = max(TOL_FLOOR, TOL_RATIO * abs(expected))
        checked += 1
        if abs(computed - expected) > tolerance:
            problems.append(
                "{0}: {1} vs {2}".format(row_id, computed, expected)
            )
    return problems, checked


class RecomputeCalcsTests(unittest.TestCase):
    results: dict[str, bool] = {}

    @classmethod
    def tearDownClass(cls) -> None:
        write_evidence("num02_formula_check", {
            "cases": list(MODES),
            "cases_checked": len(cls.results),
            "all_pass": bool(cls.results) and all(cls.results.values()),
        })

    def test_every_derived_row_recomputes(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cache = make_cache(tmp / "cache")
            total = 0
            property_answers = (
                cache / "properties" / "int01" / (INT01_CASES[0] + ".json")
            )
            for mode in MODES:
                run = run_pipeline(
                    REPO, cache, mode,
                    answers=property_answers if mode == "property" else None,
                    workdir=tmp / mode,
                )
                problems, checked = check_run(run)
                self.assertEqual(problems, [], mode)
                total += checked
                type(self).results[mode] = True
            self.assertGreater(total, 20)

    def test_plus_one_cent_control_fails(self):
        with tempfile.TemporaryDirectory() as raw:
            tmp = Path(raw)
            cache = make_cache(tmp / "cache")
            answers = cache / "properties" / "int01" / (INT01_CASES[0] + ".json")
            source = run_pipeline(
                REPO, cache, "property", answers=answers,
                workdir=tmp / "source",
            )
            target = tmp / "control"
            target.mkdir()
            shutil.copyfile(source / "data.csv", target / "data.csv")
            calcs = read_csv(source / "calcs.csv")
            changed = False
            for row in calcs:
                if row["id"] == "prop_dscr" and row["value"]:
                    row["value"] = str(Decimal(row["value"]) + Decimal("0.01"))
                    changed = True
            self.assertTrue(changed)
            with (target / "calcs.csv").open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(
                    fh,
                    fieldnames=["id", "value", "unit", "formula", "inputs", "policy_line", "note"],
                )
                writer.writeheader()
                writer.writerows(calcs)
            problems, _ = check_run(target)
            self.assertTrue(any(item.startswith("prop_dscr:") for item in problems))
            type(self).results["plus_cent_control"] = True


if __name__ == "__main__":
    unittest.main()
