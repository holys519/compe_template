"""Replay daily decisions for display. These records cannot authorize execution."""

from datetime import date, datetime, time, timedelta
from html import escape


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("判断依頼に空の項目があります")
    return value.strip()


def _due(value, sample, tz):
    if value is None and sample:
        return None
    text = _text(value)
    try:
        stamp = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
        if stamp.tzinfo is None:
            raise ValueError
        return stamp.astimezone(tz)
    except (ValueError, OverflowError) as exc:
        raise ValueError("期限には時差付きのISO日時が必要です") from exc


def _request(item, old, day, tz, sample):
    revision = item.get("revision", 1)
    if type(revision) is not int or revision != old.get("revision", 0) + 1:
        raise ValueError("判断IDの重複、または改訂番号が連続していません")
    priority = item.get("priority", 2)
    if type(priority) is not int or priority not in (1, 2, 3):
        raise ValueError("判断の優先度は1〜3で指定してください")
    kind = item.get("kind", old.get("kind", "decision"))
    if kind not in ("decision", "extension") or kind != old.get("kind", kind):
        raise ValueError("判断の種類が不正です")
    if not isinstance(item.get("blocks"), list) or (kind == "extension" and not item["blocks"]):
        raise ValueError("停止対象は計画IDの配列で指定してください")
    blocks = list(dict.fromkeys(_text(plan) for plan in item["blocks"]))
    if "due" not in item:
        raise ValueError("判断期限がありません")
    due = _due(item["due"], sample, tz)
    fields = {key: _text(item.get(key)) for key in ("id", "question", "options", "recommend", "fallback")}
    return dict(fields, revision=revision, priority=priority, kind=kind, blocks=blocks,
                due=due.isoformat() if due else None, since=old.get("since", day.isoformat()),
                updated=day.isoformat())


def _card(item, day, versions):
    age = (day - date.fromisoformat(item["since"])).days
    due = item["due"].replace("T", " ") if item["due"] else "不明"
    flag = '<strong class="warn">期限超過</strong>　' if item["overdue"] else ""
    plans = "、".join(escape(plan) for plan in item["blocks"]) or "なし"
    history = ""
    if len(versions) > 1:
        links = "".join(f'<li><a href="{v["updated"]}.html">{v["updated"]} 第{v["revision"]}版</a>'
                        f'　{escape(v["recommend"])}</li>' for v in versions[:-1])
        history = f'<details><summary>以前の判断依頼と推奨</summary><ul>{links}</ul></details>'
    return f"""<article class="ask">
        <div class="kicker">{flag}{escape(item["id"])}　第{item["revision"]}版　／　優先度{item["priority"]}　／　{age} 日経過</div>
        <h3>{escape(item["question"])}</h3><p>期限　{due}　／　保留中の計画　{plans}</p>
        <p>{escape(item["options"])}</p><p><b>推奨</b>　{escape(item["recommend"])}</p>
        <p><b>返答がない場合</b>　{escape(item["fallback"])}</p>{history}</article>"""


def render(note, previous_state, day, tz, source_link, sample=False):
    """Return the day's HTML, updated ledger and warnings, leaving prior state intact."""
    changes, resolutions = note.get("decisions", []), note.get("resolved", {})
    if not isinstance(changes, list) or not isinstance(resolutions, dict):
        raise ValueError("判断依頼または解決記録の形式が不正です")
    pending = previous_state.get("pending", {}).copy()
    history = previous_state.get("history", {}).copy()
    warnings, answered, updated = [], [], set()
    for key, reply in resolutions.items():
        if key not in pending:
            raise ValueError("未登録または解決済みの判断IDです")
        if not isinstance(reply, dict) or reply.get("by") != "human":
            warnings.append(f"{key} は人間の回答が未確認のため保留しました。")
            continue
        evidence = reply.get("evidence")
        link = source_link(evidence) if isinstance(evidence, str) and evidence.strip() else None
        if not link:
            warnings.append(f"{key} は回答の根拠が見つからないため保留しました。")
            continue
        decision = escape(_text(reply.get("decision")))
        question = pending.pop(key)
        answered.append(f'<p>{escape(key)}　{escape(question["question"])}'
                        f'　{decision}　<a href="{link}">人間の回答記録</a></p>')

    for item in changes:
        if not isinstance(item, dict):
            raise ValueError("判断依頼はオブジェクトで指定してください")
        key = _text(item.get("id"))
        if key in updated or key in resolutions or (key in history and key not in pending):
            raise ValueError("判断IDの重複または解決済みIDの再使用です")
        pending[key] = _request(item, pending.get(key, {}), day, tz, sample)
        history[key] = [*history.get(key, []), pending[key]]
        updated.add(key)
    if sum(item["kind"] == "extension" for item in pending.values()) > 1:
        raise ValueError("方針延長は同じ判断IDの改訂で対象計画を1件にまとめてください")

    # The report covers events before the next local midnight.
    cutoff = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)
    ranked = []
    for item in pending.values():
        due = _due(item["due"], sample, tz)
        ranked.append(dict(item, overdue=due is not None and due.timestamp() < cutoff.timestamp()))
    ranked.sort(key=lambda q: (not q["overdue"], q["priority"], q["since"]))
    cards = [_card(q, day, history[q["id"]]) for q in ranked]
    parts = []
    if sample and (cards or answered):
        parts.append("<p>当時の判断を再現した例です。現在の依頼ではありません。</p>")
    if not note:
        parts.append("<p>新しい判断依頼の有無は未確認です。</p>")
    elif not cards:
        parts.append("<p>この日の記録では未回答の判断依頼はありません。</p>")
    parts.extend(cards[:3])
    if len(cards) > 3:
        parts.append(f'<details><summary>ほか {len(cards)-3} 件の未決事項</summary>'
                     + "".join(cards[3:]) + "</details>")
    if answered:
        parts.append("<h3>解決した判断</h3>" + "".join(answered))
    state = {"pending": {q["id"]: q for q in ranked}, "history": history}
    return "".join(parts), state, warnings
