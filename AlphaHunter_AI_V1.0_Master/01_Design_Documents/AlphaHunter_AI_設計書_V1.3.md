---
title: AlphaHunter AI 設計書
document_version: "1.3"
product_version: "1.4.0"
status: current
language: ja
last_reviewed: 2026-08-01
implementation_baseline: 2026-08-01
primary_format: markdown
audience:
  - developer
  - operator
  - reviewer
  - AI coding agent
source_of_truth:
  behavior: ../02_Programs/AlphaHunter_AI/app
  database: ../02_Programs/AlphaHunter_AI/app/schema.sql
  migrations: ../02_Programs/AlphaHunter_AI/app/schema_migrations.py
  configuration: ../02_Programs/AlphaHunter_AI/.env.example
  tests: ../02_Programs/AlphaHunter_AI/tests
supersedes:
  - AlphaHunter_AI_系统设计书_V1.3.docx
  - AlphaHunter_AI_数据库详细设计书_V1.3.docx
  - AlphaHunter_AI_SDS_V1.3.docx
---

# AlphaHunter AI 設計書 V1.3

AlphaHunter AI は、米国株の研究対象を絞り込み、候補銘柄の材料・価格・リスクを説明可能な形で提示するローカル研究支援システムである。

> 本システムは研究・シグナル検証用であり、投資助言、利益保証、自動発注を行わない。

## 0. この文書の使い方

### 0.1 正本と優先順位

本ファイルを、人とAIが共同更新する設計書の正本とする。内容が競合した場合は、次の順序で判断する。

1. DB定義は [`app/schema.sql`](../02_Programs/AlphaHunter_AI/app/schema.sql)
2. 実行動作は [`app/`](../02_Programs/AlphaHunter_AI/app) と [`scripts/`](../02_Programs/AlphaHunter_AI/scripts)
3. 設定名と既定値は [`.env.example`](../02_Programs/AlphaHunter_AI/.env.example)
4. 外部仕様・設計意図・運用ルールは本設計書
5. Word版は過去経緯の参照資料

### 0.2 AIによる更新規約

AIが本書を更新する場合は、次を守る。

- 推測で仕様を追加せず、実装ファイルまたはテストを根拠にする。
- 見出し構造を維持し、関連する表だけを局所更新する。
- DB列は `schema.sql`、環境変数は `.env.example` と一致させる。
- 実装変更と同時に「変更履歴」「実装トレーサビリティ」を更新する。
- 未実装事項は「実装済み」と混在させず、明示的に「未実装」と記載する。
- 秘密情報、APIキー、実メールアドレス、ローカル固有の認証値を記載しない。

### 0.3 用語

| 用語 | 意味 |
|---|---|
| OpenD | moomoo OpenD。市場データ、銘柄状態、業種、予備ニュースの取得元 |
| スキャン対象 | `scan_target` に保存された現在の評価対象銘柄 |
| Top50 | ニュース取得前の総合評価上位50銘柄。情報取得対象 |
| Top20 | 情報融合・再評価後に `scan_run_result` へ保存する表示対象 |
| 情報融合 | ニュース、プレスリリース、決算予定、SEC、イベント分類をスコアへ反映する処理 |
| スナップショット | 後日のデータ変更に影響されない、スキャン時点の固定結果 |

## 1. 目的とスコープ

### 1.1 目的

- 数千銘柄から重点調査対象をTop20へ絞り込む。
- 候補入りした理由、リスク、価格変化、関連ニュースを説明する。
- 過去のスキャン結果を日単位で再現可能にする。
- 無料または低コストのデータ源を優先し、外部障害時も既存データを保持する。

### 1.2 実装済み

- moomoo OpenDによる米国株ユニバース・日次市場データ取得
- NASDAQ、NYSE、AMEXの通常取引銘柄への限定
- OTC、上場廃止、取引停止、非NORMAL状態の除外
- SEC EDGARの公式開示同期
- Alpacaニュース、FMPプレスリリース・決算予定の取得
- Alpaca/FMP不成立時のOpenDニュースフォールバック
- ニュース関連判定、重複排除、イベント規則分類
- ニュース材料・イベント継続性を含むスコア再計算
- Top20、全対象、シグナル、24時間ニュース、銘柄詳細のWeb表示
- 日ごとに1件のスキャン履歴と固定ランキング保存
- OpenD自動起動、Windows起動バッチ、情報取得タスク登録

### 1.3 対象外

- 自動売買・証券会社への発注
- 高頻度取引、板情報、全市場リアルタイム処理
- 収益の予測保証
- APIキーや認証情報のリポジトリ保存

## 2. システム構成

### 2.1 コンテキスト

```mermaid
flowchart LR
    User[利用者] --> Web[ローカルWebダッシュボード]
    Web --> Scan[スキャン制御]
    Scan --> OpenD[moomoo OpenD]
    Scan --> News[情報融合]
    News --> Alpaca[Alpaca News]
    News --> FMP[FMP]
    News -. fallback .-> OpenD
    SEC[SEC EDGAR] --> InfoPipeline[情報取得パイプライン]
    InfoPipeline --> News
    Scan --> DB[(SQLite)]
    News --> DB
    DB --> Web
```

### 2.2 レイヤー

| レイヤー | 主な実装 | 責務 |
|---|---|---|
| 起動管理 | [`app/opend_process.py`](../02_Programs/AlphaHunter_AI/app/opend_process.py) | OpenD接続確認、自動起動、タイムアウト |
| 市場データ | [`app/market_data.py`](../02_Programs/AlphaHunter_AI/app/market_data.py) | スクリーナー、取引状態、業種、価格履歴、OpenDニュース |
| 銘柄管理 | [`app/moomoo_universe.py`](../02_Programs/AlphaHunter_AI/app/moomoo_universe.py) | `stock_master`・市場スナップショット更新、非対象銘柄の非活性化 |
| 確定日足 | [`app/daily_history.py`](../02_Programs/AlphaHunter_AI/app/daily_history.py) | 調整済みOHLCVのバックフィル・差分同期、品質検査、ジョブ記録 |
| 日次パイプライン | [`app/pipeline.py`](../02_Programs/AlphaHunter_AI/app/pipeline.py) | 工程順制御、工程別記録、部分失敗、再開、未実装工程の明示的スキップ |
| DBバックアップ | [`app/backup.py`](../02_Programs/AlphaHunter_AI/app/backup.py) | SQLiteオンラインバックアップ、整合性検査 |
| SEC・財務運用 | [`app/sec_operations.py`](../02_Programs/AlphaHunter_AI/app/sec_operations.py) | User-Agent検査、評価上位対象選定、件数制限、ジョブ・品質記録、取得率集計 |
| 対象管理 | [`app/scan_targets.py`](../02_Programs/AlphaHunter_AI/app/scan_targets.py) | 対象追加、維持、除外、変更履歴 |
| 外部情報 | [`app/news_providers.py`](../02_Programs/AlphaHunter_AI/app/news_providers.py) | Alpaca・FMP HTTP連携 |
| 情報融合 | [`app/news_intelligence.py`](../02_Programs/AlphaHunter_AI/app/news_intelligence.py) | 候補選定、関連判定、保存、分類、再評価 |
| イベント分類 | [`app/event_engine/`](../02_Programs/AlphaHunter_AI/app/event_engine) | ルール優先のAI併用分類、原文根拠検証、信頼度審査、予算・監査ログ |
| 統合スコア | [`app/score_engine.py`](../02_Programs/AlphaHunter_AI/app/score_engine.py), [`app/scoring.py`](../02_Programs/AlphaHunter_AI/app/scoring.py) | 基準日時点の特徴量集約、網羅率、Alpha、Risk、Net、Rating、根拠保存 |
| シグナル検証 | [`app/signal_validation.py`](../02_Programs/AlphaHunter_AI/app/signal_validation.py) | 5・10・20営業日結果の段階確定、費用反映、精度集計、未来情報遮断 |
| Web集計 | [`app/web_dashboard.py`](../02_Programs/AlphaHunter_AI/app/web_dashboard.py) | 画面用payload、履歴、ニュース集約、再スキャン |
| HTTP | [`scripts/run_web.py`](../02_Programs/AlphaHunter_AI/scripts/run_web.py) | 静的配信、JSON APIルーティング |
| 永続化 | [`app/schema.sql`](../02_Programs/AlphaHunter_AI/app/schema.sql) | SQLite正本スキーマ |

### 2.3 デプロイ構成

- Python 3.11以上を使用する。
- DBはローカルSQLiteファイルを使用する。
- 開発版Webサーバーは `127.0.0.1:8765`、リリース版Webサーバーは `127.0.0.1:8766` を使用する。両者は同時起動できる。
- OpenDは既定で `127.0.0.1:11111` を使用する。
- フロントエンドは [`web/`](../02_Programs/AlphaHunter_AI/web) の静的HTML/CSS/JavaScriptである。
- 外部公開、マルチユーザー認証、クラウド常駐を前提としない。
- 製品V1.4.0の配布物は `03_Releases/AlphaHunter_AI_V1.4.0` と同名ZIPで生成し、SHA256チェックサムを添付する。
- 配布物は `.env`、仮想環境、キャッシュ、DB journal、バックアップ履歴を除外し、整合性検査済みSQLiteスナップショットとMarkdown仕様書を含む。

## 3. 主要処理

### 3.1 Web再スキャン

```mermaid
sequenceDiagram
    actor User as 利用者
    participant API as run_web.py
    participant Dashboard as web_dashboard.py
    participant OpenD as moomoo OpenD
    participant News as news_intelligence.py
    participant DB as SQLite

    User->>API: POST /api/scan-targets/refresh
    API-->>User: HTTP 202 / job_id / 工程一覧
    API->>Dashboard: バックグラウンドでrun_scan(refresh_market=true)
    loop 1秒ごと
        User->>API: GET /api/scan-targets/refresh-status
        API-->>User: 待機・実行中・完了・一部失敗・失敗・未実施
    end
    Dashboard->>OpenD: 接続確認・必要時起動
    Dashboard->>OpenD: 市場・銘柄・業種同期
    Dashboard->>DB: scan_target更新
    Dashboard->>News: Top50情報取得
    News->>DB: news_item / event_intelligence保存
    News->>DB: score_daily再計算
    Dashboard->>DB: 同日run削除
    Dashboard->>DB: scan_run / Top20結果保存
    Dashboard-->>API: JSON payload
    API-->>User: 更新済み画面
```

#### 処理規則

1. OpenDのポート接続を確認する。
2. 停止中の場合、`MOOMOO_OPEND_PATH` の実行ファイルを起動する。
3. `MOOMOO_OPEND_START_TIMEOUT_SECONDS` まで接続を待つ。
4. 最高株価条件を適用して米国株スクリーナーを全ページ取得する。
5. NASDAQ、NYSE、AMEXかつ、非上場廃止・`sec_status=NORMAL`・非停止の銘柄だけを残す。
6. OpenD由来の既存銘柄を一度非活性化し、今回取得した銘柄を再活性化する。
7. `scan_target` と `scan_target_change` を更新する。
8. ニュース反映前の総合評価上位50銘柄を取得対象とする。
9. 情報を保存・分類し、ニュース材料とイベント継続性を再計算する。
10. 同一日付の旧スキャンを削除し、最新Top20を保存する。

### 3.1.1 日次パイプラインの制御・運用状態

日次処理は [`app/pipeline.py`](../02_Programs/AlphaHunter_AI/app/pipeline.py) が工程順を定義し、[`scripts/run_pipeline.py`](../02_Programs/AlphaHunter_AI/scripts/run_pipeline.py) が実行する。

| 要件 | 仕様 |
|---|---|
| 工程分離 | 各工程を独立したPythonプロセスとして実行し、工程ごとにトランザクションを閉じる |
| 状態記録 | パイプライン全体を `pipeline_run`、工程を `job_run` へ記録する |
| 状態値 | `SUCCESS`、`PARTIAL`、`FAILED`、`SKIPPED` を区別する |
| 部分失敗 | 子工程が失敗件数または `PARTIAL` を報告した場合、終了コード0でも親工程を `PARTIAL` とする |
| 再開 | `--resume` は同じ基準日の最新 `FAILED` / `PARTIAL` を使用し、成功済み・理由付きスキップ済み工程を再実行しない |
| 保守実行 | `--from-stage` より前の工程を理由付き `SKIPPED` として履歴へ残す |
| 多重実行 | Windowsタスクは `IgnoreNew` とし、前回処理中は新しい実行を開始しない |
| バックアップ | SQLiteオンラインバックアップ後に `PRAGMA integrity_check` が `ok` であることを必須とする |

現行工程：

```text
MARKET_UNIVERSE → SCAN_TARGETS → DAILY_HISTORY
→ SEC_FILINGS → NEWS → FINANCIAL_FACTS → FINANCIAL_ANALYSIS
→ FEATURE_SCORING → FINANCIAL_SCORING → ALERTS_TOP20
→ SIGNALS → SIGNAL_OUTCOMES → REPORTS → NOTIFICATIONS → DB_BACKUP
```

- 市場、対象、日足、ニュース、特徴量、警告・Top20、シグナル、シグナル結果、バックアップは有効。
- SEC・財務系は実在する連絡先を含む `SEC_USER_AGENT` が未設定の場合、理由付き `SKIPPED`。
- `REPORTS` はStep 9、`NOTIFICATIONS` はStep 10まで理由付き `SKIPPED`。
- OpenDの日足取得枠不足はデータを破棄せず `PARTIAL` とし、代替providerによる補完または再開を可能とする。

2026-08-01の監査では、完全実行 `pipeline_run_id=2` は日足取得枠不足により `PARTIAL`、補完後の `pipeline_run_id=3` は `SUCCESS`。バックアップ6世代の最新ファイルは47,677,440バイト、整合性は `ok` である。

Windowsタスク `AlphaHunter AI Daily Pipeline` は毎日08:00、有効、`Ready`、最大4時間、重複起動禁止、開始可能になった時点で実行する設定である。ただし現行登録はユーザーログオン中のみ実行し、バッテリー時は開始しない。ログオフ中の完全無人運用を保証する構成ではない。

### 3.2 確定日足同期

起動コマンド：

```powershell
# 120日以上の履歴がない上位300銘柄を6か月バックフィル
python scripts/sync_daily_history.py --backfill --limit 300

# 日次差分同期。既定では直近14日を再取得
python scripts/sync_daily_history.py --limit 300
```

処理規則：

1. 既定対象はスキャン対象を総合評価降順、ticker昇順に並べた上位銘柄とする。
2. `--backfill` は確定日足が `MARKET_HISTORY_MINIMUM_ROWS` 未満の銘柄だけを選び、途中から再開できる。
3. OpenDのQFQ日足または明示指定した代替providerを取得し、`stock_daily` へUPSERTする。
4. 実行日当日の足は未確定として保存せず、実行日の前日までを `is_final=1` とする。
5. QFQで返されたOHLCは調整済み値であるため、`adjusted_close` がない場合は調整済み `close` を保存する。
6. OHLC整合性、0以下価格、負出来高、履歴不足、provider失敗を検査する。
7. 実行結果は `job_run`、問題は `data_quality_issue` へ保存する。別providerで120日以上を補完できた問題は解決済みに更新する。
8. `market_snapshot` の現在値を `stock_daily` へ書き込まない。

provider制約：OpenDの過去ローソク足利用枠が不足した場合は、利用枠回復後に再開するか、研究用途のYahoo providerを明示指定して補完する。Yahooでは米国株クラス記号 `PBR.A` を `PBR-A` へ変換する。データ源は各行の `data_source` で識別する。

2026-08-01の初回実行結果：確定日足44,580行、359銘柄、うち120日以上353銘柄。無効な確定OHLCは0件。OpenD QFQ 56銘柄を取得後、OpenD利用枠不足分をYahoo 300銘柄で補完した。

### 3.3 情報取得パイプライン

起動コマンド：

```powershell
python scripts/run_information_pipeline.py
```

処理内容：

1. `SEC_USER_AGENT` が有効ならCIK対応を更新する。
2. アクティブ銘柄のSEC提出書類を同期する。
3. Top50候補へニュース・プレスリリース・決算予定を同期する。
4. provider別の状態、保存件数、失敗概要とAI分類の設定・利用状況をJSONで出力する。

オプション：

| オプション | 動作 |
|---|---|
| `--as-of YYYY-MM-DD` | 基準日を指定 |
| `--skip-sec` | SEC同期を省略 |
| `--skip-news` | 候補情報同期を省略 |
| `--no-cik-refresh` | CIK対応更新を省略 |

### 3.4 情報ソースの選択

| 優先 | ソース | 用途 | 使用条件 |
|---:|---|---|---|
| 1 | Alpaca | Top50ニュース | API keyとsecretが設定済み |
| 2 | FMP | プレスリリース・決算予定 | API keyが設定済み |
| 3 | OpenD News | ニュースフォールバック | Alpaca/FMPのどちらも成功しない場合 |
| 別系統 | SEC EDGAR | 公式開示 | 有効なUser-Agent設定時 |

重要な動作：

- AlpacaまたはFMPの少なくとも一方が成功した場合、OpenDニュースは呼び出さない。
- AlpacaとFMPは併用できる。FMPの決算予定取得失敗は部分成功として扱う。
- OpenDフォールバックは銘柄ごとに取得し、最低3.1秒の間隔を空ける。
- 外部取得失敗時も既存DBを削除しない。
- 応答へ最大10件のエラー概要を含める。

### 3.5 ニュース正規化と重複排除

- 関連証券コード、ticker、会社名を使って候補銘柄との関連性を確認する。
- 関連性がない記事は保存しない。
- `stock_id`、見出し、URL、公開日時から `dedupe_hash` を生成する。
- `dedupe_hash` は一意であり、再取得時は同じ記事を増殖させない。
- `news_item` 保存後、ルール優先のAI併用分類を実行して `event_intelligence` を更新する。
- FMP決算予定は将来イベントとして保存する。

### 3.6 イベントのAI併用分類

1. ルール分類を常に先に実行し、監査可能な基準結果を確保する。
2. `AI_CLASSIFICATION_ENABLED=true` かつAPIキー設定済みの場合だけ、Responses APIのStructured OutputsでAI候補を取得する。
3. AIのイベントコードをローカルタクソノミーで再解決する。方向、分類、基礎点はAIの自由出力を採用しない。
4. 根拠引用が入力原文の完全一致部分文字列でない候補、または信頼度0.45未満の候補は破棄する。
5. 信頼度0.45以上かつ `AI_MIN_CONFIDENCE` 未満は `REVIEW_REQUIRED`、閾値以上は `NOT_REQUIRED` とする。
6. `REVIEW_REQUIRED` は統合スコア、イベント継続性、リスク件数、翌日急変警告へ反映しない。
7. 月額上限、1実行の最大呼出回数、送信文字数を制限し、成功応答を要求ハッシュで再利用する。
8. AI失敗、形式不正、予算超過時はルール結果を保持し、処理全体を停止しない。

既定値：

```dotenv
AI_CLASSIFICATION_ENABLED=false
AI_CLASSIFICATION_MODEL=gpt-5.6-luna
AI_MAX_CALLS_PER_RUN=50
AI_MAX_DOCUMENT_CHARS=12000
AI_MIN_CONFIDENCE=0.65
MAX_AI_MONTHLY_USD=20
AI_INPUT_USD_PER_MTOK=1.0
AI_OUTPUT_USD_PER_MTOK=6.0
```

運用状態は、秘密情報を表示しない次のコマンドで確認する。

```powershell
python scripts/ai_classification_status.py
```

### 3.7 日次シグナル検証

日次パイプラインは `SIGNALS` の直後に `SIGNAL_OUTCOMES` を実行する。

1. シグナル日より後の最初の確定日足始値を仮想エントリー価格とする。
2. `--as-of` 以前の確定日足だけを使い、5、10、20本が揃った期間だけを確定する。
3. 既定では売買両側へ25bpsのスリッページを反映する。
4. `OPEN` だけでなく `SUPERSEDED` を含む全シグナルを評価し、失敗候補を除外しない。
5. 5日・10日確定時は `PARTIAL`、20日確定時は `COMPLETED` とする。
6. 全体とシグナル種別ごとに平均・中央値リターン、プラス率、最大上昇・下落、+20%・+50%・+100%到達率を保存する。

```powershell
python scripts/evaluate_signal_outcomes.py --as-of 2026-08-01
python scripts/signal_validation_report.py --as-of 2026-08-01 --include-signal-types
```

## 4. 評価設計

### 4.1 Alpha Score

```text
Alpha = clamp(Σ(component_score × weight), 0, 100)
```

| 項目 | フィールド | 重み | 現行データ |
|---|---|---:|---|
| ニュース材料 | `news_score` | 15% | 直近7日ニュース |
| イベント継続性 | `event_continuity_score` | 10% | 直近30日イベント |
| 出来高 | `volume_score` | 20% | 市場特徴量 |
| 需給・規模 | `float_score` | 10% | 実流通株式数。未取得時は除外 |
| 内部者 | `insider_score` | 8% | 内部者情報 |
| テクニカル | `technical_score` | 15% | 価格・出来高特徴 |
| ファンダメンタル | `fundamental_score` | 12% | 財務分析 |
| ソーシャル | `social_score` | 5% | 未接続。計算から除外 |
| オプション | `option_score` | 5% | 未接続。計算から除外 |

重みの正本は [`app/scoring.py`](../02_Programs/AlphaHunter_AI/app/scoring.py) の `WEIGHTS` とする。

### 4.2 ニュース材料スコア

対象期間は基準日を含む直近7日である。

```text
freshness = 0.5 ^ (age_days / 3.5)
weight = freshness × relevance_score
direction = Σ(sentiment × weight) / Σ(weight)
coverage = min(1, log(1 + article_count) / log(6))
news_score = clamp(50 + 50 × direction × coverage, 0, 100)
```

- `relevance_score > 0` の記事だけを集約する。
- 対象記事がない場合は未取得として計算分母から除外する。
- 鮮度の半減期は3.5日である。

### 4.3 イベント継続性スコア

対象期間は基準日を含む直近30日である。

- `event_code` ごとに異なる発生日数を数える。
- 同日内の重複イベントは継続日数へ重ねて数えない。
- 平均 `signed_score` の方向と強度を使用する。
- 発生日数が増えるほど単発材料より強く評価する。
- 対象イベントがない場合は未取得として計算分母から除外する。

### 4.4 Risk、Net、Rating

```text
Risk = clamp(
  dilution_risk × 0.35
  + delisting_risk × 0.25
  + liquidity_risk × 0.20
  + cash_risk × 0.20,
  0,
  100
)

Net = clamp(Alpha - Risk × 0.45, 0, 100)
```

| 条件 | Rating |
|---|---|
| `Risk >= 75` | `HIGH_RISK` |
| `Net >= 80` | `FOCUS` |
| `Net >= 65` | `TRIAL` |
| `Net >= 45` | `WATCH` |
| その他 | `IGNORE` |

`HIGH_RISK` 判定はNet判定より優先する。

### 4.5 データ網羅率と統合再計算

- モデル版は `score-fusion-v3` とする。
- 利用可能項目の重みだけでAlpha/Riskを再正規化し、未取得項目を0点として扱わない。
- `score_component.raw_value=NULL` は未取得を意味する。`DATA_COVERAGE` はAlpha重み網羅率を保存し、説明へRisk網羅率も保存する。
- Netは観測値へAlpha 70%、Risk 30%の網羅率を用いた信頼度補正を適用する。

```text
confidence = (AlphaCoverage × 0.70 + RiskCoverage × 0.30) / 100
AdjustedNet = ObservedNet × (0.65 + 0.35 × confidence)
```

- Alpha網羅率40%未満のRating上限は `WATCH`、60%未満の上限は `TRIAL` とする。
- 確定日足20本未満の場合、最新の実市場スナップショットから出来高項目だけを算定し、テクニカル項目は未取得とする。
- `scripts/recalculate_scores.py` は全スキャン対象を同一計算器で再計算する。`scripts/score_status.py` は銘柄数、平均値、網羅率、項目別取得数、Rating分布をJSON出力する。

## 5. Web・API設計

### 5.1 画面

| 画面 | 主な内容 |
|---|---|
| Top20 | 最新または選択した日次ランキング、上昇額・変動率、翌日急変警告、列別並び替え、評価、履歴移動 |
| スキャン対象 | 全対象、検索、状態フィルター、上昇額・変動率を含む列別並び替え、ページ移動 |
| シグナル | `signal_history` と `trade_signal` の統合一覧 |
| 24時間ニュース | 重複集約、関連ticker・業種、影響度、方向性フィルター |
| 銘柄詳細 | 評価内訳、価格履歴、ニュース、イベント、外部チャート |

画面規則：

- 起動時は最新Top20を表示する。
- Top20の初期順は総合評価の降順とする。列見出しの初回クリックはその列の降順、以後は降順・昇順を交互に切り替える。選択列が同値の場合は総合評価の降順、tickerの昇順を後続キーとする。
- Top20の前日比はドル建ての「上昇額」と百分率の「変動率」を別列で表示し、それぞれ並び替えできる。
- サマリーカードから最新スキャンの新規追加銘柄一覧へ遷移できる。
- スキャン対象の初期順は総合評価の降順とする。列見出しの初回クリックはその列の降順、以後は降順・昇順を交互に切り替える。選択列が同値の場合は総合評価の降順、tickerの昇順を後続キーとする。
- スキャン対象の前日比は、ドル建ての「上昇額」と百分率の「変動率」を別列で表示し、それぞれ上記の規則で並び替えできる。
- 過去表示は `scan_run_result` の固定値だけを使う。
- DB時刻はUTC、画面表示は利用者のローカル時刻とする。
- ニュース原URLはDBへ保持し、画面から開く場合は日本語翻訳を既定とする。

### 5.2 API

| Method | Path | 入力 | 出力・用途 |
|---|---|---|---|
| GET | `/api/health` | なし | `{"status":"ok"}` |
| GET | `/api/scan-results` | `as_of?`, `run_id?` | 最新または指定履歴のTop20 |
| GET | `/api/scan-targets` | `page`, `page_size`, `search`, `status`, `sort`, `direction` | 対象一覧 |
| GET | `/api/signals` | ページ、検索、種別、状態、ソース、並び順 | 統合シグナル一覧 |
| GET | `/api/market-news` | `hours`（1～168、既定24） | 集約ニュースと件数サマリー |
| GET | `/api/stocks/{stock_id}/detail` | `as_of?`, `score_date?`, `days?` | 銘柄詳細 |
| POST | `/api/scan-targets/refresh` | 最高株価などのJSON object | 市場更新、情報融合、再評価、履歴保存 |

### 5.3 HTTP制約

- POST本文は65,536バイト以下とする。
- JSON object以外のPOST本文を拒否する。
- 数値、ページ、並び順、`hours` をサーバー側で検証する。
- 業務・外部接続・SQLiteの例外はHTTP 400のJSONエラーとして返す。
- 静的ファイルは `Cache-Control: no-store` で配信する。

## 6. データベース設計

### 6.1 方針

- SQLiteを正本DBとして使用する。
- 外部キーを有効化する。
- 日付は `YYYY-MM-DD`、日時はUTC ISO-8601文字列とする。
- 過去表示に必要な値はスナップショットへ複製し、後日のマスター変更から分離する。
- 既存DBは [`app/schema_migrations.py`](../02_Programs/AlphaHunter_AI/app/schema_migrations.py) で非破壊移行する。

### 6.2 主要関係

```mermaid
erDiagram
    stock_master ||--o{ stock_daily : has
    stock_master ||--o| scan_target : current_target
    stock_master ||--o{ scan_target_change : changes
    scan_run ||--o{ scan_run_result : snapshots
    stock_master ||--o{ scan_run_result : ranked
    stock_master ||--o{ news_item : news
    stock_master ||--o{ event_intelligence : events
    stock_master ||--o{ score_daily : scores
    score_daily ||--o{ score_component : components
    stock_master ||--o{ sec_filing : filings
```

### 6.3 テーブル群

| 分類 | テーブル |
|---|---|
| 銘柄・市場 | `stock_master`, `stock_daily`, `data_source` |
| スキャン | `scan_target`, `scan_target_change`, `scan_run`, `scan_run_result` |
| 情報 | `news_item`, `corporate_event`, `event_raw_document`, `event_intelligence`, `event_case_feature` |
| SEC | `sec_filing`, `sec_8k_item`, `sec_form4_transaction`, `sec_sync_state`, `insider_trade` |
| 特徴・評価 | `stock_feature_daily`, `score_daily`, `score_component` |
| シグナル | `signal_history`, `trade_signal`, `signal_outcome`, `signal_outcome_horizon`, `signal_validation_summary` |
| 財務 | `financial_fact`, `financial_analysis`, `financial_sync_state` |
| 類似事例 | `case_master`, `case_event`, `case_library`, `case_snapshot`, `case_outcome`, `similarity_run`, `similarity_match`, `case_validation_summary` |
| バックテスト | `backtest_run`, `backtest_signal`, `backtest_signal_outcome`, `backtest_trade`, `backtest_equity_curve`, `backtest_summary` |
| 運用 | `job_run`, `data_quality_issue`, `ai_usage_log` |

全列・制約の正確な定義は [`app/schema.sql`](../02_Programs/AlphaHunter_AI/app/schema.sql) を参照する。

### 6.4 `news_item`

| 列 | 型 | 制約・意味 |
|---|---|---|
| `news_id` | INTEGER | 主キー |
| `stock_id` | INTEGER | `stock_master` 外部キー、NOT NULL |
| `published_at` | TEXT | 公開日時、NOT NULL |
| `headline` | TEXT | 見出し、NOT NULL |
| `summary` | TEXT | 要約、NULL可 |
| `source_name` | TEXT | 配信元、NULL可 |
| `source_url` | TEXT | 原URL、NULL可 |
| `dedupe_hash` | TEXT | 一意、NOT NULL |
| `sentiment` | REAL | -1～1、NULL可 |
| `relevance_score` | REAL | 0～1、NULL可 |
| `created_at` | TEXT | 作成日時 |

### 6.5 `score_daily` 情報融合列

| 列 | 型 | 既定 | 意味 |
|---|---|---:|---|
| `news_score` | REAL | 0 | 直近7日のニュース評価 |
| `event_continuity_score` | REAL | 0 | 直近30日のイベント継続性 |
| `model_version` | TEXT | `rule-v1` | 情報融合後は `information-fusion-v1` |

情報融合時は `score_component` へ次の2要素をUPSERTする。

| component_name | weight |
|---|---:|
| `NEWS` | 0.15 |
| `EVENT_CONTINUITY` | 0.10 |

### 6.5.1 イベント分類・AI監査列

`event_intelligence` は `classification_method`、`model_version`、`review_status`、`ai_request_id` を保持する。`ai_usage_log` は要求単位で操作、モデル、文書ID、要求ハッシュ、状態、入出力トークン数、推定費用、フォールバック理由、エラー、構造化応答、開始・終了時刻を記録する。

推定費用はAPI応答の実トークン数と設定単価から計算する。同一要求の成功応答は再利用し、重複呼出を行わない。月額上限超過が見込まれる要求は外部送信せず `SKIPPED / BUDGET_LIMIT` として記録する。

### 6.6 `scan_run` と日次一意性

- `scan_date` に一意インデックス `idx_scan_run_date_unique` を設定する。
- 1日につき最新の1runだけを保持する。
- 同日再スキャン時は、旧 `scan_run_result` を削除してから旧 `scan_run` を削除する。
- 移行時に同日runが複数存在する場合は `MAX(run_id)` を残す。

### 6.7 `scan_run_result` スナップショット

Top20表示に必要な次の情報をスキャン時点で固定する。

- ticker、会社名、取引所、業種
- 価格、前日終値、上昇額、変動率、売買代金
- 翌日急変スコア、警告レベル、上昇期待、方向、予測対象日、判定根拠
- Alpha、Risk、Net、Rating、説明
- 対象状態、追加日、最終適格日
- score日、market日、scan日時
- 上場、警告、データ有効性チェック

V1.3追加列：

| 列 | 型 | 意味 |
|---|---|---|
| `industry` | TEXT NOT NULL | 業種。既定は `未分類` |
| `previous_close` | REAL | 直前取引日終値 |
| `price_change` | REAL | `price - previous_close` |
| `price_change_pct` | REAL | 前日比率。前日終値0はNULL |

### 6.8 主要インデックス

| テーブル | インデックス | 用途 |
|---|---|---|
| `news_item` | `UNIQUE(dedupe_hash)` | 記事重複防止 |
| `news_item` | `idx_news_stock_published(stock_id, published_at DESC)` | 7日評価、銘柄詳細 |
| `event_intelligence` | `idx_event_intel_stock_time(stock_id, available_time DESC)` | 30日継続性集約 |
| `scan_run` | `idx_scan_run_date_unique(scan_date)` | 日次一意性 |
| `scan_run_result` | `idx_scan_run_result_datetime(scan_datetime DESC, rank_no)` | 履歴Top20 |

### 6.9 時点整合性

- ニュース評価は基準日以前に公開された直近7日だけを使う。
- 継続性評価は基準日以前に利用可能となった直近30日だけを使う。
- 1回のスキャンで共通のUTC `scan_datetime` を使用する。
- 過去画面では最新の `score_daily`、`stock_daily`、`stock_master` を再結合しない。
- 未来情報を過去評価へ混入させない。

## 7. 設定

設定の正本は [`.env.example`](../02_Programs/AlphaHunter_AI/.env.example) と [`app/config.py`](../02_Programs/AlphaHunter_AI/app/config.py) である。

### 7.1 主要設定

| 変数 | 既定値 | 用途 |
|---|---:|---|
| `MARKET_DATA_PROVIDER` | `moomoo` | 市場データprovider |
| `MOOMOO_OPEND_HOST` | `127.0.0.1` | OpenD host |
| `MOOMOO_OPEND_PORT` | `11111` | OpenD port |
| `MOOMOO_OPEND_PATH` | 環境依存 | OpenD実行ファイル |
| `MOOMOO_OPEND_START_TIMEOUT_SECONDS` | `45` | 自動起動待機 |
| `MOOMOO_MARKET` | `US` | 対象市場 |
| `MOOMOO_ADJUSTMENT` | `qfq` | 株価調整方式 |
| `MOOMOO_REQUEST_INTERVAL_SECONDS` | `0.55` | 市場データ呼出間隔 |
| `MARKET_HISTORY_LIMIT` | `300` | 日足同期の既定対象数 |
| `MARKET_HISTORY_PERIOD` | `6mo` | 初回バックフィル期間 |
| `MARKET_DAILY_SYNC_PERIOD` | `14d` | 日次再取得期間 |
| `MARKET_HISTORY_MINIMUM_ROWS` | `120` | 履歴充足とする確定日足数 |
| `MOOMOO_NEWS_CANDIDATE_LIMIT` | `50` | ニュース候補数 |
| `MOOMOO_NEWS_MAX_ITEMS` | `100` | OpenD 1銘柄最大件数 |
| `MOOMOO_NEWS_REQUEST_INTERVAL_SECONDS` | `3.1` | OpenDニュース呼出間隔 |
| `NEWS_PROVIDER_ORDER` | `alpaca,fmp,opend` | 使用可能provider集合 |
| `FMP_EARNINGS_FUTURE_DAYS` | `45` | 決算予定取得範囲 |
| `SEC_FILINGS_PER_STOCK` | `25` | 1銘柄のSEC最大件数 |
| `SEC_SYNC_STOCK_LIMIT` | `50` | 日次SEC同期の総合評価上位対象数 |
| `FINANCIAL_SYNC_STOCK_LIMIT` | `50` | 日次Companyfacts・財務分析の上位対象数 |
| `SCAN_MAX_PRICE` | 空 | 最高株価。空は上限なし |

### 7.2 秘密情報

次の値は `.env` だけに保存し、文書、Git、配布ZIPへ含めない。

- `ALPACA_API_KEY`
- `ALPACA_API_SECRET`
- `FMP_API_KEY`
- `OPENAI_API_KEY`
- 実連絡先を含む `SEC_USER_AGENT`

## 8. 運用

### 8.1 初期化

```powershell
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python scripts/init_db.py
```

### 8.2 Web起動

```powershell
python scripts/run_web.py
```

または `AlphaHunter_AI_Start.bat` / `AlphaHunter_AI_Release_Start.bat` を使用する。

- `AlphaHunter_AI_Start.bat`: 開発版、`http://127.0.0.1:8765`
- `AlphaHunter_AI_Release_Start.bat`: リリース版、`http://127.0.0.1:8766`

### 8.3 情報取得の定期登録

```powershell
powershell -ExecutionPolicy Bypass -File scripts/register_information_task.ps1
```

既定の登録間隔は15分である。登録前に `.env` の認証情報を設定する。

### 8.4 日次一括処理

```powershell
python scripts/run_pipeline.py
```

`run_pipeline.py` は市場ユニバース、対象一覧、確定日足、SEC、ニュース、財務、特徴量・スコア、翌日急変警告・Top20、シグナル、結果評価、レポート、通知、DBバックアップの順に実行する。各工程は `job_run`、全体は `pipeline_run` に保存する。未実装・未設定工程は理由付き `SKIPPED` とし、途中失敗時は完了済み工程を保持する。

```powershell
# 同一基準日の失敗工程から再開
python scripts/run_pipeline.py --as-of 2026-08-01 --resume

# Windowsへ毎日08:00で登録
powershell -ExecutionPolicy Bypass -File scripts/register_daily_pipeline_task.ps1 -DailyAt "20:00"
```

### 8.5 障害時の挙動

| 障害 | 動作 |
|---|---|
| OpenD停止 | 設定済み実行ファイルから自動起動を試行 |
| OpenD起動タイムアウト | 再スキャンをエラー終了し、JSONエラーを返す |
| Alpaca未設定・失敗 | FMPを継続し、primary成功がなければOpenDへフォールバック |
| FMP未設定・失敗 | Alpacaを継続し、primary成功がなければOpenDへフォールバック |
| FMP決算予定だけ失敗 | provider結果を部分成功として返す |
| SEC User-Agent未設定 | SEC同期をスキップし、ニュース同期を継続 |
| 日次工程の途中失敗 | 全体をFAILED/PARTIAL、後続を理由付きSKIPPEDとして記録し、`--resume`で失敗工程から再開 |
| 業種取得失敗 | 既存業種を保持し、市場価格同期を継続 |
| 外部価格チャート失敗 | DB内価格履歴を使用可能な範囲で表示 |

## 9. 品質保証

### 9.1 自動テスト

実行方法：

```powershell
python -m pytest -q -p no:cacheprovider tests
```

Step 5実装完了時の結果：

```text
96 passed
```

### 9.2 主な検証観点

- OpenD銘柄状態と取引所による除外
- 業種取得失敗時の継続動作
- Alpaca/FMP/OpenDの選択とフォールバック
- ニュース関連判定と重複排除
- ニュース・継続性スコア計算
- AI構造化応答、原文引用検証、応答キャッシュ、月額予算超過時のルールフォールバック
- 要確認イベントをスコア・翌日急変警告から除外
- シグナルの5・10・20営業日満期判定、途中確定防止、過去基準日の未来情報遮断
- 精度集計の再実行時重複防止、`SUPERSEDED`を含む全件評価
- 日次履歴の置換と過去スナップショットの不変性
- Webニュースの24時間範囲、重複集約、方向性分類
- API入力値、ページング、空状態
- OpenD自動起動とタイムアウト

## 10. セキュリティ・制約

- Webサーバーはローカルホストでの利用を前提とする。
- `.env` をGitへ追加しない。
- AI分類は既定で無効とし、APIキーと有効化フラグの両方が設定された場合だけ原文を外部送信する。
- AIへ送信する原文は `AI_MAX_DOCUMENT_CHARS` で制限し、APIキーをログ・状態画面へ出力しない。
- 配布ZIPから認証情報、仮想環境、キャッシュ、DB journalを除外する。
- SECのアクセス方針に従い、実在する連絡先をUser-Agentへ設定する。
- 外部記事本文を無制限に保存せず、見出し、要約、URL、評価用メタデータを中心に保持する。
- 本システムの出力だけで売買判断を自動化しない。

## 11. 実装トレーサビリティ

| 設計項目 | 実装 | 主なテスト |
|---|---|---|
| OpenD自動起動 | `app/opend_process.py` | `tests/test_opend_process.py` |
| 取引可能銘柄フィルター | `app/market_data.py` | `tests/test_market_data.py` |
| 銘柄・業種同期 | `app/moomoo_universe.py` | `tests/test_moomoo_universe.py` |
| Alpaca/FMP取得 | `app/news_providers.py` | `tests/test_news_providers.py` |
| 情報融合・再評価 | `app/news_intelligence.py` | `tests/test_news_intelligence.py` |
| 統合スコアV3・網羅率 | `app/score_engine.py`, `app/scoring.py`, `scripts/recalculate_scores.py`, `scripts/score_status.py` | `tests/test_score_engine.py`, `tests/test_scoring.py` |
| イベント規則 | `app/event_engine/rule_classifier.py`, `config/events/event_rules.json` | `tests/test_event_engine.py` |
| AI併用イベント分類・予算監査 | `app/event_engine/ai_classifier.py`, `scripts/ai_classification_status.py` | `tests/test_ai_event_classifier.py` |
| シグナル結果確定・精度集計 | `app/signal_validation.py`, `scripts/evaluate_signal_outcomes.py`, `scripts/signal_validation_report.py` | `tests/test_signal_validation.py`, `tests/test_backtest_engine.py` |
| スコア | `app/scoring.py` | 関連スコアテスト |
| Web payload・再スキャン | `app/web_dashboard.py` | `tests/test_web_dashboard.py` |
| 再スキャン進捗 | `app/scan_progress.py`, `scripts/run_web.py`, `web/app.js` | `tests/test_scan_progress.py`, `tests/test_web_dashboard.py` |
| HTTP API | `scripts/run_web.py` | `tests/test_web_dashboard.py` |
| スキーマ・移行 | `app/schema.sql`, `app/schema_migrations.py` | `tests/test_design_schema.py` |
| 日次パイプライン・再開 | `app/pipeline.py`, `scripts/run_pipeline.py` | `tests/test_pipeline.py` |
| DBバックアップ | `app/backup.py`, `scripts/backup_database.py` | `tests/test_pipeline.py` |
| SEC・財務定常運用 | `app/sec_operations.py`, `scripts/run_financial_pipeline.py`, `scripts/sec_financial_status.py` | `tests/test_sec_operations.py`, `tests/test_sec_edgar.py`, `tests/test_financial_engine.py` |

## 12. 変更履歴

| 文書版 | 製品版 | 日付 | 変更 |
|---|---|---|---|
| 1.3 | 1.3.0 | 2026-08-01 | スキャン対象一覧の初期順、列クリック時の昇降順切替、総合評価を第2キーとする並び替え規則を追記 |
| 1.3 | 1.3.0 | 2026-08-01 | Step 1確定日足基盤を実装。300銘柄バックフィル、差分同期、品質検査、ジョブ記録、provider再開・補完を追加 |
| 1.3 | 1.3.0 | 2026-08-01 | Step 2日次パイプラインを実装。工程別記録、失敗工程からの再開、明示的SKIPPED、DBバックアップ、Windows日次登録を追加 |
| 1.3 | 1.4.0 | 2026-08-01 | Step 2運用監査を反映。現行工程、外部設定によるスキップ、実行履歴、バックアップ整合性、Windowsタスクのログオン・電源条件を明記 |
| 1.3 | 1.4.0 | 2026-08-01 | V1.4.0配布仕様を反映。リリースポート8766、整合性検査済みDB、Markdown仕様書、秘密情報・一時ファイル除外、ZIP・SHA256生成を明記 |
| 1.3 | 1.3.0 | 2026-08-01 | Web再スキャンを非同期化し、7工程の待機・実行中・完了・一部失敗・失敗・未実施を表示する進捗画面を追加 |
| 1.3 | 1.3.0 | 2026-08-01 | Step 3 SEC・財務定常運用を実装。認証検査、上位50銘柄制限、ジョブ・品質記録、取得率レポートを追加 |
| 1.3 | 1.3.0 | 2026-08-01 | Step 4 統合スコアV3を実装。未取得項目の除外、根拠・網羅率保存、低網羅率の評価上限、全6,346対象の再計算を追加 |
| 1.3 | 1.3.0 | 2026-08-01 | Step 5 ルール優先のAI併用イベント分類を実装。原文根拠検証、信頼度審査、月額予算・回数制御、キャッシュ、監査ログ、画面表示を追加 |
| 1.3 | 1.3.0 | 2026-08-01 | Step 6 シグナル検証を実装。5・10・20営業日の段階確定、費用控除後リターン、全件追跡、精度集計、日次工程を追加 |
| 1.3 | 1.3.0 | 2026-08-01 | スキャン対象一覧の前日比を上昇額・変動率へ分割し、各列の並び替え仕様を追記 |
| 1.3 | 1.3.0 | 2026-08-01 | Word 3文書をMarkdown正本へ統合。V1.3.0の情報融合、Top20、ニュース画面、DB、運用を実装準拠で整理 |
| 1.1 | 1.1.x | 2026-07-25 | スキャン対象管理、Web画面、履歴保存を追補 |
| 1.0 | 1.0 | 2026-07-18 | 初版 |

### 12.1 翌営業日・極端値動き警告（2026-08-01追加）

目的は「翌営業日に50%以上上昇する銘柄」の断定ではなく、上下どちらかへ50%以上動く可能性が相対的に高い銘柄を事前警告することである。急変リスクと上昇期待は別スコアとし、急変リスクを売買方向の推奨として扱わない。

処理順は次のとおりとする。

1. OpenDスクリーナーの現在値と実際の前日終値を `market_snapshot` へ保存する。
2. 調整済み日足、出来高倍率、当日変動率、時価総額、直近の増資・株式分割、公開済みニュースを使用し、暫定急変リスクを算出する。
3. 急変リスクの高い銘柄をニュース取得候補の先頭へ配置する。
4. ニュース・イベントを再評価し、最終急変リスクと上昇期待を `extreme_move_alert` へ保存する。
5. 急変リスク70以上は `EXTREME_MOVE_RISK` シグナルとして警告する。50以上70未満は注意表示、50未満は通常表示とする。

利用条件と時点整合性：

- 現在値を確定日足へ混入させない。確定日足は `stock_daily.is_final=1` の行だけを使用する。
- 価格比較には原則として調整済み終値を使用し、分割による見かけ上の騰落を除外する。
- 休日は新しい日足を生成せず、最後の取引日の終値またはOpenDの `previous_close_price` を前日終値として扱う。
- ニュースは `published_at`、イベントは `available_time` が判定時刻以前の情報だけを使用する。
- 予測対象日は次の平日を表示する。取引所休場日の厳密な補正は将来拡張とする。
- 根拠は `factors_json` に保存し、画面のツールチップで確認できるようにする。

主なテーブル：

| テーブル | 用途 |
|---|---|
| `market_snapshot` | 現在値、実前日終値、出来高倍率などの時点スナップショット |
| `stock_daily` | 調整済み確定日足。`is_final=1` のみ評価対象 |
| `extreme_move_alert` | 急変リスク、警告レベル、上昇期待、方向、対象日、根拠 |
| `signal_history` | 高リスク時の `EXTREME_MOVE_RISK` 警告履歴 |

Top20とスキャン対象画面の「翌日急変」列はクリックごとに降順・昇順を切り替え、同値時は総合評価の降順とする。セル内は急変スコアと上昇期待を分けて表示する。両画面の既定順は総合評価の降順である。Top20履歴では警告値も `scan_run_result` に固定し、後日の再評価で過去表示が変化しないようにする。

検証は未来情報を遮断した時点再現方式で行う。`scripts/backtest_extreme_moves.py --start YYYY-MM-DD --end YYYY-MM-DD` は、各判定日の次の確定日足について絶対騰落率50%以上を正解とし、precisionとrecallを出力する。

## 13. 更新チェックリスト

実装変更時は、該当項目を確認する。

- [ ] 製品版・文書版・`last_reviewed` を更新した
- [ ] 構成図または処理フローを更新した
- [ ] APIのpath、method、入力、出力を更新した
- [ ] DB表・列・制約・インデックスを `schema.sql` と照合した
- [ ] 環境変数と既定値を `.env.example` と照合した
- [ ] 障害時のフォールバックを記載した
- [ ] テスト件数と主要検証観点を更新した
- [ ] 実装トレーサビリティを更新した
- [ ] 秘密情報が含まれていないことを確認した
