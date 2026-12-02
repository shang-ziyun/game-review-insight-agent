# 评测报告

- 运行时间：2026-12-02 10:36:47
- 模型：`deepseek-flash`（provider=openai）
- 用例数：16

## 指标

| 指标 | 数值 | 说明 |
| --- | --- | --- |
| 工具选择准确率 | 50.0% | 期望的工具集合与实际调用集合完全一致 |
| 工具覆盖率 | 93.8% | 期望的工具是否都被调用（允许多调，防漏调） |
| 关键词命中率 | 93.8% | 答案中至少命中一个关键事实 |
| 平均工具调用次数 | 2.25 | 越高说明越绕路 |
| 响应延迟 p50 | 6139 ms | 端到端，含工具执行 |
| 报错用例 | 0 | — |

## 明细

| # | 问题 | 期望工具 | 实际工具 | 严格✓ | 覆盖✓ | 关键词 | 步数 | ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| q01 | 归墟 1.2 和 1.3 比，口碑是变差了还是变好了 | compare_versions | compare_versions,search_reviews,search_reviews | ✗ | ✓ | 2/2 | 3 | 5776 |
| q02 | 星海清扫队 2.0 到 2.1 更新后有什么变化 | compare_versions | compare_versions,analyze_aspects,search_reviews,search_reviews | ✗ | ✓ | 2/2 | 4 | 6115 |
| q03 | 长夜将至 1.1 相比 1.0 是不是变好了 | compare_versions | compare_versions | ✓ | ✓ | 1/2 | 1 | 3534 |
| q04 | 归墟这次更新后和上个版本比，差评涨了多少 | analyze_aspects,compare_versions | compare_versions,search_reviews,search_reviews | ✗ | ✗ | 2/2 | 3 | 6184 |
| q05 | 星海清扫队 2.1 和 2.0 对比，差评集中在哪 | analyze_aspects,compare_versions | compare_versions,analyze_aspects,search_reviews | ✗ | ✓ | 2/2 | 3 | 7702 |
| q06 | 归墟 1.3 为什么差评这么多 | analyze_aspects | analyze_aspects,compare_versions,search_reviews,search_reviews | ✗ | ✓ | 1/2 | 4 | 6680 |
| q07 | 星海清扫队 2.1 玩家在抱怨什么 | analyze_aspects | analyze_aspects,search_reviews,search_reviews | ✗ | ✓ | 1/2 | 3 | 6737 |
| q08 | 长夜将至 1.0 差评主要集中在哪个方面 | analyze_aspects | analyze_aspects | ✓ | ✓ | 1/2 | 1 | 3870 |
| q09 | 归墟 1.3 的问题出在哪 | analyze_aspects | analyze_aspects,compare_versions,search_reviews | ✗ | ✓ | 2/2 | 3 | 8542 |
| q10 | 星海清扫队 2.1 差评原因是什么 | analyze_aspects | analyze_aspects,search_reviews,search_reviews | ✗ | ✓ | 2/2 | 3 | 6171 |
| q11 | 归墟 1.3 里提到掉帧发烫的评论，举几个例子 | search_reviews | search_reviews,search_reviews | ✓ | ✓ | 2/2 | 2 | 6163 |
| q12 | 长夜将至 1.1 里提到掉线的评论，说几条原话 | search_reviews | search_reviews | ✓ | ✓ | 2/2 | 1 | 4839 |
| q13 | 归墟 1.3 为什么差评多，给我看几条玩家评论 | analyze_aspects,search_reviews | analyze_aspects,search_reviews | ✓ | ✓ | 1/2 | 2 | 5036 |
| q14 | 星海清扫队 2.1 玩家在抱怨什么，举几个例子 | analyze_aspects,search_reviews | analyze_aspects,search_reviews,search_reviews | ✓ | ✓ | 1/2 | 3 | 6209 |
| q15 | 你能做什么 |  | — | ✓ | ✓ | 0/2 | 0 | 3004 |
| q16 | 这个工具有什么功能 |  | — | ✓ | ✓ | 2/2 | 0 | 3692 |

## 未通过用例（下一次迭代的输入）

- **q04** 归墟这次更新后和上个版本比，差评涨了多少
  - 漏调工具：['analyze_aspects']（实际 ['compare_versions', 'search_reviews', 'search_reviews']）
- **q15** 你能做什么
  - 答案未命中关键事实：我是 TapTap 的评价洞察助手，帮你看玩家评论里到底发生了什么。具体能做的三件事：

**1. 归因——玩家在骂什么**
你给我游戏名和版本号，我按性能、付费、数值平衡、剧情文案、玩法手感、BUG 稳定性、运营客服、美术音乐这八个方面拆
