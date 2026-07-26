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

`sync_moomoo_universe.py` は OpenD の米国株スクリーナーを全ページ取得し、評価前に対象ユニバースとスコアを更新します。選定閾値は最高株価だけで、最低売買代金・最低時価総額・データ有効日数による除外は行いません。全候補を評価した後、スキャン履歴には評価値上位20銘柄を保存します。最高株価の初期値は `.env` の `SCAN_MAX_PRICE` で変更できます。

SEC EDGARを同期する場合は、最初に`.env.example`を`.env`へコピーし、`SEC_USER_AGENT`へ実際の連絡先メールアドレスを設定してください。

```powershell
Copy-Item .env.example .env
python scripts/update_cik_mapping.py
python scripts/sync_sec_filings.py --all-active --limit 10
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

起動後に `http://127.0.0.1:8765` を開いてください。画面上で最高株価を設定できます。「再スキャン」は画面の閾値と保存済み市場データを使って対象リストを再判定し、結果と閾値を履歴へ保存します。スキャン履歴セレクター、または評価ランキング横の `＜` `＞` から過去・最新のランキングと当時の閾値を参照できます。再スキャン自体は外部データの取得やスコア再計算を行いません。

スキャン対象一覧は総合評価の降順、株価の昇順、銘柄コードの昇順を初期表示順とし、検索・状態フィルター・ページ移動に対応しています。シグナル一覧はシグナル履歴と売買シグナルを統合して表示し、対象データがない場合は空状態を表示します。

各スキャンでは同一のUTC `scan_datetime` を `scan_target`、`scan_target_change`、`scan_run`、`scan_run_result` に保存します。履歴表示は選択した `scan_run.run_id` に対応する `scan_run_result` のスナップショットを参照するため、後から最新スコアが変化しても過去画面は変わりません。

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

2026-07-26時点の確認結果：

```text
43 passed
```

## 主なデータ保存先

- SQLite DB：`data/alphahunter.db`
- イベントサンプル：`data/examples/`
- CSV行情：`data/csv/`
- Backtest設定：`config/backtest/backtest.json`
- Knowledge Graphテーブル：`kg_build_run`、`kg_entity`、`kg_relation`
