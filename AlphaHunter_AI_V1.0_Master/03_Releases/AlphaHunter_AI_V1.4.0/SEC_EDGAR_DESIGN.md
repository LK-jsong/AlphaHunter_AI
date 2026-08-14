# AlphaHunter AI — SEC EDGAR 自动采集与精确解析 V1.0

## 1. 数据流

```text
stock_master.ticker
→ CIK Mapping
→ data.sec.gov/submissions
→ Incremental Filing Discovery
→ SEC Archive Download
→ Form-Specific Parser
→ Raw Document Storage
→ Event Intelligence Engine
→ Timeline / Score / Report
```

## 2. 支持表单

- 8-K：Item 分段及正文事件识别
- Form 4 / 4-A：XML 交易明细
- 10-K / 10-Q：正文保存、持续经营和业绩事件识别
- S-1 / S-3 / 424B5：融资、ATM、稀释风险
- Schedule 13D / 13G：大股东和控制权线索

## 3. 合规与稳定性

- User-Agent 必须包含应用名和联系邮箱
- 默认每秒 5 次请求，低于 SEC 当前公开上限
- 403、429 和 5xx 指数退避
- 本地缓存，避免重复下载
- 按 accession number 去重
- 原文、hash、下载状态和错误全部保存
- available_time 使用 EDGAR acceptance datetime
- 解析结果带模型版本，可重新运行

## 4. 精确解析策略

### 8-K
保存 `items` 元数据，并从正文识别 Item 1.01、2.01、3.01、3.02、4.02、5.02 等章节。

### Form 4
读取非衍生和衍生交易，保存交易代码、买卖方向、数量、价格、金额、直接/间接持有。

### 融资文件
文件类型只作为风险提示，最终事件仍需正文关键词和后续 AI 分类共同确认，防止看到 S-3 就直接判定已经增发。

## 5. 当前边界

- V1 解析 primary document；展品和完整 submission 文本将在 V1.1 加入
- 13D/13G XML 先保存正文，结构化持股比例解析在 V1.1
- XBRL 财务事实由后续 Financial Intelligence Engine 处理
- 免费 SEC 数据适合研究，不等于实时交易信号
