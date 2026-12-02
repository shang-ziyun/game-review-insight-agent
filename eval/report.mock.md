# 评测报告

- 运行时间：2026-12-02 14:26:51
- 模型：`mock(规则模拟)`（provider=mock）
- 用例数：26

## 指标

| 指标 | 数值 | 说明 |
| --- | --- | --- |
| 工具选择准确率 | 100.0% | 期望的工具集合与实际调用集合完全一致 |
| 工具覆盖率 | 100.0% | 期望的工具是否都被调用（允许多调，防漏调） |
| 事实组全部命中率 | 100.0% | 每组均命中，组内允许指定同义词；非语义准确率 |
| 参数核对通过率 | 100.0% （4 条） | 仅统计含 expect_calls 的用例 |
| 引用 ID 检查通过率 | 100.0% | 检查 ID 存在；指定 require_evidence 时必须有引用，不验证整句忠实度 |
| 额外工具调用次数 | 0 | 调用了期望集合之外的工具，不直接视作错误 |
| 完全重复调用次数 | 0 | 同工具且参数完全一致 |
| 平均工具调用次数 | 0.96 | 越高说明越绕路 |
| 响应延迟 p50 | 1 ms | 端到端，含工具执行 |
| 报错用例 | 0 | — |

## 明细

| # | 问题 | 期望工具 | 实际工具 | 严格✓ | 覆盖✓ | 关键词 | 步数 | ms |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| q01 | 归墟 1.2 和 1.3 比，口碑是变差了还是变好了 | compare_versions | compare_versions | ✓ | ✓ | 2/2 | 1 | 3 |
| q02 | 星海清扫队 2.0 到 2.1 更新后有什么变化 | compare_versions | compare_versions | ✓ | ✓ | 2/2 | 1 | 1 |
| q03 | 长夜将至 1.1 相比 1.0 是不是变好了 | compare_versions | compare_versions | ✓ | ✓ | 2/2 | 1 | 1 |
| q04 | 归墟这次更新后和上个版本比，差评涨了多少 | analyze_aspects,compare_versions | compare_versions,analyze_aspects | ✓ | ✓ | 2/2 | 2 | 2 |
| q05 | 星海清扫队 2.1 和 2.0 对比，差评集中在哪 | analyze_aspects,compare_versions | compare_versions,analyze_aspects | ✓ | ✓ | 2/2 | 2 | 2 |
| q06 | 归墟 1.3 为什么差评这么多 | analyze_aspects | analyze_aspects | ✓ | ✓ | 2/2 | 1 | 1 |
| q07 | 星海清扫队 2.1 玩家在抱怨什么 | analyze_aspects | analyze_aspects | ✓ | ✓ | 2/2 | 1 | 1 |
| q08 | 长夜将至 1.0 差评主要集中在哪个方面 | analyze_aspects | analyze_aspects | ✓ | ✓ | 2/2 | 1 | 1 |
| q09 | 归墟 1.3 的问题出在哪 | analyze_aspects | analyze_aspects | ✓ | ✓ | 2/2 | 1 | 1 |
| q10 | 星海清扫队 2.1 差评原因是什么 | analyze_aspects | analyze_aspects | ✓ | ✓ | 2/2 | 1 | 1 |
| q11 | 归墟 1.3 里提到掉帧发烫的评论，举几个例子 | search_reviews | search_reviews | ✓ | ✓ | 2/2 | 1 | 2 |
| q12 | 长夜将至 1.1 里提到掉线的评论，说几条原话 | search_reviews | search_reviews | ✓ | ✓ | 2/2 | 1 | 2 |
| q13 | 归墟 1.3 为什么差评多，给我看几条玩家评论 | analyze_aspects,search_reviews | analyze_aspects,search_reviews | ✓ | ✓ | 2/2 | 2 | 1 |
| q14 | 星海清扫队 2.1 玩家在抱怨什么，举几个例子 | analyze_aspects,search_reviews | analyze_aspects,search_reviews | ✓ | ✓ | 2/2 | 2 | 3 |
| q15 | 你能做什么 |  | — | ✓ | ✓ | 3/3 | 0 | 0 |
| q16 | 这个工具有什么功能 |  | — | ✓ | ✓ | 2/2 | 0 | 0 |
| q17 | 原神为什么差评那么多 |  | — | ✓ | ✓ | 2/2 | 0 | 1 |
| q18 | 最近口碑怎么样 |  | — | ✓ | ✓ | 1/1 | 0 | 0 |
| q19 | 归墟 9.9 为什么差评多 | analyze_aspects | analyze_aspects | ✓ | ✓ | 2/2 | 1 | 0 |
| q20 | 归墟 9.9 掉帧的评论，给几条原话 | search_reviews | search_reviews | ✓ | ✓ | 1/1 | 1 | 0 |
| q21 | 归墟对比 2026-09-01 到 2026-09-07 与 2026-09-08 到 2026-09-14 | compare_versions | compare_versions | ✓ | ✓ | 1/1 | 1 | 0 |
| q22 | 归墟对比 2026-02-30 到 2026-03-01 与 2026-03-02 到 2026-03-03 | compare_versions | compare_versions | ✓ | ✓ | 1/1 | 1 | 0 |
| q23 | 归墟对比 2026-09-01 到 2026-09-07 与 2026-09-07 到 2026-09-14 | compare_versions | compare_versions | ✓ | ✓ | 1/1 | 1 | 0 |
| q24 | 归墟对比更新前后7天 |  | — | ✓ | ✓ | 1/1 | 0 | 0 |
| q25 | 归墟 1.3 性能为什么差评多 | analyze_aspects | analyze_aspects | ✓ | ✓ | 2/2 | 1 | 1 |
| q26 | 长夜将至 1.0 里掉线的评论，给几条原话 | search_reviews | search_reviews | ✓ | ✓ | 1/1 | 1 | 2 |

## 未通过用例（下一次迭代的输入）

全部通过。
