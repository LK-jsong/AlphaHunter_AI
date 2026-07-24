# AlphaHunter AI — Historical Similarity & Case Engine V1.0

## 1. 目标

把历史案例从文字笔记升级为可回测的数据对象：

```text
Historical Stock + Anchor Date
→ Market Features
→ Event Features
→ Financial Features
→ Normalized Vector
→ Future Outcome
→ Search / Similarity / Validation
```

## 2. 特征组

### Market 35%
- 5日、20日收益
- 20日成交量倍数
- 20日突破
- 美元成交额

### Event 40%
- 30日正面事件总分
- 30日负面事件总分
- 正负事件数量
- 事件连续性
- 90日内部人买卖金额

### Financial 25%
- Fundamental Score
- Financial Risk
- Revenue Growth
- Gross Margin
- OCF Margin
- Shares Growth
- Cash Risk
- Dilution Risk

事件权重最高，因为本项目要捕捉的是“事件与经营改善共同出现”的提前信号，而不是普通技术形态。

## 3. 相似度计算

- 每组使用加权余弦相似度
- 分组后再按 Market/Event/Financial 权重合并
- 缺失值不填零
- 根据特征重叠率施加覆盖惩罚
- 输出总相似度及三组分项相似度

`87% similar` 表示当前特征向量与历史案例的结构相似度，不代表上涨概率为87%。

## 4. 案例结果

每个案例保存锚点之后：
- 5/10/20/30日收益
- 30日最大涨幅
- 30日最大回撤
- 是否达到 +50%
- 是否达到 +100%

## 5. 防止未来数据泄漏

案例锚点只使用：
- trade_date <= anchor_date 的行情
- available_time <= anchor_date 的事件
- filed_date <= anchor_date 的财务数据

后续收益只用于 `case_outcome`，不能进入锚点特征。

## 6. 机构级限制

- 少量案例时，相似度只是检索工具，不具备统计概率意义
- 同一股票不同市场阶段应建立不同快照
- 拆股、复权、退市、权证和ADR需要单独处理
- 相似度模型必须通过滚动时间回测验证
- 不允许使用未来已知的“翻倍股标签”作为输入特征
