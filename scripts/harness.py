#!/usr/bin/env python3
"""Set up a competition diary, draft a note or render the daily HTML."""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from daily import brief, dispatch_guard, health, layers
from experiment_lib import repo_root


def initialize(root: Path, title: str, timezone: str, start: date | None) -> None:
    today = datetime.now(ZoneInfo(timezone)).date()
    if not title.strip() or (start and start > today):
        raise ValueError("タイトルと集計開始日を確認してください。")
    config = {"title": title, "timezone": timezone, "start": str(start or today)}
    path = brief.checked(root / "daily.json")
    if path.exists():
        raise ValueError("daily.json は設定済みです。既存の設定を確認してください。")
    folders = [brief.checked(root / name) for name in ("daily-notes", "daily-sync")]
    for folder in folders:
        folder.mkdir(exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        json.dump(config, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(f"daily.json を作成しました。集計開始日 {config['start']}（{timezone}）")


def draft(root: Path, day: date | None) -> dict:
    """Compute verifiable facts only. Blank interpretations must be filled by the writer."""
    config = brief.read(root / "daily.json")
    tz = ZoneInfo(config["timezone"])
    today = datetime.now(tz).date()
    day = day or today - brief.ONE
    if not date.fromisoformat(config["start"]) <= day <= today:
        raise ValueError(f"対象日は集計開始日から本日までです。初日の下書きは --date {today}")
    jobs = health.collect(root, tz, brief.checked, brief.read)
    records = jobs.records.get(day, [])
    facts = [[str(n), label] for label, n in sorted(jobs.finished.get(day, {}).items())]
    sources, work = [], []
    for folder, state, decision in records:
        gate = f"、事前条件 {decision}" if decision in ("pass", "fail") else ""
        work.append(f"{folder}　{state}{gate}")
        for name in ("job.json", "metrics.json", "comparison.json"):
            path = folder / name
            if brief.checked(root / path).is_file():
                sources.append([f"{folder.name} {name}", str(path)])
    note = {
        "date": str(day), "author": "diary", "title": "", "summary": "",
        "changed": {"before": "", "after": "", "reason": ""},
        "facts": facts or [["0", "この日に読み取れた終了記録"]],
        "work": work or [""], "lesson": ["", ""], "blocker": "", "next": "",
        "decisions": [], "resolved": {}, "sources": sources,
        "review": {key: {"status": "未確認", "reason": "確認記録がありません。"}
                   for key in layers.LAYERS},
        "alternative": {"idea": "", "main_gpu_hours": None, "other_gpu_hours": None},
    }
    if not brief.checked(root / "daily-sync" / f"{day}.json").exists():
        note["sync"] = {"observed_at": None, "last_success": None, "pending": None,
                        "approval": "unknown", "approval_observed_at": None,
                        "unmatched": None, "missing_results": None}
    return note


def incident(root: Path) -> None:
    """Check the offline incident against its fixture, including the expected missing days."""
    fixture = root / "examples" / "incident"
    expected = brief.read(fixture / "daily-sync/2026-10-05.json")
    if dispatch_guard.demo()["sync"] != expected:
        raise ValueError("投入判定と訓練用の観測記録が一致しません。")
    total, issues = brief.build(fixture)
    if total != 4 or issues != ["2026-10-03", "2026-10-04", "2026-10-05"]:
        raise ValueError(f"訓練データを確認してください。要確認日 {issues}")
    print("訓練成功。解説未着3日。examples/incident/reports/daily/index.html")


def main() -> int:
    root = repo_root()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    init = commands.add_parser("init", help="create daily.json once")
    init.add_argument("--title", default="コンペ実験ノート")
    init.add_argument("--timezone", default="Asia/Tokyo")
    init.add_argument("--start", type=date.fromisoformat, help="first day, default today")
    note = commands.add_parser("draft", help="print a draft for the writer to complete")
    note.add_argument("--date", type=date.fromisoformat, help="default yesterday, local date")
    daily = commands.add_parser("daily", help="render completed days, exit 2 for incomplete input")
    daily.add_argument("--today", action="store_true", help="use reports/preview/ including today")
    commands.add_parser("incident", help="rehearse a three-day absence and a scheduler outage")
    args = parser.parse_args()
    try:
        if args.action == "init":
            initialize(root, args.title, args.timezone, args.start)
        elif args.action == "incident":
            incident(root)
        elif not brief.checked(root / "daily.json").exists():
            parser.error("最初に python3 scripts/harness.py init を実行してください。")
        elif args.action == "draft":
            print(json.dumps(draft(root, args.date), ensure_ascii=False, indent=2))
        else:
            total, issues = brief.build(root, preview=args.today)
            if total:
                output = "preview" if args.today else "daily"
                print(f"日報 {total} 日分　reports/{output}/index.html")
            else:
                print("集計対象の完了日がありません。当日分は daily --today で確認できます。")
            if issues:
                print("入力を要確認", *issues)
                return 2
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
