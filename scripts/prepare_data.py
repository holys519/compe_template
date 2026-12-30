"""Inventory immutable local inputs and optionally inspect a bounded CSV sample."""

import argparse
import csv
import hashlib
import json
from itertools import islice
from pathlib import Path
from uuid import uuid4

from experiment_lib import repo_root

SAMPLE_LIMIT = 1000


def checked(path: Path) -> Path:
    # All paths are constructed from the repository root and fixed names or iterdir.
    if path.is_symlink() or path.resolve() != path:
        raise ValueError(f"refusing linked path: {path.name}")
    return path


def raw_files(folder: Path):
    for path in sorted(checked(folder).iterdir()):
        if checked(path).is_dir():
            yield from raw_files(path)
        elif not path.is_file():
            raise ValueError(f"not a regular file: {path.name}")
        elif path.name != ".gitkeep":
            yield path


def sample_csv(path: Path) -> dict:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        columns = next(reader, [])
        if not columns or len(set(columns)) != len(columns) or any(not c.strip() for c in columns):
            raise ValueError(f"missing or duplicate CSV headers: {path.name}")
        missing = dict.fromkeys(columns, 0)
        unique = set()
        total = 0
        for row in islice(reader, SAMPLE_LIMIT):
            if len(row) != len(columns):
                raise ValueError(f"wrong column count in {path.name} at line {reader.line_num}")
            total += 1
            unique.add(tuple(row))
            for key, value in zip(columns, row, strict=True):
                if not value.strip():
                    missing[key] += 1
        if not total:
            raise ValueError(f"no data rows in {path.name}")
        return {
            "columns": columns,
            "sample_rows": total,
            "missing": missing,
            "duplicate_rows": total - len(unique),
        }


def encode(document: dict) -> bytes:
    return (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode()


def save(path: Path, payload: bytes) -> None:
    if checked(path).exists() and path.read_bytes() == payload:
        return
    checked(path.parent).mkdir(exist_ok=True)
    temporary = checked(path.with_name(f".{uuid4().hex}.tmp"))
    with temporary.open("xb") as stream:
        stream.write(payload)
    temporary.replace(checked(path))


def prepare(root: Path, *, eda: bool = False, refresh: bool = False) -> int:
    data = checked(root.absolute() / "data")
    raw = checked(data / "raw")
    manifest = checked(data / "manifest.json")
    report = checked(data / "interim/eda.json") if eda else None
    for output in (manifest, report):
        if output and output.exists() and not output.is_file():
            raise ValueError(f"not a regular output file: {output.name}")
    records = []
    samples = {}
    for path in raw_files(raw):
        name = path.relative_to(raw).as_posix()
        before = path.stat()
        if not before.st_size:
            raise ValueError(f"empty input: {name}")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        records.append({"path": name, "bytes": before.st_size, "sha256": digest})
        if eda and path.suffix.lower() == ".csv":
            samples[name] = sample_csv(path)
        after = checked(path).stat()
        if before.st_ino != after.st_ino or before.st_mtime_ns != after.st_mtime_ns:
            raise ValueError(f"input changed during inspection: {name}")
    if not records:
        raise ValueError("place competition inputs in data/raw first")
    payload = encode({"files": records})
    if manifest.exists() and not refresh and manifest.read_bytes() != payload:
        raise ValueError("data/manifest.json mismatch, review inputs before using --refresh")

    if report:
        summary = {
            "manifest_sha256": hashlib.sha256(payload).hexdigest(),
            "sample_limit": SAMPLE_LIMIT,
            "files": samples,
        }
        if "train.csv" in samples and "test.csv" in samples:
            train = set(samples["train.csv"]["columns"])
            test = set(samples["test.csv"]["columns"])
            summary.update(train_only=sorted(train - test), test_only=sorted(test - train))
        save(report, encode(summary))
    save(manifest, payload)
    return len(records)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eda", action="store_true", help="sample the first 1000 rows of each CSV")
    parser.add_argument("--refresh", action="store_true", help="accept reviewed input changes")
    args = parser.parse_args()
    try:
        count = prepare(repo_root(), eda=args.eda, refresh=args.refresh)
    except (ValueError, OSError, csv.Error, RuntimeError) as exc:
        parser.error(str(exc))
    print(f"data/manifest.json verified ({count} files)")
    if args.eda:
        print("data/interim/eda.json ready")
    elif args.refresh:
        print("Existing EDA has not been refreshed. Use --eda to recompute it.")


if __name__ == "__main__":
    main()
