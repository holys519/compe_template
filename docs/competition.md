# Competition definition

コンペ開始時に、少なくとも次を埋める。

- Competition URL / slug:
- Deadline:
- Evaluation metric:
- Submission columns:
- Train/test unit:
- Leakage risks:
- External data rules:
- Inference constraints:
- Local CV design:
- Public LBを採否に使うか:

## 提出条件

公式の規約・評価・日程・提出画面で確認し、[提出の手順](submission.md) に従う。空欄は未確認として扱う。

| 確認項目 | この競技の条件 |
|---|---|
| 公式 URL、確認日時、参加状態 | |
| 提出方式と提出先、ファイル形式またはコードの版、実行制約 | |
| 回数上限と集計単位、更新条件と時刻（UTC・日本時間）、処理中や失敗の扱い | |
| 最終提出締切（UTC・日本時間）、期限判定の時点、最終選択数、有効な提出の入替規則 | |
| 指標の向き、過去最良 CV または同等の検証基準、順位改善と判断する条件 | |
| 生成・検査・転送・実行の見積根拠と余裕、許可済みの外部操作 | |

残枠と提出履歴は提案時と送信直前に取得し直す。

## CVと採否基準

CVの分割単位、乱数seed、主要指標、改善とみなす最小差を実験前に固定する。
同一患者・時系列・グループがtrain/validationを跨がないかを必ず確認する。
