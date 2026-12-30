"""Offline submission proposals. Never upload, reserve a slot, or imply authorization."""

from __future__ import annotations

import hashlib
import math
import re
from datetime import datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from experiment_lib import load_json, load_toml, repo_root, validate_env, validate_exp

JST = ZoneInfo("Asia/Tokyo")
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RuntimeError)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checked(path: Path) -> Path:
    require(path.resolve() == path and not path.is_symlink(), "リンクまたは不正なパス")
    return path


def instant(raw: str) -> datetime:
    dt = datetime.fromisoformat(raw)
    require(dt.tzinfo is not None, "日時には時差が必要")
    return dt.astimezone(JST)


def text(value) -> str:
    require(isinstance(value, str) and value.strip() and value.replace("　", " ").isprintable(), "必須項目を確認")
    return value.strip()


def number(value):
    require(type(value) in (int, float) and math.isfinite(value), "数値が不正")
    return value


def failure_reason(exc):
    if isinstance(exc, OSError):
        return "必要なファイルを読み取れない"
    if isinstance(exc, KeyError):
        return f"項目 {exc} が未設定"
    if not isinstance(exc, ValueError):
        return "入力形式を確認"
    return " ".join(str(exc).splitlines())[:120]


def fingerprint(method, value):
    value = text(value)
    if method == "notebook":
        require(re.fullmatch(r".+/v[1-9][0-9]*/.+", value), "履歴のノートブック版を確認")
        return value
    require(re.fullmatch(r"[0-9a-fA-F]{64}", value), "SHA-256 が不正")
    return value.lower()


def window(cfg, snapshot, now):
    """Use the official remaining allowance. Subtract only unaccounted reservations."""
    observed = instant(snapshot["observed_at"])
    require(observed <= now, "観測が未来")
    if cfg["reset_jst"] == "explicit":
        reset = instant(snapshot["next_reset"])
    else:
        clock = time.fromisoformat(cfg["reset_jst"])
        require(clock.tzinfo is None, "reset_jst は日本時間で指定")
        reset = datetime.combine(observed.date(), clock, JST)
        if reset <= observed:
            reset += timedelta(days=1)
    deadline = instant(cfg["deadline"])
    require(now < deadline, "提出締切を経過")
    require(now < reset, "提出枠の更新を通過。残枠と履歴を再取得")
    require(snapshot["reconciled"] is True, "提出履歴が未照合")
    used, remaining, reserved = (snapshot[k] for k in ("used", "remaining", "reserved"))
    limit = cfg["daily_limit"]
    require(all(type(n) is int and n >= 0 for n in (limit, used, remaining, reserved))
            and limit > 0 and used + remaining <= limit and reserved <= remaining,
            "規約上限・使用数・公式残枠・予約数を再照合")
    return observed, reset, deadline, remaining - reserved


def run_record(folder: Path):
    env, exp, run = folder.parts[-3:]
    validate_env(env)
    validate_exp(exp)
    require(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", run), "run ID が不正")
    job = load_json(checked(folder / "job.json"))
    require((job["environment"], job["experiment"], job["run_id"]) == (env, exp, run),
            "run と終了記録が不一致")
    if job["state"] != "completed" or type(job["returncode"]) is not int or job["returncode"]:
        return None
    metrics = load_json(checked(folder / "metrics.json"))
    require(all(metrics.get(key, job[key]) == job[key]
                for key in ("experiment", "environment", "run_id")), "指標の run が不一致")
    return job, metrics


def rank_case(root, folder, record, cfg, candidate):
    job, metrics = record
    require(job.get("decision") == "pass", "事前条件が未達")
    rule = load_json(checked(folder / "evaluation.json"))
    metric, direction = text(cfg["metric"]), cfg["direction"]
    for key in ("dataset", "split", "truth", "evaluator", "metric"):
        text(rule[key])
    require(direction in ("minimize", "maximize") and rule["direction"] == direction,
            "評価方向が不一致")

    def score_of(doc):
        value = number(doc["metrics"][metric])
        if metric != rule["metric"]:
            # A full-set total may be compared using a paired mean over fixed units.
            require(cfg.get("unit_mean_metric") == rule["metric"] and
                    rule["aggregation"] == "mean" and type(rule["n_units"]) is int and
                    rule["n_units"] > 0 and
                    math.isclose(value, number(doc["metrics"][rule["metric"]]) * rule["n_units"],
                                 rel_tol=1e-12, abs_tol=1e-12), "評価条件と比較指標が不一致")
        return value

    score = score_of(metrics)
    others = []
    for path in (root / "runs").glob("*/*/*/evaluation.json"):
        if path.parent == folder or load_json(checked(path)) != rule:
            continue
        previous = run_record(path.parent)
        if previous:
            others.append((score_of(previous[1]),
                           path.parent.relative_to(root / "runs").as_posix()))
    require(others, "同条件の過去結果なし。初回は検証目的を検討")
    best, name = (min if direction == "minimize" else max)(others)
    gain = Decimal(str(score)) - Decimal(str(best))
    if direction == "minimize":
        gain = -gain
    minimum = Decimal(str(number(cfg.get("minimum_gain", 0))))
    require(minimum >= 0 and gain > 0 and gain >= minimum, "同条件の過去最良を必要幅で更新せず")
    return (f"順位改善 {metric}　過去最良 {name} {best} → {score}　"
            f"改善幅 {gain:.8g}　{text(candidate['rank_reason'])}")


def identity(root, method, candidate, metrics):
    require(candidate["validated"] is True, "競技固有の形式・実行条件が未確認")
    if method == "notebook":
        version = text(candidate["version"])
        require(type(candidate["version_number"]) is int and candidate["version_number"] > 0,
                "ノートブックの版を固定")
        output = text(candidate["output"])
        return fingerprint(method, f"{version}/v{candidate['version_number']}/{output}")
    relative = Path(text(candidate["artifact"]))
    require(not relative.is_absolute() and ".." not in relative.parts and
            (relative.is_relative_to("submissions") or
             relative.is_relative_to(Path("runs") / candidate["run"] / "artifacts")),
            "提出物は submissions または対象 run の artifacts 内に置く")
    path = checked(root / relative)
    require(path.is_file() and path.stat().st_size > 0, "提出物が未作成または空")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    require(digest == fingerprint(method, candidate["sha256"]) == metrics.get("submission_sha256", digest),
            "検証後に提出物が変更された")
    if method == "agent":
        text(candidate["replacement"])
    return digest


def proposal(root, cfg, item, seen, start, cutoff):
    name = text(item["run"])
    require(len(name.split("/")) == 3 and not Path(name).is_absolute()
            and not {"", ".", ".."}.intersection(name.split("/")), "run の指定が不正")
    folder = checked(root / "runs" / name)
    record = run_record(folder)
    require(record, "run が未完了")
    version = identity(root, cfg["method"], item, record[1])
    require(version not in seen, "提出済み・処理中・予約済みの版と重複")
    minutes = number(item["minutes"])
    require(minutes > 0, "準備から受付までの所要時間を確認")
    duration = timedelta(minutes=minutes)
    finish = start + duration
    require(finish < cutoff, "余裕を含む完了見込みが期限に間に合わない")
    if item["purpose"] == "rank":
        reason = rank_case(root, folder, record, cfg, item)
    else:
        require(item["purpose"] == "validation", "提出目的が不明")
        reason = (f"検証　{text(item['hypothesis'])}　予想 {text(item['expected'])}　"
                  f"結果の扱い {text(item['action'])}")
    if cfg["method"] == "agent":
        reason += f"　入替 {item['replacement']}"
    label = version if cfg["method"] == "notebook" else version[:12]
    line = (f"提案 {name} ({label})　{reason}　1枠　完了見込み {finish:%m/%d %H:%M:%S}　"
            f"遅くとも {cutoff-duration:%m/%d %H:%M:%S} より前に着手")
    return line, finish, version


def review(root: Path, now: datetime) -> list[str]:
    """Check candidates in priority order. Invalid observations never produce a proposal."""
    try:
        require(now.tzinfo is not None, "現在時刻に時差が必要")
        now = now.astimezone(JST)
        config = checked(root / "configs/default.toml")
        settings = load_toml(config) if config.exists() else {}
        if "submission" not in settings:
            return ["提出条件は未設定。docs/submission.md を確認"]
        cfg = settings["submission"]
        slug = text(settings["project"]["competition"])
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", slug)
                and not slug.startswith("replace-"), "競技名を確認")
        path = checked(root / "submissions/review.json")
        require(path.is_file(), "submissions/review.json に公式残枠と履歴の記録が必要")
        data = load_json(path)
        require(slug == data["competition"] and cfg["method"] == data["method"]
                and cfg["method"] in ("file", "notebook", "agent"), "競技名・提出方式を確認")
        obs, reset, deadline, slots = window(cfg, data, now)
        lines = [f"{slug} / {cfg['method']}　{obs:%m/%d %H:%M} 観測　"
                 f"残り {data['remaining']} / {cfg['daily_limit']} 枠（別途予約 {data['reserved']}）"
                 f"　更新 {reset:%Y-%m-%d %H:%M}　締切 {deadline:%Y-%m-%d %H:%M} JST"]
        require(isinstance(data["submitted"], list) and isinstance(data["candidates"], list),
                "提出履歴・候補一覧を確認")
        seen = {fingerprint(cfg["method"], value) for value in data["submitted"]}
        if now - obs > timedelta(minutes=number(cfg.get("max_age_minutes", 15))):
            return [*lines, "保留　残枠と提出履歴の再取得が必要"]
        if not data["candidates"]:
            return [*lines, "未提出の候補なし"]
        start = now
        for position, item in enumerate(data["candidates"], 1):
            try:
                require(slots > 0, "予約を除く残枠なし")
                line, finish, version = proposal(root, cfg, item, seen, start, min(reset, deadline))
                lines.append(f"{line}　提案後の空き {slots-1} 枠")
                slots -= 1
                start = finish
                seen.add(version)
            except ERRORS as exc:
                name = item.get("run") if isinstance(item, dict) else None
                if not isinstance(name, str) or not re.fullmatch(r"[mlg]/exp[0-9]+[mlg]?/[a-zA-Z0-9_.-]+", name):
                    name = f"候補{position}"
                lines.append(f"保留 {name}　{failure_reason(exc)}")
        return lines
    except ERRORS as exc:
        return [f"提出提案を保留　設定・観測を確認 ({failure_reason(exc)})"]


if __name__ == "__main__":
    print(*review(repo_root(), datetime.now(JST)), sep="\n")
