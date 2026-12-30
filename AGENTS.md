# Repository instructions

このリポジトリでは、会話履歴ではなくファイルから実験の現在地を判断する。

最初に次を実行する。

```bash
make status
```

Makeがない場合はPython 3.11以上で `python3 scripts/status.py` を実行する。

## 競技の開始と毎日の引き継ぎ

- [ハーネスの手順](docs/harness.md)、`docs/competition.md`、`docs/PROGRAM.md`、最新の日報と前回の未決事項を読む。日報が未設定なら開始日に `make init` を使う。取得と外部操作は競技規約と許可範囲を確認してから行う。
- 変更前に基準run、独立な評価単位、予算、反証条件を固定する。採点できない結果や試行の完走と主力候補の採用を区別し、対象外の失点と異なる解法を検討する。
- 前日の実行・比較・調査を `make draft` で確認し、[執筆手順](docs/daily-report.md) に従って人間向けの解説を1件作る。完成した `daily-notes/YYYY-MM-DD.json` を保存し、`make daily` で一覧を更新する。執筆できない日にも生成を試み、未着や入力不備を報告する。
- 依頼と注意は同じIDで引き継ぐ。日報から承認を推測しない。人間の返答がなくても、別途許可された調査は続ける。GitHubの反映・Slurm投入・外部提出は自動実行しない。

## 実験を追加・変更するときの規則

1. `spec.toml` に仮説、ベース実験、変更点、成功条件を実行前に記載する。
2. 1つの実験では主因子を1つだけ変える。
3. Macでの検証は `m_experiments/`、RTX 3090での実験は `l_experiments/`、GPUクラスタ・クラウドでの実験は `g_experiments/` に置く。
4. 環境を移す場合は `scripts/promote_experiment.py` を使い、同じ `expNNN` を保つ。
5. すべての実行は `scripts/run_experiment.py` 経由にし、`metrics.json` を必ず生成する。
6. 実験結果を見た後で成功条件を書き換えない。条件を変える場合は新しい実験にする。
7. `data/` を書き換える処理と、学習・推論処理を分ける。元データは不変として扱う。
8. checkpointやキャッシュなどの重量物をGitへ追加しない。
9. [Kaggle提出の手順](docs/submission.md)に従う。競技ごとの方式・残枠・期限を確認し、次の更新（通常は日本時間09時）と締切に間に合う候補のうち、同条件の過去最良CV等を上回り順位の向上を見込めるもの、または目的と判断基準を定めた検証を提案する。提出・外部へのpushは自動実行しない。明示的な許可の範囲を守り、他セッションの差分を含めない。

共有化するのは2つ以上の実験で安定したコードだけとし、それまでは各 `expNNN/` 内で完結させる。

## 対戦・シミュレーション系コンペで追加する規則（kaggriculture 2026-09 の教訓）
10. 評価は `docs/evaluation-protocol.md` に従う: seed 台帳に事前登録、同 seed 両席、1 回だけ見る（640-800 seed）、screen は証拠にしない。
11. 最初の 2 日で順位指標を分解した得点表を作り、ローカル指標と本番の相関を確認する。上位の試合は自分で眺める（`docs/experiment-workflow.md`、`.claude/skills/replay-cards`）。
12. 無言のフォールバック（例外→PASS）を禁止し、telemetry と構造ガードを必須にする。新しいランナーは同一性確認から。
13. 複数セッションは `docs/multi-session-coordination.md` に従う（自動追記ファイルの分離、他セッションの差分を add しない、提出は承認制で有効ペアを確認）。
14. 自律ループは `docs/autonomous-loops.md` の基準（SE を測ってから閾値、ラウンド間で分布を引き継ぐ、α=0.005）。他人の agent に層を積むときは `docs/layering-on-foreign-agents.md` の前提を先に確認する。
