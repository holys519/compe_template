"""Render today's five checks and carry unresolved risks across daily notes."""

from html import escape
from math import isfinite
from unicodedata import normalize


LAYERS = {"data": "データと対象範囲", "metric": "評価と公平性", "alternative": "別の解法",
          "challenge": "独立した反証", "delivery": "提出と実行環境"}
STYLE = {"確認済": "good", "要注意": "warn", "未確認": "muted"}


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _link(source_link, path):
    try:
        return source_link(path) if _text(path) else None
    except (OSError, ValueError, RuntimeError):
        return None


def _proof(entry, author, main_links, source_link):
    reviewer = _text(entry.get("reviewer"))
    if not reviewer or not author or normalize("NFKC", reviewer).casefold() == author:
        raise ValueError("書き手と異なる確認者が必要です。")
    link = _link(source_link, entry.get("evidence"))
    if not link:
        raise ValueError("確認に使った根拠を参照できません。")
    if not main_links or None in main_links or link in main_links:
        raise ValueError("本文と別の根拠を確認できません。")
    return f'　{escape(reviewer)}の<a href="{link}">確認資料</a>'


def _alternative(note, warnings):
    data = note.get("alternative")
    if not isinstance(data, dict):
        data = {}
    idea = _text(data.get("idea"))
    if note and not idea:
        warnings.append("当日の別解案が未記入です。")
    hours = []
    for field in ("main_gpu_hours", "other_gpu_hours"):
        value = data.get(field)
        try:
            valid = type(value) in (int, float) and value >= 0 and isfinite(value)
        except OverflowError:
            valid = False
        if not valid:
            if note and (field not in data or value is not None):
                warnings.append(f"{field} は非負の数か null で記録してください。")
            value = None
        hours.append(value)
    main, other = hours
    display = ["未確認" if x is None else f"{x:g}" for x in hours]
    ratio = "未確認"
    if None not in hours:
        scale = max(main, other)
        if not scale:
            ratio = "実消費なし"
        else:
            ratio = f"{(other / scale) / (main / scale + other / scale):.1%}"
    return (f'<h3>今日の別解案</h3><p>{escape(idea) or "未確認"}</p>'
            f'<p>実消費（GPU時間）　主力 {display[0]}　別解 {display[1]}　別解の割合 {ratio}</p>')


def render(note, previous_state, day, source_link):
    """Return HTML, a new state and warnings. source_link returns a safe escaped URL or None."""
    warnings, changed, unchanged = [], [], []
    author = normalize("NFKC", _text(note.get("author"))).casefold()
    sources = note.get("sources")
    main_links = {_link(source_link, pair[1]) if isinstance(pair, list) and len(pair) == 2 else None
                  for pair in sources} if isinstance(sources, list) else set()
    reviews = note.get("review", {})
    if not isinstance(reviews, dict):
        warnings.append("点検欄の形式を確認してください。")
        reviews = {}
    if reviews.keys() - LAYERS.keys():
        warnings.append("対象外の点検項目があります。")

    state = {}
    for key, label in LAYERS.items():
        previous = previous_state.get(key, {})
        pending = previous.get("pending", {}).copy()
        entry = reviews.get(key, {"status": "未確認", "reason": "確認記録がありません。"})
        if isinstance(entry, list) and len(entry) == 2:  # Legacy status and reason.
            entry = dict(status=entry[0], reason=entry[1])
        if not isinstance(entry, dict):
            entry = {}
        status = _text(entry.get("status"))
        reason = _text(entry.get("reason"))
        detail = ""
        try:
            if status not in STYLE or not reason:
                raise ValueError("点検状態または理由の形式が不正です。")
            if status == "確認済":
                detail = _proof(entry, author, main_links, source_link)
                resolved = entry.get("resolves", [])
                if not isinstance(resolved, list) or any(_text(i) not in pending for i in resolved):
                    raise ValueError("解消対象の注意IDが登録されていません。")
                for issue in resolved:
                    pending.pop(_text(issue), None)
                    detail += f"　{escape(issue)} を解消"
            elif status == "要注意":
                issue = _text(entry.get("id")) or f"{key}-{day}"
                since = pending[issue][0] if issue in pending else str(day)
                pending[issue] = (since, reason)
                reason = ""
            if status != "確認済" and entry.get("resolves"):
                raise ValueError("解消には独立した確認が必要です。")
        except ValueError as exc:
            warnings.append(f"{label}　{exc}")
            status, detail = "未確認", f"　{exc}"

        for issue, (since, why) in pending.items():
            detail += f'<p><b>{escape(issue)}</b>　{since} から　{escape(why)}</p>'
        if pending:
            status = "要注意"
        state[key] = {"status": status, "pending": pending}
        group = unchanged if state[key] == previous else changed
        group.append(f'<li><strong>{label}</strong><span class="{STYLE[status]}">{status}</span>'
                     f'<div>{escape(reason)}{detail}</div></li>')

    count = sum(len(layer["pending"]) for layer in state.values())
    html = f'<section><h2>見落としの点検</h2><p>未解消の注意 {count} 件</p>'
    if changed:
        html += '<ul class="checks">' + "".join(changed) + "</ul>"
    if unchanged:
        html += (f'<details><summary>状態が同じ {len(unchanged)} 項目</summary>'
                 '<ul class="checks">' + "".join(unchanged) + "</ul></details>")
    return html + _alternative(note, warnings) + "</section>", state, warnings
