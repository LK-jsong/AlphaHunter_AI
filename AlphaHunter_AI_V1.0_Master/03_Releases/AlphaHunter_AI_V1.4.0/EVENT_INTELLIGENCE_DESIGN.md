# AlphaHunter AI イベント分析設計

## 1. 目的

SEC提出書類とニュースを、監査可能な投資イベントへ変換する。AIの出力だけで評価を確定せず、ルールを基準線として併用し、根拠、信頼度、モデル版、費用を追跡できることを必須とする。

```text
原文保存
  → ルール分類
  → AI分類（明示的に有効な場合のみ）
  → 原文引用の検証
  → 信頼度による採用・要確認・破棄
  → イベント保存
  → スコア／翌日急変警告
```

## 2. 入出力

### 入力

| 項目 | 内容 |
|---|---|
| `raw_text` | タイトル、要約、本文を結合した原文 |
| `source_type` | `NEWS`、`SEC` など |
| `form_type` | 8-K、10-Q、S-1など。ニュースでは空 |
| `document_id` | `event_raw_document.document_id`。AI利用記録との関連付けに使用 |

### 出力イベント

| 項目 | 内容 |
|---|---|
| `event_code` / `category` | 既存タクソノミーのイベントコードと分類 |
| `polarity` / `base_score` | タクソノミーで定義した方向と基礎点。AIに自由決定させない |
| `confidence` | 0.0〜1.0の分類信頼度 |
| `evidence` | 入力原文に実在する引用 |
| `classification_method` | `RULE` または `AI` |
| `model_version` | ルール版またはAIモデル名 |
| `review_status` | `NOT_REQUIRED` または `REVIEW_REQUIRED` |
| `ai_request_id` | `ai_usage_log` への参照。ルールのみの場合は空 |

## 3. 分類フロー

1. `RuleEventClassifier` が常に先に動作し、監査可能な基準イベントを生成する。
2. `AI_CLASSIFICATION_ENABLED=true` かつAPIキーがある場合だけ、`HybridEventClassifier` がAIへ文書を送る。
3. AIは既存イベントコードの列挙、信頼度、要約、根拠引用をStructured OutputsのJSON Schemaで返す。
4. `evidence_quote` が実際の入力文字列に完全一致しない候補を破棄する。
5. AIが返したイベントコードをタクソノミーで再解決し、分類、方向、基礎点はローカル定義を採用する。
6. ルール候補とAI候補をイベントコード単位で統合し、信頼度と重要度が高い候補を保持する。
7. AI障害、応答不正、予算超過時はルール結果だけで継続する。

## 4. 信頼度と審査

| AI信頼度 | 処理 |
|---:|---|
| 0.45未満 | 候補を破棄 |
| 0.45以上、`AI_MIN_CONFIDENCE`未満 | 保存するが `REVIEW_REQUIRED` |
| `AI_MIN_CONFIDENCE`以上 | `NOT_REQUIRED` として自動採用 |

既定の `AI_MIN_CONFIDENCE` は0.65。`REVIEW_REQUIRED` のイベントは、確認前に投資評価へ影響しないよう、統合スコア、イベント継続性、リスク件数、翌日急変警告の集計から除外する。ニュース画面では審査状態、分類方式、信頼度、根拠を表示する。

## 5. 根拠の要件

- AI引用は入力原文の完全一致部分文字列だけを保存する。
- ルール分類も一致語だけではなく、その前後を含む原文断片を保存する。
- 原文は `event_raw_document` に不変データとして保存し、取得元URL、公開時刻、利用可能時刻、ハッシュを保持する。
- `event_time` と `available_time` を分離し、バックテストでは基準時点より後に利用可能となったイベントを参照しない。

## 6. コスト・回数制御

| 設定 | 既定値 | 用途 |
|---|---:|---|
| `AI_CLASSIFICATION_ENABLED` | `false` | 明示的な外部AI有効化 |
| `AI_CLASSIFICATION_MODEL` | `gpt-5.6-luna` | 分類モデル |
| `AI_MAX_CALLS_PER_RUN` | 50 | 1プロセスの最大API呼出回数 |
| `AI_MAX_DOCUMENT_CHARS` | 12000 | 送信する文書の最大文字数 |
| `AI_MIN_CONFIDENCE` | 0.65 | 自動採用の最低信頼度 |
| `MAX_AI_MONTHLY_USD` | 20 | 月額推定費用の上限 |
| `AI_INPUT_USD_PER_MTOK` | 1.0 | 入力100万トークン単価 |
| `AI_OUTPUT_USD_PER_MTOK` | 6.0 | 出力100万トークン単価 |

呼出前に当月利用額と次回最大見積額を比較する。上限を超える可能性があれば外部呼出を行わず、`SKIPPED / BUDGET_LIMIT` を記録する。成功応答は文書、入力、モデル、スキーマから作る要求ハッシュで再利用する。

価格改定時は単価設定を更新する。保存される費用はAPI応答の実トークン数と設定単価から求める運用上の推定値であり、請求書そのものではない。

## 7. 永続化と監査

### `event_intelligence` 追加列

- `classification_method`
- `review_status`
- `ai_request_id`
- `model_version`（既存列を分類モデル追跡にも使用）

### `ai_usage_log`

要求単位で次を保存する。

- 操作名、モデル、文書ID、要求ハッシュ
- `RUNNING`、`SUCCESS`、`FAILED`、`SKIPPED`
- 入出力トークン数、推定費用
- フォールバック理由、エラー、構造化応答
- 開始・終了時刻

状態確認：

```powershell
python scripts/ai_classification_status.py
```

このコマンドは秘密情報を表示せず、構成状態、モデル、当月要求数、トークン数、推定費用、残予算、AI分類件数、要確認件数をJSONで返す。

## 8. 障害時の挙動

| 状況 | 挙動 |
|---|---|
| AI無効またはAPIキーなし | ルール分類のみ |
| 月額上限または実行回数上限 | AIをスキップしルール分類を保持 |
| HTTP・タイムアウト・応答形式エラー | `FAILED`を記録しルールへフォールバック |
| 原文にない引用 | 該当AI候補だけ破棄 |
| 低信頼度 | 破棄または要確認。評価計算には未反映 |

## 9. 実装対応表

| 責務 | 実装 |
|---|---|
| ルール分類 | `app/event_engine/rule_classifier.py` |
| AI併用、検証、予算、監査 | `app/event_engine/ai_classifier.py` |
| タクソノミー | `app/event_engine/taxonomy.py` |
| ニュース取込 | `app/news_intelligence.py` |
| SEC取込 | `scripts/sync_sec_filings.py` |
| 単一文書分析 | `scripts/analyze_event_document.py` |
| DB定義・移行 | `app/schema.sql`、`app/schema_migrations.py` |
| 状態確認 | `scripts/ai_classification_status.py` |
| 画面API・表示 | `app/web_dashboard.py`、`web/app.js` |
| 自動テスト | `tests/test_ai_event_classifier.py`、`tests/test_web_dashboard.py` |

## 10. 運用状態（2026-08-01）

- DB移行済み
- `AI_CLASSIFICATION_ENABLED=false`
- 保存イベント18件（ルール分類）
- AI要求0件、推定費用0 USD
- 要確認0件
- 月額上限20 USD、残額20 USD
- 全自動テスト93件成功

外部送信と課金は、運用者がAPIキーを設定しAI分類を明示的に有効化した後にのみ始まる。
