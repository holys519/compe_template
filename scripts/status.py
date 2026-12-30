#!/usr/bin/env python3
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from daily.brief import checked
from experiment_lib import ENV_DIRS, latest_run_dir, load_json, load_toml, repo_root
from submission_review import JST, review


def show_harness(root: Path) -> None:
    """Read-only check for a missing daily build, including a stopped reporting task."""
    try:
        if not checked(root / "daily.json").exists():
            print("Daily reports: not configured (python3 scripts/harness.py init)")
            return
        config = load_json(root / "daily.json")
        yesterday = datetime.now(ZoneInfo(config["timezone"])).date() - timedelta(days=1)
        target = min(yesterday, date.fromisoformat(config.get("end", str(yesterday))))
        if target < date.fromisoformat(config["start"]):
            print("Daily reports: first day in progress (python3 scripts/harness.py daily --today)")
            return
        reports = checked(root / "reports/daily")
        index = checked(reports / "index.html")
        page = checked(reports / f"{target}.html")
        if (not page.is_file() or not index.is_file()
                or f'href="{target}.html"' not in index.read_text(encoding="utf-8")):
            print(f"Daily reports: {target} missing or stale (python3 scripts/harness.py daily)")
        else:
            print(f"Daily reports: {target} · reports/daily/index.html")
        if not checked(root / "daily-notes" / f"{target}.json").is_file():
            print(f"Daily note missing: {target} (python3 scripts/harness.py draft)")
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        print("Daily reports: check daily.json and report paths")


def main() -> int:
    root = repo_root()
    show_harness(root)
    print(*review(root, datetime.now(JST)), sep="\n")
    rows: list[tuple[str, str, str, str, str, str]] = []
    for env, dirname in ENV_DIRS.items():
        for exp_dir in sorted((root / dirname).glob("exp*")):
            if not exp_dir.is_dir() or not (exp_dir / "spec.toml").exists():
                continue
            spec = load_toml(exp_dir / "spec.toml")
            latest = latest_run_dir(root, env, exp_dir.name)
            state = "not-run"
            decision = "-"
            if latest and (latest / "job.json").exists():
                job = load_json(latest / "job.json")
                state = str(job.get("state", "unknown"))
                decision = str(job.get("decision", "-"))
            paired = "yes" if latest and (latest / "comparison.json").is_file() else "-"
            rows.append((exp_dir.name, env, str(spec.get("status", "?")), state, decision, paired))

    print("Experiment status (m=Mac, l=RTX 3090, g=GPU cluster/cloud)")
    if not rows:
        print("No experiments yet.")
        print(
            'Create one: python3 scripts/new_experiment.py m "baseline" '
            '--hypothesis "write a testable hypothesis here"'
        )
        return 0

    headers = ("EXP", "ENV", "SPEC", "LATEST RUN", "GATE", "PAIRED")
    widths = [max(len(headers[i]), *(len(row[i]) for row in rows)) for i in range(len(headers))]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * width for width in widths))
    env_order = {"m": 0, "l": 1, "g": 2}
    for row in sorted(rows, key=lambda item: (item[0], env_order[item[1]])):
        print("  ".join(row[i].ljust(widths[i]) for i in range(len(headers))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
