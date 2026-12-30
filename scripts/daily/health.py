"""Report observations as of the close of each day. No scheduler operations."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from html import escape

APPROVAL = {"ok": "観測時に有効", "stale": "観測が古い", "unavailable": "読取不能",
            "stopped": "中止", "expired": "失効", "unknown": "未確認"}
ERRORS = (OSError, ValueError, TypeError, OverflowError, RecursionError)


def timestamp(value, tz):
    if not isinstance(value, str):
        raise ValueError("日時が不正です")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("日時に時差がありません")
    return dt.astimezone(tz)


@dataclass
class Jobs:
    finished: dict = field(default_factory=lambda: defaultdict(Counter))
    records: dict = field(default_factory=lambda: defaultdict(list))
    # Only retain cross-midnight attempts and those with no known finish.
    open_periods: list = field(default_factory=list)
    errors: int = 0
    earliest: date | None = None

    def record(self, stamp):
        if self.earliest is None or stamp.date() < self.earliest:
            self.earliest = stamp.date()

    def open_on(self, day):
        return [start for start, end in self.open_periods
                if start.date() <= day and (end is None or day < end)]


def finished_state(job, path, read):
    code = job.get("returncode", job.get("exit_code"))
    if job.get("state") == "failed" or (type(code) is int and code != 0):
        return "失敗"
    if type(code) is int and code == 0 and job.get("state") in (None, "completed"):
        try:
            metrics = read(path.with_name("metrics.json"))
        except ERRORS:
            return "要照合"
        scores = metrics.get("metrics") or metrics.get("primary")
        if isinstance(scores, dict) and scores:
            return "完走・指標あり"
    return "要照合"


def collect(project, tz, checked, read):
    result, seen = Jobs(), set()
    for folder in ("runs", "results"):
        base = checked(project / folder)
        for pattern in ("exp*/*/job.json", "*/exp*/*/job.json"):
            for path in sorted(base.glob(pattern)):
                key = path.relative_to(base)
                if key in seen:
                    continue
                try:
                    job = read(path)
                    if job.get("apiVersion") == "batch/v1" and job.get("kind") == "Job":
                        continue
                    seen.add(key)
                    start = timestamp(job["started_at"], tz) if job.get("started_at") else None
                    if start:
                        result.record(start)
                    ended = job.get("finished_at") or job.get("ended_at")
                    if not ended:
                        if start:
                            result.open_periods.append((start, None))
                        if not start or job.get("state") in ("failed", "completed"):
                            result.errors += 1
                        continue
                    try:
                        finish = timestamp(ended, tz)
                        if start and finish < start:
                            raise ValueError("終了が開始より前です")
                    except ERRORS:
                        if start:
                            result.open_periods.append((start, None))
                        raise
                    result.record(finish)
                    if start and start.date() < finish.date():
                        result.open_periods.append((start, finish.date()))
                    state = finished_state(job, path, read)
                    result.finished[finish.date()][state] += 1
                    result.records[finish.date()].append(
                        (path.parent.relative_to(project), state, job.get("decision"))
                    )
                except ERRORS:
                    result.errors += 1
    return result


def validate(sync, day, tz):
    if not isinstance(sync, dict) or not {"observed_at", "last_success", "pending"} <= sync.keys():
        raise ValueError("同期の必須項目なし")
    observed = timestamp(sync["observed_at"], tz) if sync["observed_at"] is not None else None
    last = timestamp(sync["last_success"], tz) if sync["last_success"] is not None else None
    approval = sync.get("approval", "unknown")
    if (observed and observed.date() != day) or (last and (not observed or last > observed)):
        raise ValueError("同期時刻が対象日と不整合")
    if approval not in APPROVAL:
        raise ValueError("承認状態が不正")
    approved_at = timestamp(sync["approval_observed_at"], tz) if sync.get("approval_observed_at") is not None else None
    if approved_at and (not observed or approved_at > observed):
        raise ValueError("承認の観測時刻が不正です")
    if approval == "ok":
        if not approved_at:
            approval = "unknown"
        elif observed - approved_at >= timedelta(minutes=15):
            approval = "stale"
    if sync.get("board_ok") is not None and type(sync["board_ok"]) is not bool:
        raise ValueError("看板同期の成否が不正です")
    for key in ("pending", "unmatched", "missing_results"):
        value = sync.get(key)
        if value is not None and (type(value) is not int or value < 0 or not observed):
            raise ValueError("観測数が不正")
    reasons = sync.get("hold_reasons", [])
    if not isinstance(reasons, list) or not all(isinstance(s, str) and s.strip() for s in reasons):
        raise ValueError("保留理由が不正")
    return observed, last, approved_at, approval, reasons


def render(jobs, sync, day, tz, simulation=False):
    """Keep missing telemetry visible even if the narrative is malformed."""
    warnings = []
    try:
        observed, last, approved_at, approval, reasons = validate(sync, day, tz)
        if sync.get("board_ok") is False:
            sync = {**sync, "pending": None}
        if sync.get("approval") == "ok" and approval != "ok":
            warnings.append("有効との記載に対し、承認の観測が古いか記録がありません。")
    except ERRORS:
        warnings.append("同期情報がないか、形式が不正です。")
        sync, observed, last, approved_at, approval, reasons = {}, None, None, None, "unknown", []
    open_jobs = jobs.open_on(day)
    ends = jobs.finished.get(day, {})
    found = jobs.earliest is not None and jobs.earliest <= day

    def n(key):
        return f"{sync[key]} 件" if sync.get(key) is not None else "未確認"

    def fmt(stamp):
        return stamp.strftime("%Y-%m-%d %H:%M") if stamp else "未確認"

    flags = []
    if approval != "ok":
        flags.append("承認源 " + APPROVAL[approval])
    if sync.get("board_ok") is False:
        flags.append("看板の同期失敗")
    elif not last or observed - last >= timedelta(days=1):
        flags.append("同期を要確認")
    if open_jobs:
        flags.append(f"終了記録なし {len(open_jobs)} 件")
    for key, label in (("pending", "未反映"), ("unmatched", "受理未照合"), ("missing_results", "集計漏れ")):
        if sync.get(key):
            flags.append(label + " " + n(key))
    if ends.get("要照合") or jobs.errors:
        flags.append("実行記録を要照合")
    if reasons:
        flags.append("新規投入を保留")
    unknown = any(sync.get(k) is None for k in ("pending", "unmatched", "missing_results"))
    if not flags and (unknown or not found):
        flags.append("一部未確認")
    heading = "　／　".join(flags) or "観測時点で警告なし"
    line = "　／　".join(f"{k} {v} 件" for k, v in ends.items()) or "当日の終了記録なし"
    open_count = f"{len(open_jobs)} 件" if found else "未確認（実行記録なし）"
    oldest = "　最古の開始 " + fmt(min(open_jobs)) if open_jobs else ""
    detail = "".join(f"<p>{escape(reason)}</p>" for reason in reasons)
    if simulation and type(sync.get("new_submissions")) is int and type(sync.get("local_analysis")) is bool:
        analysis = "継続可" if sync["local_analysis"] else "保留"
        detail += f'<p><b>模擬結果　新規投入 {sync["new_submissions"]} 件　／　手元の分析 {analysis}</b></p>'
    kind = "attention" if flags else "quiet"
    body = f"""<aside class="health {kind}"><b>同期と実行状況</b>　{heading}
    <p>看板の最終同期成功 {fmt(last)}　／　未反映 {n('pending')}</p>
    <p>承認源 {APPROVAL[approval]}　／　最終読取成功 {fmt(approved_at)}</p>
    <p>受理未照合 {n('unmatched')}　／　集計漏れ {n('missing_results')}　／　観測 {fmt(observed)}</p>
    <p>開始済み・終了記録なし {open_count}{oldest}</p>
    <p>{line}　／　全期間の読取・日時不明 {jobs.errors} 件</p>{detail}</aside>"""
    return body, warnings
