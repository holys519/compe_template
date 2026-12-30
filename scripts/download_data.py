"""Download explicitly named Kaggle competition metadata CSVs with the Kaggle CLI."""

import argparse
import csv
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from experiment_lib import repo_root
from prepare_data import checked

LIMIT = 100 * 1024 * 1024


def validate_download(folder: Path, name: str) -> Path:
    path = checked(folder / name)
    archive = checked(folder / f"{name}.zip")
    files = list(folder.iterdir())
    if files == [archive] and archive.is_file() and archive.stat().st_size <= LIMIT:
        with ZipFile(archive) as zipped:
            members = zipped.infolist()
            if (len(members) != 1 or members[0].orig_filename != name
                    or members[0].file_size > LIMIT):
                raise ValueError(f"unexpected ZIP contents for {name}")
            # Never use archive paths for the destination.
            with zipped.open(members[0]) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    elif files != [path]:
        raise ValueError(f"expected only {name} or its single-file ZIP")
    if not path.is_file() or path.stat().st_size > LIMIT or path.stat().st_nlink != 1:
        raise ValueError(f"expected a regular CSV of at most 100 MiB: {name}")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        header = next(reader, [])
        if (not header or header[0].lstrip().startswith(("<", "{", "["))
                or len(set(header)) != len(header)
                or any(not c.strip() or "\0" in c for c in header)):
            raise ValueError(f"invalid CSV header: {name}")
        count = 0
        for row in reader:
            if len(row) != len(header) or any("\0" in c for c in row):
                raise ValueError(f"invalid CSV record: {name}")
            count += 1
        if not count:
            raise ValueError(f"no data rows: {name}")
    return path


def download(root: Path, slug: str, names: list[str]) -> None:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", slug):
        raise ValueError("invalid competition slug")
    if not names or len({name.lower() for name in names}) != len(names):
        raise ValueError("provide distinct CSV names")
    root = checked(root.absolute())
    raw = checked(root / "data/raw")
    config = checked(root / os.environ.get("KAGGLE_CONFIG_DIR", ".kaggle"))
    if (not config.is_relative_to(root) or config == root or config.is_relative_to(raw)
            or config.is_relative_to(root / ".git")):
        raise ValueError("KAGGLE_CONFIG_DIR must be a project-local configuration directory")
    for credential in ("kaggle.json", "access_token"):
        checked(config / credential)
    for name in names:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*\.csv", name) or ".." in name:
            raise ValueError("simple CSV names only")
        if checked(raw / name).exists():
            raise ValueError(f"refusing to overwrite {name}")

    raw.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=checked(raw.parent)) as directory:
        stage = checked(Path(directory))
        env = os.environ.copy()
        for key in ("HOME", "TMPDIR", "TEMP", "TMP", "XDG_CACHE_HOME", "XDG_CONFIG_HOME"):
            env[key] = directory
        env.update(KAGGLE_CONFIG_DIR=str(config), PYTHONDONTWRITEBYTECODE="1")
        ready = []
        for index, name in enumerate(names):
            folder = checked(stage / str(index))
            folder.mkdir()
            subprocess.run(
                ["kaggle", "competitions", "download", "-c", slug, "-f", name, "-p", str(folder)],
                check=True, env=env, cwd=stage, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            ready.append(validate_download(folder, name))
        # Publish only after the entire batch validates. Hard links never replace a target.
        for path in ready:
            checked(raw / path.name).hardlink_to(checked(path))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug")
    parser.add_argument("csv", nargs="+")
    args = parser.parse_args()
    try:
        download(repo_root(), args.slug, args.csv)
    except subprocess.CalledProcessError:
        parser.error("Kaggle download failed. Check the competition rules and CLI credentials.")
    except (OSError, ValueError, RuntimeError, csv.Error, BadZipFile) as exc:
        parser.error(str(exc))
    print(f"Added {len(args.csv)} CSV files to data/raw")


if __name__ == "__main__":
    main()
