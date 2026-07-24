# AlphaHunter AI — Event Intelligence Engine V1.0

## 1. 目标

把 SEC、新闻和人工资料转换成结构化投资事件：

```text
Raw Document
→ Event Detection
→ Classification
→ Materiality
→ Direction
→ Confidence
→ Continuity
→ Timeline
→ Historical Similarity
→ Explainable Score
```

## 2. V1 交付范围

- 7 个一级分类
- 30 个核心事件类型
- 11 条高优先级规则
- SEC/新闻通用文本分类接口
- 正负事件评分
- 30 日连续事件增强
- 原始文档留存
- 事件时间轴
- 历史案例余弦相似度接口
- 可解释报告

## 3. 机构级设计原则

1. 原始文档不可覆盖，保留来源与可用时间。
2. `event_time` 与 `available_time` 分开，避免未来数据泄漏。
3. 规则分类和 AI 分类并行，规则作为可审计基线。
4. 每个结论必须保留 evidence。
5. 重大负面事件可覆盖正面评级。
6. 同一事件在 30 日内连续出现时，提升连续性权重。
7. SEC 官方源可靠度高于二手新闻。
8. 权证、普通股、ADR 分开建模。
9. 事件分数不是涨跌概率。
10. 所有模型必须有版本号。

## 4. 后续扩展

- SEC EDGAR 自动下载
- Form 4 XML 精确解析
- 8-K Item 级解析
- OpenAI JSON Schema 分类器
- 300+ 事件类型
- 100+ 风险与催化规则
- 事件链和知识图谱
- 历史翻倍案例向量库
