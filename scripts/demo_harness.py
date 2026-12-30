#!/usr/bin/env python3
"""Run the synthetic regression example in a fresh, ignored directory."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from daily.brief import checked
from experiment_lib import load_json, repo_root


def run_demo(project: Path) -> Path:
    """Copy only the template sources needed to exercise the production CLIs."""
    root = repo_root()
    example = root / "examples/tabular"
    if any(checked(project).iterdir()):
        raise ValueError("demo requires an empty directory")

    def write(name: str, content: str) -> None:
        target = checked(project / name)
        checked(target.parent).mkdir(exist_ok=True, parents=True)
        with target.open("x", encoding="utf-8") as stream:
            stream.write(content)

    def call(script: str, *args: str) -> str:
        command = [sys.executable, "-B", f"scripts/{script}.py", *args]
        result = subprocess.run(
            command, cwd=project, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            text=True, stdout=subprocess.PIPE, check=True,
        )
        return result.stdout

    for name in ("experiment_lib", "harness", "prepare_data", "new_experiment", "run_experiment",
                 "compare_runs", "status", "submission_review", "report"):
        file = f"scripts/{name}.py"
        write(file, checked(root / file).read_text(encoding="utf-8"))
    for name in ("__init__.py", "brief.py", "brief.css", "health.py", "decisions.py",
                 "layers.py", "dispatch_guard.py"):
        file = f"scripts/daily/{name}"
        write(file, checked(root / file).read_text(encoding="utf-8"))
    for name in ("spec.toml", "config.toml", "run.py", "run.sh", "README.md"):
        file = f"templates/experiment/{name}"
        write(file, checked(root / file).read_text(encoding="utf-8"))
    # Generate a tiny synthetic holdout. No competition data is distributed.
    targets = (1, 7, 3, 9, 2, 8, 1, 4, 8, 6)
    rows = (f"{i},{group},{target}\n" for i, (group, target) in
            enumerate(zip("ABABABAABB", targets, strict=True), start=1))
    write("data/raw/train.csv", "id,group,target\n" + "".join(rows))
    write("data/raw/test.csv", "id,group\n11,A\n12,B\n")

    call("harness", "init", "--title", "架空の回帰コンペ　改善の検証")
    day = load_json(project / "daily.json")["start"]
    call("prepare_data", "--eda")
    for i, method, title, limit in ((1, "mean", "全体平均", 2.5), (2, "group_mean", "グループ別平均", 1.5)):
        exp = f"exp00{i}"
        call("new_experiment", "m", title, "--hypothesis", f"{title}で検証MAEが{limit}以下になる",
             "--change", f"予測に{title}を使う", *(["--base", "exp001"] if i == 2 else []))
        folder = checked(project / "m_experiments" / exp)
        config = checked(folder / "config.toml")
        config.write_text(f'method = "{method}"\n' + config.read_text(encoding="utf-8"), encoding="utf-8")
        spec = checked(folder / "spec.toml")
        header, _ = spec.read_text(encoding="utf-8").rsplit("[[success_criteria]]", 1)
        spec.write_text(header + f'[[success_criteria]]\nmetric = "mae"\nop = "<="\nvalue = {limit}\n',
                        encoding="utf-8")
        checked(folder / "run.py").write_text(
            checked(example / "run.py").read_text(encoding="utf-8"), encoding="utf-8"
        )
        call("run_experiment", "m", exp, "--run-id", f"r{i}")

    diff = json.loads(call("compare_runs", "m/exp001/r1", "m/exp002/r2"))
    if (diff["baseline_score"], diff["candidate_score"], diff["improved"], diff["worsened"]) != (2.25, 1.25, 2, 2):
        raise ValueError("unexpected fixture result, do not publish the sample interpretation")
    call("report")
    note = json.loads(call("harness", "draft", "--date", day))
    # Interpret only this known fixture. Real competitions require an agent's review.
    note.update(
        title="平均誤差は減りましたが、半数の予測が悪化しました",
        summary="架空の4件で、全体平均とグループ別平均を比べました。追加検証まで採用を保留します。",
        changed={"before": "全体平均を基準にする", "after": "グループ別平均を次の検証候補にする",
                 "reason": "平均誤差は減ったものの、悪化した例が残りました。"},
        facts=[[str(diff["baseline_score"]), "基準の平均絶対誤差"],
               [str(diff["candidate_score"]), "候補の平均絶対誤差"],
               [f'{diff["worsened"]} / {diff["n"]}', "誤差が増えた例"]],
        lesson=["平均だけでは何を見落とす？",
                "一部の大きな改善は、ほかの例での小さな悪化を打ち消します。例ごとの変化も数えます。"],
        blocker="検証は4件で、グループ別に分ける効果が安定しているか分かりません。",
        next="検証に使うグループを変えても同じ効果があるか調べます。",
        review={"challenge": {"id": "R1", "status": "要注意", "reason": "4件中2件で悪化しました。"}},
        alternative={"idea": "少数グループの予測を全体平均に近づける。",
                     "main_gpu_hours": 0, "other_gpu_hours": 0},
    )
    write(f"daily-notes/{day}.json", json.dumps(note, ensure_ascii=False, indent=2) + "\n")
    call("harness", "daily", "--today")
    return checked(project / "reports/preview/index.html")


if __name__ == "__main__":
    tmp = checked(repo_root() / "tmp")
    tmp.mkdir(exist_ok=True)
    project = checked(Path(tempfile.mkdtemp(prefix="demo-", dir=tmp)))
    result = run_demo(project)
    print(f"架空のコンペの日報　{result.relative_to(repo_root())}")
