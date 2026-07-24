# AlphaHunter AI — Backtest & Signal Validation Engine V1.0

## 1. 目标

验证系统是否真的能在历史上提前发现候选，而不是只对已经上涨的股票解释得很好。

```text
Historical Trading Day
→ Rebuild Available Data
→ Generate Candidate Signals
→ Rank Top N
→ Enter Next Trading Day
→ Measure 1/5/10/20/30 Day Outcomes
→ Portfolio Simulation
→ Validation Report
```

## 2. 防止未来数据泄漏

每个信号日只允许使用：

- `trade_date <= signal_date`
- `available_time <= signal_date`
- `filed_date <= signal_date`
- `case_snapshot.anchor_date < signal_date`

案例库中晚于信号日的案例不能参与相似度计算。

## 3. 默认信号门槛

- Alpha Score ≥ 55
- Risk Score ≤ 75
- Net Score ≥ 35
- Historical Similarity ≥ 65
- Feature Coverage ≥ 55%
- Dollar Volume ≥ 250,000 美元
- 每日最多20只候选

这些参数放在 `config/backtest/backtest.json`，可以做多组实验。

## 4. 收益口径

- 信号在收盘后生成
- 下一交易日开盘价进入
- 默认单边滑点25 bps
- 统计1、5、10、20、30交易日收益
- 同时统计区间最大涨幅和最大回撤

## 5. 组合模拟

默认：

- 初始资金100,000美元
- 最多10个持仓
- 每个持仓10%
- 最长持有20个交易日
- 止损15%
- 止盈50%

V1组合模拟用于策略验证，不代表真实可成交收益。

## 6. 关键指标

- Signal Count
- Average 5/20/30 Day Return
- +20% / +50% / +100% Hit Rate
- Average Maximum Gain
- Average Maximum Drawdown
- Portfolio Return
- Portfolio Maximum Drawdown

## 7. 验证原则

1. 至少覆盖不同市场阶段。
2. 必须保留失败信号，不能只保存成功案例。
3. 同一股票连续信号需要后续去重和冷却期。
4. 小盘股必须考虑滑点、停牌和流动性。
5. 先做 walk-forward 验证，再调整权重。
6. 参数优化必须分训练区间和验证区间。
