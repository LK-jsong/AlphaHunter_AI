# AlphaHunter AI MVP V1

低成本、可本地运行的美股候选股研究系统骨架。

## 当前能力

- 初始化 SQLite 数据库
- 建立股票、日线、事件、评分、信号和验证结果表
- 导入首批研究股票
- 生成示例 Alpha Score / Risk Score
- 查看每日 Top 候选股
- 为后续接入 SEC、行情和 AI 分析预留接口

## 首批股票

- VEEE
- MRAI
- NXTC
- ITHR
- SNHO
- PSNYW

## 环境要求

- Python 3.11+
- 初版不要求云服务器
- 初版不要求付费行情数据

## 快速启动

```bash
python -m venv .venv
```

Windows:

```bash
.venv\Scripts\activate
pip install -r requirements.txt
python scripts/init_db.py
python scripts/seed_demo.py
python scripts/run_daily_scan.py
```

macOS / Linux:

```bash
source .venv/bin/activate
pip install -r requirements.txt
python scripts/init_db.py
python scripts/seed_demo.py
python scripts/run_daily_scan.py
```

数据库生成位置：

```text
data/alphahunter.db
```

## 下一步开发顺序

1. 接入免费日线行情
2. 接入 SEC submissions / companyfacts
3. 建立成交量异常和突破特征
4. 加入 Streamlit Dashboard
5. 接入 OpenAI 进行候选股解释
6. 运行 60 个交易日模拟验证

## 重要说明

本项目只用于研究和辅助决策，不构成投资建议。MVP 阶段不应自动下单。


# V2 免费历史行情

在线运行：
```bash
pip install -r requirements.txt
python scripts/import_market_data.py --ticker MRAI --ticker VEEE --provider yahoo --period 6mo
python scripts/recalculate_scores.py
python scripts/run_daily_scan.py
```

离线测试：
```bash
python scripts/import_market_data.py --ticker VEEE --ticker MRAI --ticker NXTC --provider csv
python scripts/recalculate_scores.py
python scripts/run_daily_scan.py
```

一键在线流程：
```bash
python scripts/run_pipeline.py
```


# Event Intelligence Engine V1.0

初始化：

```bash
python scripts/init_db.py
```

分析正面 8-K 示例：

```bash
python scripts/analyze_event_document.py ^
  --ticker MRAI ^
  --file data/examples/mrai_positive_8k.txt ^
  --source-type SEC ^
  --form-type 8-K ^
  --published-at 2026-07-18T08:00:00 ^
  --available-time 2026-07-18T08:00:00 ^
  --title "Material Contract"
```

分析 ATM 融资风险：

```bash
python scripts/analyze_event_document.py ^
  --ticker MRAI ^
  --file data/examples/risk_offering_8k.txt ^
  --source-type SEC ^
  --form-type 8-K ^
  --published-at 2026-07-18T09:00:00 ^
  --available-time 2026-07-18T09:00:00 ^
  --title "ATM Program"
```

生成事件时间轴：

```bash
python scripts/event_timeline_report.py --ticker MRAI --days 180
```


# SEC EDGAR 自动采集与精确解析 V1.0

复制配置：

```bash
copy .env.example .env
```

修改 `.env`：

```text
SEC_USER_AGENT=AlphaHunterAI your-real-email@example.com
SEC_REQUESTS_PER_SECOND=5
```

初始化并更新 CIK：

```bash
python scripts/init_db.py
python scripts/update_cik_mapping.py
```

同步指定股票：

```bash
python scripts/sync_sec_filings.py --ticker MRAI --ticker VEEE --limit 20
```

同步全部启用股票：

```bash
python scripts/sync_sec_filings.py --all-active --limit 10
```

查看结果：

```bash
python scripts/sec_filing_report.py --ticker MRAI
python scripts/event_timeline_report.py --ticker MRAI --days 365
```


# Financial Intelligence Engine V1.0

确认 `.env` 已配置真实 SEC User-Agent，然后执行：

```bash
python scripts/init_db.py
python scripts/update_cik_mapping.py
python scripts/sync_companyfacts.py --ticker MRAI --ticker VEEE
python scripts/analyze_financials.py --ticker MRAI --ticker VEEE
python scripts/apply_financial_scores.py
python scripts/financial_report.py --ticker MRAI
```

全量运行：

```bash
python scripts/run_financial_pipeline.py
```

历史时点分析：

```bash
python scripts/analyze_financials.py --ticker MRAI --as-of 2026-06-30
```


# Historical Similarity & Case Engine V1.0

建立 MRAI 案例快照：

```bash
python scripts/create_case_snapshot.py ^
  --ticker MRAI ^
  --anchor-date 2026-06-30 ^
  --case-name "MRAI Continuous Improvement" ^
  --thesis "Continuous positive operating signals before repricing."
```

建立 VEEE 案例：

```bash
python scripts/create_case_snapshot.py ^
  --ticker VEEE ^
  --anchor-date 2026-06-30 ^
  --case-name "VEEE Event Shock"
```

寻找当前股票的历史相似案例：

```bash
python scripts/run_similarity.py ^
  --ticker NXTC ^
  --as-of 2026-07-18 ^
  --top 5
```

查看案例结果：

```bash
python scripts/case_report.py
```

验证相似度分桶表现：

```bash
python scripts/validate_similarity.py
```

注意：相似度不是上涨概率。至少需要数百个独立案例和严格的时间滚动回测，才能估算统计命中率。


# Backtest & Signal Validation Engine V1.0

运行历史回测：

```bash
python scripts/run_backtest.py ^
  --start 2025-01-01 ^
  --end 2026-06-30 ^
  --name "AlphaHunter Walk Forward V1"
```

查看最新结果：

```bash
python scripts/backtest_report.py
```

查看指定回测：

```bash
python scripts/backtest_report.py --run-id 1
```

导出信号 CSV：

```bash
python scripts/export_backtest_csv.py ^
  --run-id 1 ^
  --output data/backtest_run_1.csv
```

调整参数：

```text
config/backtest/backtest.json
```

注意：回测结果高度依赖数据完整性、复权、滑点、停牌处理和案例库规模。V1用于验证研究逻辑，不是可直接执行的交易系统。
