#!/usr/bin/env python3
"""Compare paired, equally weighted scores. A comparison never promotes a run."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
from pathlib import Path
from statistics import mean
from typing import Any

from experiment_lib import load_json, repo_root, validate_env, validate_exp


def checked(path: Path) -> Path:
    if path.resolve() != path:
        raise ValueError("run paths must not traverse links")
    return path


def read_run(root: Path, name: str) -> tuple[dict[str, Any], dict[str, tuple[str, float]], float]:
    env, exp, run_id = name.split("/")
    if run_id in (".", "..") or not re.fullmatch(r"[A-Za-z0-9_.-]+", run_id):
        raise ValueError("expected an environment/experiment/run ID")
    folder = checked(root / "runs" / validate_env(env) / validate_exp(exp) / run_id)
    job = load_json(checked(folder / "job.json"))
    identity = {"environment": env, "experiment": exp, "run_id": run_id}
    if any(job.get(k) != v for k, v in identity.items()):
        raise ValueError(f"{name}: job identity mismatch")
    code = job.get("returncode")
    if job.get("state") != "completed" or type(code) is not int or code != 0:
        raise ValueError(f"{name}: job did not complete successfully")

    rule = load_json(checked(folder / "evaluation.json"))
    for key in ("dataset", "split", "truth", "evaluator", "metric"):
        if not isinstance(rule.get(key), str) or not rule[key].strip():
            raise ValueError(f"{name}: missing evaluation field {key}")
    if rule.get("direction") not in ("maximize", "minimize") or rule.get("aggregation") != "mean":
        raise ValueError(f"{name}: expected maximize/minimize and equal-weight mean")
    if type(rule.get("n_units")) is not int or rule["n_units"] < 1:
        raise ValueError(f"{name}: expected a positive integer n_units")

    units = {}
    with checked(folder / "artifacts/units.csv").open(encoding="utf-8", newline="") as file:
        rows = csv.reader(file, strict=True)
        if next(rows, None) != ["id", "fold", "score"]:
            raise ValueError(f"{name}: expected id,fold,score")
        for key, fold, value in rows:
            score = float(value)
            if not key.strip() or not fold.strip() or key in units or not math.isfinite(score):
                raise ValueError(f"{name}: invalid or duplicate unit at line {rows.line_num}")
            units[key] = (fold, score)
    if len(units) != rule["n_units"]:
        raise ValueError(f"{name}: unit count differs from n_units")

    document = load_json(checked(folder / "metrics.json"))
    if any(k in document and document[k] != v for k, v in identity.items()):
        raise ValueError(f"{name}: metrics identity mismatch")
    metrics = document.get("metrics")
    actual = metrics.get(rule["metric"]) if isinstance(metrics, dict) else None
    score = mean(value for _, value in units.values())
    if type(actual) not in (int, float) or not math.isclose(actual, score, abs_tol=1e-12):
        raise ValueError(f"{name}: metrics.json does not match the unit mean")
    return rule, units, score


def compare_runs(root: Path, baseline: str, candidate: str) -> dict[str, Any]:
    if baseline == candidate:
        raise ValueError("choose two distinct runs")
    root = root.absolute()
    rule, before, base_score = read_run(root, baseline)
    other, after, candidate_score = read_run(root, candidate)
    if json.dumps(rule, sort_keys=True, allow_nan=False) != json.dumps(
        other, sort_keys=True, allow_nan=False
    ):
        raise ValueError("evaluation conditions differ")
    if before.keys() != after.keys() or any(before[k][0] != after[k][0] for k in before):
        raise ValueError("unit IDs or fold assignments differ")

    sign = 1 if rule["direction"] == "maximize" else -1
    improved = worsened = 0
    for key, (_, score) in before.items():
        change = sign * (after[key][1] - score)
        improved += change > 0
        worsened += change < 0
    result = {
        "baseline": baseline,
        "candidate": candidate,
        "metric": rule["metric"],
        "direction": rule["direction"],
        "baseline_score": base_score,
        "candidate_score": candidate_score,
        "mean_delta": candidate_score - base_score,
        "n": len(before),
        "improved": improved,
        "worsened": worsened,
        "unchanged": len(before) - improved - worsened,
    }
    content = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    output = checked(root / "runs" / candidate / "comparison.json")
    try:
        with output.open("x", encoding="utf-8") as file:
            file.write(content)
    except FileExistsError:
        if checked(output).read_text(encoding="utf-8") != content:
            raise ValueError("refusing to replace a different comparison.json") from None
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", help="run relative to runs/, e.g. m/exp001/r1")
    parser.add_argument("candidate", help="run relative to runs/, e.g. m/exp002/r2")
    args = parser.parse_args()
    try:
        result = compare_runs(repo_root(), args.baseline, args.candidate)
    except (OSError, ValueError, OverflowError, csv.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
