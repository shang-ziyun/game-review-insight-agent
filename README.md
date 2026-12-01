<div align="center">

# ✦ 星轨小助手

**TapTap 风格的游戏攻略 Agent —— 模型负责决策，代码负责执行**

一句提问 → 自主决定调哪个工具 → 把「规划 · 调用 · 观测」全过程流式吐到前端

[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![deps](https://img.shields.io/badge/third--party%20deps-0-brightgreen)]()
[![LLM](https://img.shields.io/badge/LLM-OpenAI%20Compatible-7c6bff)]()
[![SSE](https://img.shields.io/badge/streaming-SSE-35d399)]()
[![License](https://img.shields.io/badge/License-MIT-blue)]()

<img src="docs/screenshot-chat.png" alt="对话与决策路径" width="880" />

<sub>左侧是工具与记忆状态，中间是「决策路径」，你能看到模型调了什么、拿到什么，而不只是看到答案。</sub>

</div>

---

## 这是什么

用户问一句「熔核巨像二阶段怎么打」，它不会张口就编，而是：

1. 意识到这是机制问题 → 调 `search_wiki("熔核巨像 二阶段")`
2. 拿到检索原文 → 判断信息够不够，不够就再调一次（最多 5 步）
3. 组织成结论，并标出依据来自哪份资料

整个过程以 SSE 事件流逐条推给前端：`start → (tool_call → tool_result)* → final`。
**「把对话变成可观测的事件处理过程」**，就是这个项目最想演示的东西。

> 演示数据来自虚构游戏《星轨纪元》，全在本地 `data/` 里，不联网、不含任何私有数据。

## 为什么不是又一个「调 API 的聊天框」

普通 LLM 应用是「一问一答」，三层混在一起，答错了也不知道错在哪。这里把职责切开：

| 层 | 谁负责 | 出问题时的表现 | 怎么定位 |
| --- | --- | --- | --- |
| **决策** | 模型（Function Calling） | 该查资料却直接编数值 | 看事件流里有没有 `tool_call` |
| **执行** | 普通 Python 函数 | 查到了但内容不相关 | 看 `tool_result` 的返回 |
| **生成** | 模型（拿结果写人话） | 资料对，答案跑题 | 看 `final` 与工具结果的对应关系 |

`eval/` 里的评测就是按这个拆法写的：**工具选择准确率**卡决策层，**关键词命中率**卡执行 + 生成层。

## 架构

```mermaid
flowchart LR
    UI["浏览器<br/>static/index.html + app.js"] -->|"POST /api/chat"| SRV["HTTP 层<br/>零依赖 stdlib + SSE"]
    SRV --> AG["ReAct 主循环<br/>app/agent.py"]
    AG --> MEM["会话记忆<br/>滑动窗口 + 指代改写"]
    AG --> LLM["模型层<br/>mock / OpenAI 兼容"]
    AG --> TOOL["工具层<br/>app/tools.py"]
    TOOL --> R1["search_wiki<br/>BM25 检索"]
    TOOL --> R2["get_game_rank<br/>榜单查询"]
    TOOL --> R3["calc_build<br/>期望伤害测算"]
    AG -.->|"事件流逐条推送"| SRV
```

| 文件 | 职责 |
| --- | --- |
| `app/agent.py` | ReAct 主循环：最大步数熔断、异常回灌、事件 yield |
| `app/tools.py` | 3 个工具 + JSON Schema，含「来源先验」重排 |
| `app/retriever.py` | 零依赖 BM25（中文 bigram），按二级标题切块 |
| `app/memory.py` | 最近 6 轮滑动窗口 + 指代改写，记录截断次数 |
| `app/llm.py` | 统一接口，`mock` / `openai-compatible` 两种实现 |
| `app/server.py` | 标准库 HTTP + SSE，clone 下来就能跑 |
| `static/` | 单页前端，无构建、无框架 |

## 快速开始

**零依赖（推荐）**——只用 Python 标准库，不需要 `pip install`：

```bash
python -m app.server          # 默认 http://127.0.0.1:8000
```

打开后可以直接点示例卡片，或在地址栏用 `?q=你的问题` 直接发起一次对话（方便截图和分享）。

**接真实模型**——复制 `.env.example` 为 `.env`，改三行，业务代码一行不用动：

```ini
LLM_PROVIDER=openai
LLM_API_KEY=sk-xxxxxxxx
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
```

任何 OpenAI 兼容网关都行：DeepSeek、通义、智谱、硅基流动，或本地 Ollama 的 `/v1`。

**可选：FastAPI 版**（接口完全一致，需要能装包的环境）

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

## 工具清单

| 工具 | 参数 | 说明 |
| --- | --- | --- |
| `search_wiki` | `query`, `top_k` | BM25 检索攻略知识库，先宽召回再按来源先验重排 |
| `get_game_rank` | `genre`, `top_k` | 按品类/评分查榜单 |
| `calc_build` | `atk`, `crit_rate`, `crit_dmg`, `dmg_bonus` | 期望伤害测算 + 词条取舍建议 |

## 测试

```bash
python -m tests            # 24 个用例，零依赖，0.1s 跑完
```

| 覆盖 | 用例数 | 断言的关键行为 |
| --- | --- | --- |
| 分词与 BM25 | 7 | 中文 bigram、英文整词、top_k 生效、分数降序、无匹配返回空 |
| 会话记忆 | 5 | 轮次窗口截断并计数、指代补全上下文、完整问题不污染、提示可剥离 |
| 工具层 | 8 | 期望伤害公式（3000/45%/150% → 5025）、暴击率夹紧到 100%、增伤参与计算、未知工具不抛异常 |
| Agent 主循环 | 4 | 攻略问题先检索后回答、数值问题走 `calc_build`、模型异常降级为 `error` 事件而非崩溃、记忆写入下一轮 |

> 测试与 CI 的意义在这儿：`app/` 里任何一处改动把上面这些行为改坏，`python -m tests` 会立刻红。

## 评测

```bash
python eval/run_eval.py      # 产出 eval/report.md
```

16 条用例，覆盖三类工具、多轮指代、以及「不该调工具」的越界提问。

| 指标 | mock 模式 | 说明 |
| --- | --- | --- |
| 工具选择准确率 | 100% | 期望工具集合 == 实际调用集合 |
| 关键词命中率 | 100% | 答案中至少命中一个关键事实 |
| 平均工具调用次数 | 1.06 | 越接近 1 越说明没有来回打转 |
| 响应延迟 p50 | 0 ms | mock 不联网，只反映本地链路开销 |

> **这组数字证明的是评测链路可用，不是模型能力。**
> mock 是规则实现、用例也照着它设计，跑满分不奇怪。换成真实模型后数字一定会掉——
> 那组「掉了的数字」才是能写进简历的基线，也是后续调 prompt、改检索的对照组。

## 设计取舍与踩过的坑

| 坑 | 现象 | 处理 |
| --- | --- | --- |
| 模型不调工具直接编 | 问「护盾怎么破」它直接给答案，数值全是幻觉 | 系统提示把「必须先检索」写成硬规则；评测专门放这类用例盯防 |
| 工具在循环里打转 | 同一 query 反复检索，步数飙到上限 | 最大步数熔断 + 把已调用工具写进上下文 |
| 工具异常炸掉整条链路 | 参数缺字段时 `TypeError` 直接打断 SSE | `call_tool` 兜住所有异常，把错误当 observation 回灌 |
| 上下文膨胀 | 多轮后 prompt 变长，延迟和成本一起涨 | 滑动窗口只留 6 轮；截断次数单独计数 |
| 指代丢失 | 「它掉什么装备」里的「它」指谁 | 短问题 + 指代词 → 把上一轮问题拼进上下文 |
| 检索粒度太粗 | 整篇召回，答案塞满无关段落 | 按二级标题切块，块是检索与引用的最小单位 |
| **字面命中但答非所问** | 「二阶段怎么打」把版本公告里的「熔核巨像二阶段显示问题」排到第一 | 宽召回后做**来源先验重排**：用户没问版本/修复时，版本公告降权 0.55 |
| 前端只显示答案 | 用户看不出 Agent 在干什么 | 决策路径时间线 + 每次调用的耗时与返回长度 |

## 目录

```
app/          agent 主循环、工具、检索、记忆、模型适配、HTTP 层
data/wiki/    攻略知识库（Markdown，按二级标题切块）
data/games.json
static/       单页前端（index.html / styles.css / app.js，无构建）
eval/         评测用例与脚本
tests/        单元测试（unittest，零依赖）
docs/         截图
```

## Roadmap

- [ ] **向量召回**：BM25 + embedding 双路融合，评测表直接对比召回率与延迟
- [ ] **工具级重试**：按错误类型区分「重试 / 换参数 / 放弃」
- [ ] **多 Agent**：拆成「检索员 + 数值计算员 + 校对员」，编排层合并结论
- [ ] **真实语料**：换成本人整理的游戏 wiki，验证长文档下的切块策略

## License

MIT
