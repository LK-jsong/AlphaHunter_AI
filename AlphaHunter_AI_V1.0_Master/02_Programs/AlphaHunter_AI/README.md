# AlphaHunter AI

AlphaHunter AIは、米国株候補をイベント、SEC開示、財務、値動き、過去事例から分析するローカル研究システムです。本システムは投資判断の補助を目的とし、自動売買や利益を保証するものではありません。

旧バージョンごとの詳細なコマンドは[README_LEGACY.md](README_LEGACY.md)、Knowledge Graphの設計詳細は[KNOWLEDGE_GRAPH_DESIGN.md](KNOWLEDGE_GRAPH_DESIGN.md)を参照してください。

## 動作環境

- Python 3.11以上（開発確認環境：Python 3.12）
- SQLite（Python標準ライブラリを使用）
- Windows PowerShell、macOS、またはLinux

## セットアップ

プロジェクトディレクトリへ移動し、仮想環境と依存ライブラリを準備します。

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

macOS/Linuxでは次のコマンドで仮想環境を有効化します。

```bash
source .venv/bin/activate
```

## SQLiteの初期化

次のコマンドで`data/alphahunter.db`を作成し、分析に必要なテーブルを初期化します。既存テーブルや登録済みデータは削除されないため、再実行できます。

```powershell
python scripts/init_db.py
```

成功時の表示：

```text
Database initialized successfully.
```

デモ銘柄を登録する場合：

```powershell
python scripts/seed_demo.py
```

## 基本的な分析の実行例

CSVのサンプル行情を取り込み、スコアを再計算して候補銘柄を表示します。

```powershell
python scripts/import_market_data.py --ticker VEEE --ticker MRAI --ticker NXTC --provider csv
python scripts/update_scan_targets.py
python scripts/recalculate_scores.py --scan-targets
python scripts/run_daily_scan.py
```

`sync_moomoo_universe.py` は OpenD の米国株スクリーナーを全ページ取得し、評価前に対象ユニバースとスコアを更新します。選定閾値は最高株価だけで、最低売買代金・最低時価総額・データ有効日数による除外は行いません。取引所がNASDAQ・NYSE・AMEXのいずれかで、OpenDの銘柄状態が通常かつ取引停止でない銘柄だけを評価します。OTC、上場廃止、取引停止、コード変更中などの取引制限銘柄は評価前に除外されます。全候補を評価した後、スキャン履歴には評価値上位20銘柄を保存します。最高株価の初期値は `.env` の `SCAN_MAX_PRICE` で変更できます。Web画面の「再スキャン」はOpenDの接続を確認し、停止中なら `MOOMOO_OPEND_PATH` の実行ファイルを自動起動してから処理を続行します。起動待機時間は `MOOMOO_OPEND_START_TIMEOUT_SECONDS` で変更できます。

## 確定日足のバックフィルと日次同期

現在値の `market_snapshot` と確定日足の `stock_daily` は分離されています。初回は、履歴が120日未満の総合評価上位300銘柄をバックフィルします。

```powershell
python scripts/sync_daily_history.py --backfill --limit 300
```

OpenDの過去ローソク足利用枠が不足した場合は、取得済み銘柄を除外して再開できます。研究用途のYahooデータで補完する場合：

```powershell
python scripts/sync_daily_history.py --backfill --limit 300 --provider yahoo
```

日次差分同期は直近14日を再取得し、実行日当日の未確定足を保存しません。

```powershell
python scripts/sync_daily_history.py --limit 300
```

実行結果は `job_run`、不正OHLC、履歴不足、provider失敗は `data_quality_issue` へ記録されます。

## 当初計画との差分と実装ロードマップ

2026-08-01のStep 2着手前に、実装を当初計画と照合した結果です。スキャン対象一覧、Top20、前日比の上昇額・変動率分離、列見出しによる昇順・降順切替、総合評価を第2ソートキーとする並び順、および「翌日急変」警告の画面表示は実装済みでした。一方、データ取得から検証・通知までを毎日自動で閉ループ実行する部分は未完成でした。

| 領域 | 現在の実装 | 当初計画との差分 | 対応Step |
|---|---|---|---|
| 確定日足 | OpenD/Yahoo/CSVから取得し、`stock_daily`へ確定足として保存 | 対応済み | Step 1 完了 |
| 日次パイプライン | 個別スクリプトと簡易直列実行のみ | 工程別記録、部分失敗、再開、バックアップ、日次タスクが不足 | Step 2 |
| SEC・財務 | 上位対象の定常同期、認証検査、ジョブ・品質記録、状態レポートを実装 | 外部同期は実在する連絡先の設定待ち | Step 3 実装完了 |
| 特徴量・スコア | 市場・ニュース・イベント・内部者・財務を統合スコアV3で再計算 | 未取得項目の除外、根拠、網羅率、低網羅率の評価上限制御まで対応 | Step 4 実装完了 |
| イベント分析 | ルール優先のAI併用分類、原文根拠、信頼度審査、予算・回数制御、監査ログを実装 | 外部AIの実呼び出しは明示設定とAPIキー投入後に開始 | Step 5 実装完了 |
| シグナル検証 | 5/10/20営業日後の段階確定、費用控除後リターン、精度集計、日次工程を実装 | 実績値は各シグナルの期間満了後に蓄積 | Step 6 実装完了 |
| 過去事例 | ケース・類似度・Knowledge GraphのスキーマとCLIあり | ケースの継続蓄積、母集団形成、画面参照が不足 | Step 7 |
| ペーパートレード | バックテスト用テーブルとCLIあり | 当初計画の60日検証、日次更新、画面が不足 | Step 8 |
| レポート | 個別CLIレポートあり | 日次・週次レポートの自動生成と保存が不足 | Step 9 |
| 通知・設定・監視 | 一部設定は`.env`で管理 | 通知、予算追跡、ジョブ監視、画面設定が不足 | Step 10 |

自動売買、Tick/板情報、高額なオプション・SNSデータ、機械学習による重み最適化、クラウド/PostgreSQL移行は、当初から研究版の必須範囲外として保留します。

### Step 1 実施結果：確定日足の整備

- `app/daily_history.py` と `scripts/sync_daily_history.py` を追加し、初回バックフィルと直近差分同期を分離しました。
- 実行日当日の未確定足を除外し、OHLC・出来高を検証してから `is_final=1` でupsertします。
- OpenDの取得枠を使い切った場合に、履歴が不足する銘柄だけをYahooで再開できるようにしました。
- 取得結果を `job_run`、不正値・履歴不足・provider失敗を `data_quality_issue` に記録します。
- Yahoo上のクラス株ティッカーは `PBR.A` から `PBR-A` のように変換します。
- テストを追加し、Step 1完了時点で全74件が成功しました。

実データ確認では、確定日足44,580行、対象359銘柄、120日以上の履歴を持つ銘柄353件、期間2026-01-26から2026-07-31でした。不正な確定OHLCは0件です。未解決事項として履歴不足6件とprovider取得失敗10件が残っており、次回のバックフィルで再試行します。

### Step 2 実施結果：日次パイプラインの統合

1. `市場ユニバース → スキャン対象 → 確定日足 → SEC → ニュース → 財務 → 特徴量・スコア → 翌日急変警告・Top20 → シグナル → 結果評価 → レポート → 通知 → DBバックアップ` の順序を1コマンドに固定しました。
2. パイプライン全体を `pipeline_run`、各工程を `job_run` に記録し、開始・終了・状態・処理件数・メッセージを確認可能にしました。
3. 各工程を独立プロセス・トランザクションとして実行し、途中で失敗しても完了済みデータを保持します。`--resume` では成功済み工程を再実行せず、失敗工程から再開します。
4. 後続Stepで実装する工程は成功扱いにせず、理由付きの `SKIPPED` として記録します。
5. 整合性検査付きのSQLiteオンラインバックアップと、Windowsタスクスケジューラへ日次登録するPowerShellスクリプトを追加しました。
6. 正常終了、部分成功、途中失敗、再開、SKIPPED、バックアップ、同日シグナル再実行を自動テストし、全79件が成功しました。子工程が失敗件数を返した場合は、終了コードが0でも親を `PARTIAL` として記録します。同日再実行時は最新候補だけを `OPEN`、旧候補を `SUPERSEDED` として履歴保持します。実DBでも工程記録と `integrity_check=ok` のバックアップを確認しました。

Step 2実装後の日次実行コマンド：

```powershell
python scripts/run_pipeline.py
```

失敗した同一基準日の処理を、成功済み工程の次から再開します。

```powershell
python scripts/run_pipeline.py --as-of 2026-08-01 --resume
```

保守確認では `--from-stage DB_BACKUP` のように開始工程を限定できます。開始前の工程、認証情報が未設定の工程、後続Stepの工程は、理由付きの `SKIPPED` として `job_run` に残ります。実行結果はJSONでも表示されます。

Windowsへ毎日08:00のタスクを登録する場合は、管理権限を持つPowerShellで次を実行します。時刻は `-DailyAt` で変更できます。

```powershell
powershell -ExecutionPolicy Bypass -File scripts/register_daily_pipeline_task.ps1 -DailyAt "20:00"
```

### 2026-08-01 本番運用確認結果

Windowsタスクスケジューラへの実登録と、外部データを使用した日次パイプラインの実行を確認しました。

| 確認項目 | 結果 |
|---|---|
| Windowsタスク名 | `AlphaHunter AI Daily Pipeline` |
| タスク状態 | `Ready` |
| 実行時刻 | 毎日08:00（次回確認日時：2026-08-02 08:00） |
| 完全パイプライン | `pipeline_run_id=2`。OpenD日足枠不足を含むため履歴上は`PARTIAL` |
| 補完後の再計算 | `pipeline_run_id=3 / SUCCESS` |
| 確定日足 | 82,067行、659銘柄、2026-07-31まで |
| 120日以上の履歴 | 652銘柄 |
| Top20 | 20件 |
| 最新OPENシグナル | 20件 |
| 旧シグナル | 同日再計算前の20件を`SUPERSEDED`として履歴保持 |
| 翌日急変評価 | 6,346銘柄 |
| 最終バックアップ | 47,677,440バイト、`integrity_check=ok` |
| 自動テスト | 79件成功 |

OpenDの過去ローソク足利用枠不足により初回日足同期は300銘柄中50銘柄の完了でした。Yahooの直近差分同期で300/300銘柄・4,200行を補完し、続く6か月バックフィルで300/300銘柄・37,487行を保存してから、特徴量、スコア、翌日急変警告、Top20、シグナル、バックアップを再確定しました。

Alpaca、FMP、OpenD、Yahooを使用する工程は実行済みです。SECは実在する連絡先を含む `SEC_USER_AGENT` が未設定のため、SEC提出書類とそれに依存する財務工程を理由付き `SKIPPED` としました。SEC工程を有効にするには `.env` の次の値を実際のアプリケーション名と連絡先へ変更してください。

```dotenv
SEC_USER_AGENT=AlphaHunterAI your-real-email@example.com
```

日次パイプラインでは、子工程が失敗件数を返した場合、プロセス終了コードが0でも工程とパイプラインを `PARTIAL` として記録します。同じ基準日にシグナルを再計算した場合、最新候補だけを `OPEN` とし、対象外になった旧候補は削除せず `SUPERSEDED` とします。

#### Step 2 現行実装監査（2026-08-01）

Step 2のパイプライン制御基盤は実装済みです。工程別の独立実行、`job_run`記録、`SUCCESS` / `PARTIAL` / `FAILED` / `SKIPPED`、失敗工程からの `--resume`、`--from-stage`、SQLiteオンラインバックアップを確認しています。

現在の実行工程は次のとおりです。

| 工程 | 現在の状態 |
|---|---|
| 市場ユニバース、スキャン対象、確定日足 | 有効 |
| ニュース、特徴量・統合スコア | 有効 |
| 翌日急変警告・Top20、シグナル | 有効 |
| 5・10・20営業日シグナル結果評価 | Step 6により有効 |
| SEC提出書類、財務取得・分析・反映 | `SEC_USER_AGENT`がプレースホルダーのため理由付き `SKIPPED` |
| レポート | Step 9まで理由付き `SKIPPED` |
| 通知 | Step 10まで理由付き `SKIPPED` |
| DBバックアップ | 有効 |

実DBには3回のパイプライン履歴があります。`pipeline_run_id=2`はOpenDの日足取得枠不足により `PARTIAL`、補完後に特徴量工程以降を実行した `pipeline_run_id=3` は `SUCCESS` です。バックアップは6世代あり、最新47,677,440バイトの `integrity_check=ok` を再確認しました。

Windowsタスク `AlphaHunter AI Daily Pipeline` は有効な `Ready` 状態で、毎日08:00、次回2026-08-02 08:00に設定されています。スケジュールからはまだ実行されていません。現在は「ユーザーがログオン中のみ実行」「バッテリー時は開始しない」「最長4時間」の設定であるため、ログオフ状態を含む完全無人運用が必要な場合はタスク登録方式を変更してください。OpenDの日足利用枠不足が再発した場合、パイプラインはデータを保持したまま `PARTIAL` となり、Yahoo補完または利用枠回復後の再開が必要です。

### Step 3 実施結果：SEC・財務の定常運用化

SEC・財務処理を、無制限の全銘柄同期から総合評価上位銘柄の段階的な同期へ変更しました。既定は上位50銘柄で、SECのアクセス負荷と日次処理時間を制御します。

```dotenv
SEC_SYNC_STOCK_LIMIT=50
FINANCIAL_SYNC_STOCK_LIMIT=50
SEC_FILINGS_PER_STOCK=25
```

一括実行：

```powershell
python scripts/run_financial_pipeline.py --as-of 2026-08-01
```

処理順は `認証検査 → CIK更新 → SEC提出書類 → Companyfacts → 財務分析 → 財務スコア反映 → Top20再保存 → 状態レポート` です。提出書類は8-K、10-K、10-Q、S-1、S-3、424B5、Form 4、13D、13Gを対象とし、公開時点、原文ハッシュ、抽出イベント、8-K項目、Form 4取引を保存します。Companyfactsは設定済み概念を期間・提出日単位で重複排除して保存します。

各同期は次を記録します。

- `job_run`: 対象数、完了数、保存数、成功・部分成功・失敗・スキップ
- `sec_sync_state` / `financial_sync_state`: 銘柄ごとの最終同期状態
- `data_quality_issue`: 認証未設定、CIK不足、provider失敗、CIK対応率不足

認証情報を表示せず、準備状態と取得率を確認できます。

```powershell
python scripts/sec_financial_status.py --limit 50
```

2026-08-01の実DBプリフライト結果は、対象6,346銘柄、運用対象上位50銘柄、CIK・SEC提出書類・財務ファクトはいずれも0件でした。`SEC_USER_AGENT`がプレースホルダーのため、CIK更新ジョブ`job_run_id=53`を理由付き`SKIPPED`として記録しています。実在する連絡先を設定後、上記一括コマンドまたは次回の日次パイプラインから外部同期を開始します。

### Step 4 実施結果：特徴量・スコアの統合再計算

`app/score_engine.py` に統合スコアV3（`score-fusion-v3`）を実装しました。市場、ニュース、イベント継続性、実流通株式数、Form 4内部者取引、SEC財務分析を基準日時点のデータだけで集約します。

- 未取得のソーシャル、オプション、財務、内部者等を0点または代理値として扱わず、計算分母から除外します。
- 利用可能な各項目と算定根拠を `score_component` へ保存し、`DATA_COVERAGE` でAlpha/Riskの網羅率を記録します。
- 20本以上の確定日足がある銘柄は出来高・1/5/20日騰落率・移動平均・高値更新を使用します。履歴が短い銘柄は実スナップショットの出来高だけを使用し、テクニカルを未取得とします。
- 網羅率に応じてNetを信頼度補正し、Alpha網羅率40%未満は `FOCUS` / `TRIAL` にせず最大 `WATCH`、60%未満は最大 `TRIAL` とします。
- ニュース取得後、財務分析後、日次特徴量工程のいずれから実行しても同じ計算器で再評価します。

再計算と状態確認：

```powershell
python scripts/recalculate_scores.py --scan-targets --as-of 2026-08-01
python scripts/score_status.py --as-of 2026-08-01
```

2026-08-01の実DBでは、対象6,346銘柄を失敗0件で再計算し、Top20と翌日急変警告を再確定しました。確定日足によるテクニカル評価は659銘柄、ニュース4銘柄、イベント継続性12銘柄で利用可能でした。平均Alpha網羅率は21.59%、最大60.00%です。SEC未設定のため財務・実流通株式数・Form 4の網羅率が低く、低網羅率の評価上限制御が働いています。

### Step 5 実施結果：イベント分析のAI併用運用

ニュースとSEC文書のイベント分類を、監査可能なルール分類を必ず先に実行し、設定時だけAI分類を追加するハイブリッド方式へ変更しました。

- AIはResponses APIのStructured Outputsで、既存タクソノミー内のイベントコード、信頼度、要約、原文引用をJSON Schemaに従って返します。
- 引用が入力原文の完全一致部分文字列でない候補は採用しません。ルール分類の根拠もキーワードだけでなく原文周辺の引用へ変更しました。
- AI信頼度が0.45未満の候補は破棄し、0.45以上かつ運用閾値未満は `REVIEW_REQUIRED` とします。要確認イベントはスコアと翌日急変警告の計算から除外します。
- `event_intelligence` に分類方式、モデル版、審査状態、AI要求IDを保存し、画面のニュース欄にも分類方式・信頼度・根拠引用を表示します。
- 月額予算、1実行の最大呼出回数、文書文字数を制限します。同一入力・モデルの成功応答は再利用し、重複課金を避けます。
- `ai_usage_log` に成功、失敗、予算超過によるスキップ、トークン数、推定費用、フォールバック理由、応答を保存します。AI障害時もルール分類で処理を継続します。

既定は安全のためAI無効です。外部APIを有効にする場合だけ、`.env` に次を設定してください。

```dotenv
OPENAI_API_KEY=your-openai-api-key
AI_CLASSIFICATION_ENABLED=true
AI_CLASSIFICATION_MODEL=gpt-5.6-luna
AI_MAX_CALLS_PER_RUN=50
AI_MAX_DOCUMENT_CHARS=12000
AI_MIN_CONFIDENCE=0.65
MAX_AI_MONTHLY_USD=20
AI_INPUT_USD_PER_MTOK=1.0
AI_OUTPUT_USD_PER_MTOK=6.0
```

認証情報を表示せず、設定状態・当月利用量・残予算・AI分類件数・要確認件数を確認できます。

```powershell
python scripts/ai_classification_status.py
```

2026-08-01の実DBにはスキーマ移行を適用済みです。現時点は `AI_CLASSIFICATION_ENABLED=false`、イベント18件はルール分類、AI要求0件、推定費用0 USD、要確認0件、月額残予算20 USDです。明示的に有効化するまで外部送信と課金は発生しません。

### Step 6 実施結果：シグナルの5・10・20営業日検証

日次スキャンで保存した全シグナルを、成功・失敗や現在の `OPEN` / `SUPERSEDED` 状態にかかわらず追跡する検証工程を実装しました。

- シグナルは当日終値後に生成されたものとし、次の確定日足の始値をエントリー価格にします。
- 5、10、20本の確定日足がすべて揃った期間だけを確定します。途中の価格を期間満了値として保存しません。
- `--as-of` 以前の確定日足だけを使用し、過去日時での検証時に将来データを参照しません。
- 既定ではエントリー・イグジットの両側に25bpsのスリッページを反映し、費用控除前・控除後リターン、期間最大上昇率、最大下落率、+20%・+50%・+100%到達を保存します。
- 5日満了時は `PARTIAL`、20日満了時は `COMPLETED` とし、再実行時は同じシグナル・期間を更新するため重複しません。
- 全体およびシグナル種別ごとに、評価対象数、評価済み数、平均・中央値リターン、プラス率、最大上昇・下落、各到達率を `signal_validation_summary` へ保存します。
- 日次パイプラインの `SIGNAL_OUTCOMES` 工程を有効化しました。

結果確定と状態確認：

```powershell
python scripts/evaluate_signal_outcomes.py --as-of 2026-08-01
python scripts/signal_validation_report.py --as-of 2026-08-01 --include-signal-types
```

2026-08-01の実DBへ移行・集計を適用しました。保存済み40シグナルはいずれも2026-08-01生成で、同日基準では次営業日のエントリー価格がまだ存在しないため、評価対象0件・確定結果0件です。これは未成熟シグナルを途中確定しない設計どおりの結果であり、今後の日次パイプラインで5、10、20営業日ごとに自動確定されます。

## 情報取得パイプライン

市場データはOpenD、公式開示はSEC EDGAR、上位50銘柄のニュースはAlpaca（Benzinga）、企業プレスリリースと決算予定はFMPから取得します。AlpacaまたはFMPが未設定・障害の場合だけ、OpenDニュース検索へフォールバックします。

最初に`.env.example`を`.env`へコピーし、`SEC_USER_AGENT`へ実際の連絡先メールアドレス、AlpacaとFMPのAPI認証情報を設定してください。`.env`はGitへコミットしないでください。

```dotenv
SEC_USER_AGENT=AlphaHunterAI your-real-email@example.com
ALPACA_API_KEY=your-alpaca-key
ALPACA_API_SECRET=your-alpaca-secret
FMP_API_KEY=your-fmp-key
NEWS_PROVIDER_ORDER=alpaca,fmp,opend
```

公式開示、ニュース、プレスリリース、決算予定をまとめて同期します。

```powershell
Copy-Item .env.example .env
python scripts/run_information_pipeline.py
```

Windowsで15分ごとの定期取得を登録する場合は、認証情報設定後に次を実行します。

```powershell
powershell -ExecutionPolicy Bypass -File scripts/register_information_task.ps1
```

財務分析を実行します。

```powershell
python scripts/run_financial_pipeline.py
python scripts/financial_report.py --ticker MRAI
```

## Webダッシュボード

評価ランキング、スキャン対象一覧、シグナル一覧をブラウザで確認できます。評価ランキングで銘柄を選択すると、評価項目ごとの結果・理由・配点と株価推移を表示します。株価推移は内部DBではなく、moomoo OpenDを優先し、取得できない場合はYahoo Financeから取得します。

```powershell
python scripts/run_web.py
```

開発版は `http://127.0.0.1:8765`、リリース版は `http://127.0.0.1:8766` を使用します。`AlphaHunter_AI_Start.bat` は開発版を8765で、`AlphaHunter_AI_Release_Start.bat` はリリース版を8766で起動します。両方を同時に起動して比較できます。

### V1.4.0 リリース版

配布フォルダー、ZIP、SHA256チェックサムは `03_Releases` に生成します。

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build_release.ps1
```

生成物：

- `03_Releases/AlphaHunter_AI_V1.4.0/`
- `03_Releases/AlphaHunter_AI_V1.4.0.zip`
- `03_Releases/AlphaHunter_AI_V1.4.0.sha256`

配布版はリリースフォルダー内の `AlphaHunter_AI_Release_Start.bat` で起動し、`http://127.0.0.1:8766` を使用します。`.env`、仮想環境、キャッシュ、DB journal、バックアップ履歴は含めず、整合性検査済みのSQLiteスナップショットとMarkdown仕様書を含みます。

画面上で最高株価を設定できます。「再スキャン」はOpenDの市場データを更新して対象リストを再判定し、ニュース取得前の総合評価上位50銘柄だけを対象にAlpacaニュースとFMP企業情報を一括取得します。関連銘柄が一致する項目を重複排除して保存し、直近7日間のニュース材料と直近30日間のSECを含むイベント継続性を総合スコアへ反映した後、結果と閾値を履歴へ保存します。Alpaca/FMPが利用できない場合はOpenDニュースへフォールバックします。スキャン履歴セレクター、または評価ランキング横の `＜` `＞` から過去・最新のランキングと当時の閾値を参照できます。

「再スキャン」を押すと進捗画面を表示し、次の実処理を一覧で確認できます。状態は `実施待ち`、`実施中`、`完了`、`一部失敗`、`失敗`、`未実施` のいずれかで、処理中は1秒ごとに自動更新されます。画面を再読み込みしてもサーバー内で実行中のジョブへ再接続します。同時に複数の再スキャンは開始しません。

市場データ更新に失敗した場合はYahoo Financeで既存対象の価格更新を試みます。Yahooも利用できない場合、進捗画面で `再試行`、`保存データで続行`、`ニュースのみ続行`、`中止` を選択できます。保存データでの続行は基準日の鮮度を検査し、既定では3営業日以内だけ許可します。縮退実行は対象銘柄を固定し、スキャン履歴を `PARTIAL` として保存します。ジョブ状態はSQLiteへ保存されるため、サーバー再起動で中断した場合も判断画面から再開できます。鮮度とYahooフォールバックは `.env` の `STORED_MARKET_FRESH_DAYS`、`STORED_MARKET_MAX_AGE_DAYS`、`YAHOO_FALLBACK_ENABLED`、`YAHOO_FALLBACK_TARGET_LIMIT` で調整できます。

1. OpenD接続
2. 市場データ更新
3. スキャン対象選定
4. 急変リスク予備判定
5. ニュース・企業情報取得
6. 急変リスク再判定
7. Top20保存

開始APIは `POST /api/scan-targets/refresh`、状態取得APIは `GET /api/scan-targets/refresh-status?job_id=...` です。開始APIは処理完了を待たず、HTTP 202とジョブIDを返します。工程失敗時は実行中工程を `失敗`、後続工程を `未実施` として理由を表示します。

Alpacaは50銘柄を一括指定してページング取得します。OpenDへフォールバックした場合は検索制限（30秒あたり10回）を守るため、50銘柄の取得に約2分30秒以上かかります。対象数、OpenDの最大取得件数、呼び出し間隔は `.env` の `MOOMOO_NEWS_CANDIDATE_LIMIT`、`MOOMOO_NEWS_MAX_ITEMS`、`MOOMOO_NEWS_REQUEST_INTERVAL_SECONDS` で変更できます。

スキャン対象一覧は総合評価の降順、株価の昇順、銘柄コードの昇順を初期表示順とし、検索・状態フィルター・ページ移動に対応しています。シグナル一覧はシグナル履歴と売買シグナルを統合して表示し、対象データがない場合は空状態を表示します。

各スキャンでは同一のUTC `scan_datetime` を `scan_target`、`scan_target_change`、`scan_run`、`scan_run_result` に保存します。スキャン履歴は日ごとに1セットだけ保存し、同じ日に再スキャンした場合はその日の前回結果を最新結果で置き換えます。履歴表示は選択した `scan_run.run_id` に対応する `scan_run_result` のスナップショットを参照するため、別の日の最新スコアが変化しても過去画面は変わりません。

## Knowledge Graph Engine

Knowledge Graph Engineは、SQLite内のデータから以下のノードを作成します。

- `COMPANY`: 銘柄・会社
- `EVENT`: イベント分析結果
- `FILING`: SEC提出書類
- `PERSON`: Form 4の報告者・インサイダー
- `CASE`: 過去事例

ノード間には`HAS_EVENT`、`FILED`、`DISCLOSES`、`INSIDER_OF`、`TRANSACTED`、`ABOUT`、`SIMILAR_TO`の関係が作成されます。外部のGraph Databaseは不要です。

### グラフの構築

現在利用可能な全データから構築します。

```powershell
python scripts/build_knowledge_graph.py
```

過去時点の情報だけで構築する場合：

```powershell
python scripts/build_knowledge_graph.py --as-of 2026-07-22
```

`--as-of`より後に利用可能になったイベントやSEC情報は除外されます。バックテストでは未来情報の混入を防ぐため、必ず基準時点を指定してください。

成功例：

```text
Knowledge graph build 1 completed: entities=6, relations=0, as_of=2026-07-22
```

- `entities`: 作成されたノード数
- `relations`: 作成された関係数
- `as_of`: 取り込んだ情報の基準時点

グラフは再構築方式のため、同じ入力で再実行してもノードや関係は重複しません。

### 銘柄の関係を参照

MRAIの直接的な関係を表示します。

```powershell
python scripts/knowledge_graph_report.py --ticker MRAI
```

SEC提出書類から抽出イベントまで含め、2階層を探索します。

```powershell
python scripts/knowledge_graph_report.py --ticker MRAI --depth 2
```

特定種類の関係だけを表示します。

```powershell
python scripts/knowledge_graph_report.py `
  --ticker MRAI `
  --depth 2 `
  --relation HAS_EVENT `
  --relation FILED
```

`--depth`には0から5を指定できます。データ量が多い場合は1または2を推奨します。

### 関係が0件の場合

銘柄マスターしか登録されていない状態では、`COMPANY`ノードだけが作成されて`relations=0`になります。これはエラーではありません。SEC提出書類、イベント、Form 4、過去事例、類似度分析結果を投入した後、グラフを再構築してください。

## 推奨実行順序

```powershell
python scripts/init_db.py
python scripts/seed_demo.py
python scripts/update_cik_mapping.py
python scripts/sync_sec_filings.py --all-active --limit 10
python scripts/run_financial_pipeline.py
python scripts/build_knowledge_graph.py --as-of 2026-07-22
python scripts/knowledge_graph_report.py --ticker MRAI --depth 2
```

SECアクセスを伴うコマンドにはインターネット接続と適切な`SEC_USER_AGENT`が必要です。

## 過去事例とバックテスト

類似事例を検索します。

```powershell
python scripts/run_similarity.py --ticker NXTC --as-of 2026-07-22 --top 5
python scripts/case_report.py
```

履歴バックテストを実行します。

```powershell
python scripts/run_backtest.py --start 2025-01-01 --end 2026-06-30 --name "AlphaHunter Walk Forward V1"
python scripts/backtest_report.py
```

## テスト

全テストを実行します。

```powershell
python -m pytest -q
```

2026-08-01 Step 6完了時点の確認結果：

```text
96 passed
```

## 主なデータ保存先

- SQLite DB：`data/alphahunter.db`
- イベントサンプル：`data/examples/`
- CSV行情：`data/csv/`
- Backtest設定：`config/backtest/backtest.json`
- Knowledge Graphテーブル：`kg_build_run`、`kg_entity`、`kg_relation`
