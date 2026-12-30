# 架空の回帰コンペで比較を試す

架空の10件で、予測を全体平均からグループ別の平均に替えた効果を測ります。学習はID 1〜6だけに限定し、ID 7〜10を検証用に固定します。ID 11〜12では提出用CSVの形式を確認します。

## 新しいテンプレートでの手順

`make demo` で、架空のCSVの生成から日報まで一括実行できます。Python 3.11以上の標準ライブラリで動きます。

手順を個別に試す場合は、デモが作成した `tmp/demo-*/data/raw/` の両CSVを、実データが入っていない新しいリポジトリの `data/raw/` にコピーしてから、そのリポジトリのルートで次のコマンドを実行します。

```bash
python3 scripts/prepare_data.py --eda
python3 scripts/new_experiment.py m "全体平均" --hypothesis "学習6件の平均で検証MAEが2.5以下になる" --change "固定値を全体平均で推定"
python3 scripts/new_experiment.py m "グループ別平均" --base exp001 --hypothesis "平均をグループ別にすると検証MAEが1.5以下になる" --change "平均を求める単位だけを変更"
```

両実験の `run.py` をこの例の `run.py` で置き換えます。実行前に各 `config.toml` の先頭と `spec.toml` の既存の `[[success_criteria]]` を次のように設定します。

| 実験 | configの先頭 | metric | op | value |
|---|---|---|---|---|
| exp001 | `method = "mean"` | `"mae"` | `"<="` | 2.5 |
| exp002 | `method = "group_mean"` | `"mae"` | `"<="` | 1.5 |

```bash
python3 scripts/run_experiment.py m exp001 --run-id r1
python3 scripts/run_experiment.py m exp002 --run-id r2
python3 scripts/compare_runs.py m/exp001/r1 m/exp002/r2
```

MAEは各予測の絶対誤差の平均で、小さいほど良い指標です。期待値は2.25から1.25へ改善します。ただし4件のうち2件では誤差が増えます。各実行の `artifacts/units.csv` で悪化したIDを確かめ、次の仮説に使えます。`artifacts/submission.csv` は手元での確認用です。
