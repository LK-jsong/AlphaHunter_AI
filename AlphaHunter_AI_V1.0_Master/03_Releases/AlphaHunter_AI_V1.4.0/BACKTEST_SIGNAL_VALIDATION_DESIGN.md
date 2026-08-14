# AlphaHunter AI シグナル検証設計

## 1. 目的

日次スキャンが上昇前に候補を抽出できたかを、成功例だけでなく全シグナルについて継続評価する。日々の実運用シグナル検証と、任意期間を再構築するバックテストは分離する。

```text
日次シグナル保存
  → 次の確定日足始値で仮想エントリー
  → 5営業日結果確定（PARTIAL）
  → 10営業日結果確定（PARTIAL）
  → 20営業日結果確定（COMPLETED）
  → 全体・シグナル種別の精度集計
```

## 2. 評価対象

- `trade_signal` の全行を対象とする。
- 現在の状態が `OPEN` か `SUPERSEDED` かで除外しない。
- 後からランキング外になった失敗候補も残し、サバイバーシップバイアスを防ぐ。
- シグナル日時と同日以前の価格をエントリーに使用しない。

## 3. 時点管理

1. シグナルは基準日の終値後に生成されたものとする。
2. `trade_date > signal_date` を満たす最初の確定日足の始値でエントリーする。
3. `trade_date <= as_of_date` かつ `is_final=1` の日足だけを使用する。
4. 5、10、20本の対象日足が揃わない期間は結果を返さない。
5. バックデート実行時も、保存済みの将来期間結果をその基準日の集計へ混入させない。

本設計の「営業日」は、対象銘柄について保存された確定取引日足の本数を意味する。停牌等で日足が存在しない日は数えない。

## 4. 収益計算

```text
entry_price = next_open × (1 + slippage_bps / 10000)
exit_price  = horizon_close × (1 - slippage_bps / 10000)
gross_return = exit_price / entry_price - 1
net_return   = gross_return - 2 × commission_bps / 10000
max_gain     = max(high) / entry_price - 1
max_drawdown = min(low) / entry_price - 1
```

既定値はスリッページ25bps、手数料0bps。CLI引数で変更できる。

## 5. 状態遷移

| 状態 | 条件 |
|---|---|
| `PENDING` | 5営業日結果が未確定 |
| `PARTIAL` | 5日または10日結果を確定済み、20日は未満了 |
| `COMPLETED` | 20営業日結果を確定済み |

同じ `signal_id` と `horizon_days` はUPSERTし、日次再実行で重複させない。

## 6. 保存データ

### `signal_outcome_horizon`

5、10、20日を1行ずつ保存する正規化テーブル。エントリー・イグジット日と価格、費用控除前後のリターン、最大上昇・下落、+20%・+50%・+100%到達、評価時刻、モデル版を保持する。

### `signal_outcome`

既存機能との互換用集約テーブル。`return_5d`、`return_10d`、`return_20d`、20日期間統計、`evaluation_status`、モデル版、更新時刻を保持する。

### `signal_validation_summary`

基準日、集計区分、期間ごとに次を保存する。

- 対象シグナル数、評価済み数、プラス件数
- 平均・中央値リターン、プラス率
- 平均最大上昇率、平均最大下落率
- +20%・+50%・+100%到達率
- モデル版、生成時刻

集計区分は全体 `ALL` と `SIGNAL_TYPE`。

## 7. 実行方法

```powershell
python scripts/evaluate_signal_outcomes.py --as-of 2026-08-01
python scripts/signal_validation_report.py --as-of 2026-08-01 --include-signal-types
```

日次パイプラインでは `SIGNALS` の直後に `SIGNAL_OUTCOMES` を実行する。新規シグナルはまだ評価せず、過去シグナルのうち当日までに満期した期間だけを確定する。

## 8. バックテストとの関係

`scripts/run_backtest.py` は歴史期間の候補生成とポートフォリオシミュレーションを担当する。共通の `forward_outcome` は必要期間の日足が不足する場合に結果を返さないため、バックテストでも途中期間を満了扱いしない。

## 9. 実装対応

| 責務 | 実装 |
|---|---|
| 先行リターン計算 | `app/backtest_engine/outcomes.py` |
| 日次シグナル評価・精度集計 | `app/signal_validation.py` |
| 結果確定CLI | `scripts/evaluate_signal_outcomes.py` |
| 状態・精度レポート | `scripts/signal_validation_report.py` |
| 日次工程 | `app/pipeline.py` |
| DB | `app/schema.sql`, `app/schema_migrations.py` |
| テスト | `tests/test_signal_validation.py`, `tests/test_backtest_engine.py` |

## 10. 運用状態（2026-08-01）

- DB移行・初回集計済み
- 保存シグナル40件、すべて2026-08-01生成
- 同日基準の評価対象0件、確定結果0件
- 5、10、20営業日満了後に日次工程で段階確定予定
- 全自動テスト96件成功
