# AlphaHunter AI — Financial Intelligence Engine V1.0

## 数据流

```text
SEC Companyfacts
→ US-GAAP Concept Alias Resolution
→ Period Normalization
→ Restatement / Duplicate Handling
→ As-of-Date Filtering
→ Growth, Margin, Cash, Leverage, Dilution
→ Fundamental Score + Financial Risk
→ Alpha Score Integration
```

## 核心指标

- Revenue / Gross Profit / Operating Income / Net Income
- Operating Cash Flow / Capex / Free Cash Flow
- Cash / Assets / Liabilities
- Current Assets / Current Liabilities
- Shares Outstanding
- Revenue Growth / Gross Profit Growth / OCF Growth
- Gross Margin / OCF Margin
- Current Ratio / Liabilities-to-Assets
- Shares Growth and Dilution Risk

## 防止未来数据泄漏

每个 fact 同时保存：
- period_end：财务期间结束日
- filed_date / available_time：投资者实际可获得数据的时间

回测必须以 `filed_date <= signal_date` 过滤，不能按财务期间结束日提前使用后来发布的数据。

## 机构级限制处理

1. 同一指标存在多个 US-GAAP tag，使用可配置 alias 顺序。
2. 重述数据保留 filing date，历史回测选择当时已公开版本。
3. 累计季度值和单季度值不直接混合。
4. S-3 注册不等于已发行，稀释风险主要看股份数趋势和事件引擎。
5. Companyfacts 缺失不自动判定为 0。
6. Foreign issuer 可能使用 IFRS；V1 主要覆盖 us-gaap，IFRS 在 V1.1 扩展。

## 评分

- Growth Score
- Quality Score
- Balance Score
- Fundamental Score
- Cash Risk
- Dilution Risk
- Financial Risk Score

这些分数是研究指标，不是财务审计结论或涨跌概率。
