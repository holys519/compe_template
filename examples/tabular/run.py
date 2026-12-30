"""Small regression fixture. Run via scripts/run_experiment.py from the template."""

import argparse
import csv
import hashlib
import io
import json
import math
import os
import tomllib
from collections import defaultdict
from pathlib import Path
from statistics import fmean


def rows(raw: bytes, columns: list[str], expected: range) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8")), strict=True)
    items = list(reader)
    if reader.fieldnames != columns or any(None in row or not all(row.values()) for row in items):
        raise ValueError(f"Expected complete rows with columns {columns}")
    if len(items) != len(expected) or {r["id"] for r in items} != set(map(str, expected)):
        raise ValueError("Missing, duplicate or unexpected example IDs")
    return items


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    method = tomllib.loads(args.config.read_text(encoding="utf-8"))["method"]
    if method not in {"mean", "group_mean"}:
        raise ValueError("Expected method = 'mean' or 'group_mean'")

    root = Path.cwd()
    raw = root / "data/raw"
    train_bytes = (raw / "train.csv").read_bytes()
    test_bytes = (raw / "test.csv").read_bytes()
    train = rows(train_bytes, ["id", "group", "target"], range(1, 11))
    test = rows(test_bytes, ["id", "group"], range(11, 13))
    if not all(math.isfinite(float(row["target"])) for row in train):
        raise ValueError("Targets must be finite")

    # Hold out by ID so that sorting the rows cannot leak labels into training.
    valid = [row for row in train if int(row["id"]) >= 7]
    groups = defaultdict(list)
    for row in train:
        if int(row["id"]) < 7:
            key = row["group"] if method == "group_mean" else "all"
            groups[key].append(float(row["target"]))
    means = {key: fmean(values) for key, values in groups.items()}

    def predict(row: dict[str, str]) -> float:
        return means[row["group"] if method == "group_mean" else "all"]

    units = [(row["id"], 0, abs(float(row["target"]) - predict(row))) for row in valid]
    submission = [(row["id"], predict(row)) for row in test]
    evaluation = {
        "dataset": hashlib.sha256(train_bytes + b"\0" + test_bytes).hexdigest(),
        "split": "fixed-holdout-7-10",
        "truth": "train.csv:target",
        "evaluator": "absolute-error-v1",
        "metric": "mae",
        "direction": "minimize",
        "aggregation": "mean",
        "n_units": len(units),
    }
    metrics = {
        "experiment": os.environ["COMPE_EXP"],
        "environment": os.environ["COMPE_ENV"],
        "run_id": os.environ["COMPE_RUN_ID"],
        "metrics": {"mae": fmean(score for _, _, score in units)},
    }

    out = args.output_dir.absolute()
    if out != out.resolve(strict=True) or not out.is_relative_to(root / "runs"):
        raise ValueError("Expected a run directory inside runs/")
    artifacts = out / "artifacts"
    if artifacts.resolve() != artifacts:
        raise ValueError("Unexpected artifacts path")
    artifacts.mkdir()
    for name, header, records in (
        ("units.csv", ["id", "fold", "score"], units),
        ("submission.csv", ["id", "target"], submission),
    ):
        with (artifacts / name).open("x", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(records)
    for name, document in (("evaluation.json", evaluation), ("metrics.json", metrics)):
        with (out / name).open("x", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2, allow_nan=False)
            stream.write("\n")


if __name__ == "__main__":
    main()
