"""Local, offline competition diary. Run after the agent has written its daily note."""

import json
import math
import os
import uuid
from functools import partial
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

from . import decisions, health, layers

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MARK = "<!doctype html>\n<!-- competition-daily-v1 -->"

ONE = timedelta(days=1)


def checked(path):
    path = Path(path).absolute()
    if path.resolve() != path or not path.is_relative_to(ROOT):
        raise ValueError(f"作業範囲かリンクを確認してください  {path.name}")
    return path


def save(path, content):
    """Atomic replacement only of our own generated pages."""
    path = checked(path)
    if path.exists():
        with path.open(encoding="utf-8") as f:
            if f.read(len(MARK)) != MARK:
                raise ValueError(f"既存の別ファイルを保護  {path.name}")
        if path.read_text(encoding="utf-8") == content:
            return
    tmp = checked(path.with_name(f".{uuid.uuid4().hex}.part"))
    with tmp.open("x", encoding="utf-8") as f:
        f.write(content)
    os.replace(checked(tmp), checked(path))


def read(path):
    obj = json.loads(checked(path).read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise ValueError(path.name)
    json.dumps(obj, ensure_ascii=False).encode("utf-8")  # Reject isolated UTF-16 surrogates.
    return obj


def e(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("解説に空の項目があります")
    return escape(value)


def job_counts(project, tz):
    """Retain the original totals API for callers that only need completions."""
    jobs = health.collect(project, tz, checked, read)
    return jobs.finished, jobs.errors


def source_link(project, out, name):
    if not isinstance(name, str) or not name.strip() or Path(name).is_absolute():
        return None
    try:
        path = checked(Path(os.path.normpath(project / name)))
        if (not path.is_file() or path.suffix not in (".md", ".json", ".csv", ".html", ".py")
                or any(part.startswith(".") for part in path.relative_to(ROOT).parts)):
            return None
        return escape(quote(os.path.relpath(path, out)))
    except (OSError, ValueError, RuntimeError):
        return None


def changed(note):
    item = note.get("changed")
    if item == "変更なし":
        return '<div class="change"><b>昨日からの判断</b>　変更なし</div>'
    if not isinstance(item, dict):
        raise ValueError("changed")
    return (f'<div class="change"><b>昨日からの判断</b>　{e(item["before"])} → '
            f'{e(item["after"])}<p>{e(item["reason"])}</p></div>')


def narrative(note, day, link, warnings):
    if (note["date"] != str(day) or not isinstance(note["work"], list) or not note["work"]
            or not isinstance(note["facts"], list) or not 1 <= len(note["facts"]) <= 3
            or not isinstance(note["lesson"], list) or len(note["lesson"]) != 2
            or not isinstance(note["sources"], list) or not note["sources"]):
        raise ValueError("note")
    e(note["title"])
    e(note["author"])
    summary = e(note["summary"])
    refs = []
    for pair in note["sources"]:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("sources")
        title, name = pair
        href = link(name)
        if href:
            refs.append(f'<li><a href="{href}">{e(title)}</a></li>')
        else:
            refs.append(f'<li>{e(title)}　<strong class="warn">リンク切れ・参照不可</strong></li>')
            warnings.append("参照できない根拠資料があります。")
    if any(not isinstance(pair, list) or len(pair) != 2 for pair in note["facts"]):
        raise ValueError("facts")
    facts = "".join(f'<div><b>{e(v)}</b><span>{e(k)}</span></div>' for v, k in note["facts"])
    work = "".join(f'<li>{e(item)}</li>' for item in note["work"])
    body = f"""<div class="columns"><section><h2>今日やったこと</h2><ol>{work}</ol></section>
      <section class="lesson"><div class="kicker">今日の解説</div><h2>{e(note['lesson'][0])}</h2>
      <p>{e(note['lesson'][1])}</p></section></div>
      <section class="focus"><h2>いま詰まっていること</h2><p>{e(note['blocker'])}</p>
      <h3>次に進めること</h3><p>{e(note['next'])}</p></section>"""
    return note["title"], summary, changed(note), facts, body, "".join(refs)


def layout(title, config, body):
    style = (HERE / "brief.css").read_text(encoding="utf-8")
    banner = "過去の記録から再構成" if config.get("sample") else "実験日報"
    if config.get("preview"):
        banner = "当日プレビュー・期限は日末基準"
    if config.get("simulation"):
        banner = "合成データによる障害テスト"
    return f"""{MARK}
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>{e(title)} ｜ {e(config['title'])}</title><style>{style}</style></head>
<body><main><header><a href="index.html"><i></i>{e(config['title'])}</a><span>{banner}　/　{e(config['timezone'])}</span></header>
{body}
<footer><a href="index.html">日報一覧に戻る</a><span>ローカル資料　・　このページから実験や承認は実行されません</span></footer>
</main></body></html>
"""


def history(items):
    return "".join(f'<li><a href="{day}.html"><time>{day}</time><span>{e(title)}</span><b>›</b></a></li>'
                   for day, title in reversed(items))


# Bad input on one day must not discard the other days or the last known ledger.
INPUT_ERRORS = (ValueError, KeyError, TypeError, AttributeError, IndexError,
                OverflowError, RecursionError, OSError, RuntimeError)


def get_note(project, day, link, warnings):
    missing = False
    raw = {}
    try:
        path = checked(project / "daily-notes" / f"{day}.json")
        missing = not path.exists()
        if not missing:
            raw = read(path)
            return raw, raw.get("sync"), narrative(raw, day, link, warnings)
    except INPUT_ERRORS:
        pass
    title = "解説が届いていません" if missing else "日報の形式エラー"
    warnings.append("解説未着" if missing else "形式エラー。日付、判断の変化、解説の必須項目を確認してください。")
    summary = "当日の判断は未確認です。前回までの未決事項を引き継ぎます。"
    sync = raw.get("sync") if raw.get("date") == str(day) else None
    return {}, sync, (title, summary, "", "", "", "")


def comparisons(project, jobs, day, link, warnings):
    """Include per-unit trade-offs even when the writer or the board is offline."""
    items = []
    for folder, state, _ in jobs.records.get(day, []):
        try:
            relative = str(folder / "comparison.json")
            path = checked(project / relative)
            if not path.exists():
                continue
            row = read(path)
            counts = [row[k] for k in ("improved", "worsened", "unchanged")]
            before, after = row["baseline_score"], row["candidate_score"]
            url = link(relative)
            if (not url or state != "完走・指標あり"
                    or row["candidate"] != "/".join(folder.parts[1:])
                    or row["direction"] not in ("maximize", "minimize")
                    or not all(type(n) is int and n >= 0 for n in counts)
                    or type(row["n"]) is not int or sum(counts) != row["n"] or not sum(counts)
                    or not all(type(x) in (int, float) and math.isfinite(x) for x in (before, after))):
                raise ValueError("comparison")
            better = "小さいほど良い" if row["direction"] == "minimize" else "大きいほど良い"
            items.append(
                f'<li><a href="{url}">{e(row["baseline"])} → {e(row["candidate"])}</a>'
                f'<br>{e(row["metric"])}（{better}）　{before:.6g} → {after:.6g}'
                f'<br>改善 {counts[0]} 件　／　悪化 {counts[1]} 件　／　不変 {counts[2]} 件</li>'
            )
        except INPUT_ERRORS:
            warnings.append(f"{folder} の比較結果を確認できません。")
    if not items:
        return ""
    visible = "<ul>" + "".join(items[:3]) + "</ul>"
    if len(items) > 3:
        visible += (f"<details><summary>ほか {len(items) - 3} 件の比較</summary><ul>"
                    + "".join(items[3:]) + "</ul></details>")
    return (f'<section><h2>終了した実験の比較</h2>{visible}'
            '<p>同じ評価単位で集計した差です。主力を替える判断は別に記録します。</p></section>')


def render_day(project, out, config, day, tz, jobs, prior, ledger, checks):
    warnings = []
    link = partial(source_link, project, out)
    note, sync, pieces = get_note(project, day, link, warnings)
    title, summary, delta, facts, body, refs = pieces
    # A machine snapshot can report the incident even when no writer is available.
    try:
        snapshot = checked(project / "daily-sync" / f"{day}.json")
        if snapshot.exists():
            sync = read(snapshot)
    except INPUT_ERRORS:
        sync = None
    status, errors = health.render(jobs, sync, day, tz, config.get("simulation", False))
    warnings.extend(errors)
    sample = config.get("sample", False)
    try:
        cards, ledger, errors = decisions.render(note, ledger, day, tz, link, sample)
    except INPUT_ERRORS:
        cards, ledger, errors = decisions.render({}, ledger, day, tz, link, sample)
        warnings.append("判断依頼の形式エラー。昨日までの依頼を保持しました。")
    warnings.extend(errors)
    try:
        review, checks, errors = layers.render(note, checks, day, link)
    except INPUT_ERRORS:
        review, checks, errors = layers.render({}, checks, day, link)
        warnings.append("点検欄の形式エラー。未解消の注意を保持しました。")
    warnings.extend(errors)
    results = comparisons(project, jobs, day, link, warnings)
    notices = ""
    if warnings:
        detail = "".join(f"<li>{e(w)}</li>" for w in dict.fromkeys(warnings))
        notices = f'<aside class="problem"><b>入力を要確認</b><ul>{detail}</ul></aside>'

    pending = ledger["pending"]
    risks = sum(len(layer["pending"]) for layer in checks.values())
    prev = f'<a href="{prior[-1][0]}.html">← 前日</a>' if prior else "<span>初日</span>"
    html = f"""<nav>{prev}<time>{day:%Y.%m.%d}</time><a href="index.html">一覧へ →</a></nav>
      <section class="lead"><div class="kicker">今日の結論</div><h1>{e(title)}</h1>
      <p>{summary}</p>{delta}</section>{notices}"""
    if facts:
        html += f'<div class="facts">{facts}</div>'
    html += f"""{status}<section class="decision" id="decisions">
      <h2>判断してほしいこと <small>{len(pending)} 件</small></h2>{cards}</section>
      {results}{body}{review}"""
    if refs:
        html += f'<section><h2>根拠資料</h2><ul>{refs}</ul></section>'
    if prior:
        html += f'<section><h2>ここまでの流れ</h2><ul class="history">{history(prior[-7:])}</ul></section>'

    top = ""
    if pending:
        item = next(iter(pending.values()))
        plans = "、".join(e(p) for p in item["blocks"]) or "なし"
        flag = "期限超過　" if item["overdue"] else ""
        top = (f'<p><a href="{day}.html#decisions"><b>最初の判断　{flag}{e(item["question"])}</b></a></p>'
               f'<p>保留中の計画　{plans}　／　依頼の最終更新 {item["updated"]}</p>'
               f'<p><b>返答がない場合</b>　{e(item["fallback"])}</p>')
    if sample and top:
        top = "<p>過去の判断例です。現在の依頼ではありません。</p>" + top
    overview = f"""<section class="decision"><div class="kicker">{day}　／　未決 {len(pending)} 件　／　未解消の注意 {risks} 件</div>
      <h2><a href="{day}.html">{e(title)}　→</a></h2>
      <p>{summary}</p>{delta}{top}</section>{notices}{status}{results}"""
    return layout(str(day), config, html), overview, title, ledger, checks, warnings


def build(project, through=None, *, preview=False):
    project = checked(project)
    config = read(project / "daily.json")
    start = date.fromisoformat(config["start"])
    tz = ZoneInfo(config["timezone"])
    cutoff = datetime.now(tz).date() - (timedelta(0) if preview else ONE)
    end = date.fromisoformat(config.get("end", str(cutoff)))
    if not config.get("simulation"):
        end = min(end, cutoff)
    if preview:
        config["preview"] = True
    if through:
        end = min(end, through)
    if end < start:
        return 0, []
    out = checked(project / "reports" / ("preview" if preview else "daily"))
    checked(out.parent).mkdir(exist_ok=True)
    checked(out).mkdir(exist_ok=True)
    jobs = health.collect(project, tz, checked, read)
    archive, issues, ledger, checks = [], [], {}, {}
    day = start
    while day <= end:
        html, overview, title, ledger, checks, warnings = render_day(
            project, out, config, day, tz, jobs, archive, ledger, checks)
        save(out / f"{day}.html", html)
        if warnings:
            issues.append(str(day))
            title = "要確認　" + title
        archive.append((day, title))
        day += ONE

    problem = f'<p class="warn">入力を要確認　{len(issues)} 日</p>' if issues else ""
    index = layout("実験日報", config, f"""
    <section class="lead"><div class="kicker">{start}　—　{end}</div>
    <h1>実験日報</h1><p>最後に読んだ日から、判断がどう変わったかをたどれます。</p>{problem}</section>
    {overview}<h2>日ごとの記録</h2><ul class="history">{history(archive)}</ul>""")
    save(out / "index.html", index)
    return len(archive), issues
