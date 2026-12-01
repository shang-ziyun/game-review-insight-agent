# Tap 风格游戏攻略 Agent

一个能跑的 ReAct Agent：**模型负责决策，代码负责执行**。用户问一句"熔核巨像二阶段怎么打"，它会自己判断该先检索攻略、再算伤害，然后把工具调用过程流式推到前端。

> 演示数据来自虚构游戏《星轨纪元》，全部本地文件，不外链、不依赖任何私有数据。

## 它解决了什么

普通 LLM 应用是"一问一答"，模型张口就编数值。这个项目把它拆成三段：

1. **决策**：模型看到工具清单，自己决定调谁、传什么参数（Function Calling）
2. **执行**：工具是普通 Python 函数，查库、算数，结果确定可复现
3. **生成**：模型只负责把工具结果组织成人话，并注明依据

这三段分开后，出错可以定位：答错了到底是没检索到（工具层）、检索到没答对（生成层）、还是根本没调工具（决策层）。`eval/` 里的评测就是按这个拆法设计的。

## 架构

```text
浏览器 (static/index.html)
   │  POST /api/chat  ← SSE 事件流
   ▼
FastAPI (app/main.py)
   ▼
Agent 主循环 (app/agent.py)  ── ReAct：Reason → Act → Observe，最多 5 步
   ├─ 记忆 (app/memory.py)      最近 6 轮 + 指代改写（"它掉什么" → 补上一轮问题）
   ├─ 模型 (app/llm.py)         mock 规则版 / OpenAI 兼容版，一行 .env 切换
   └─ 工具 (app/tools.py)
        ├─ search_wiki(query, k)      BM25 检索攻略知识库
        ├─ get_game_rank(genre, k)    榜单与评分查询
        └─ calc_build(atk, cr, cd)    期望伤害测算 + 词条建议
```

事件流：`start → (tool_call → tool_result)* → final`，前端按事件类型分别渲染，这就是"对话变成可观测的事件处理过程"。

## 快速开始

**零依赖（推荐）**：只用 Python 标准库，不需要 pip install。

```bash
python -m app.server          # 首次运行会自动跑本地知识库索引
# 打开 http://127.0.0.1:8000
```

**可选：FastAPI 版**（需要能装包的环境，接口与标准库版完全一致）

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

接真实模型：复制 `.env.example` 为 `.env`，改三行即可，业务代码不用动。

```ini
LLM_PROVIDER=openai
LLM_API_KEY=sk-xxxxxxxx
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
```

（任何 OpenAI 兼容网关都行：DeepSeek、通义、智谱、硅基流动、本地 Ollama 的 `/v1`。）

## 评测

```bash
python eval/run_eval.py
```

产出 `eval/report.md`：工具选择准确率、关键词命中率、平均工具调用次数、p50 延迟，外加失败用例明细——失败清单就是下一轮迭代的输入。

> 诚实说明：mock 模式下这两个指标是 100%，因为它本身就是按规则写的、用例也是照着它设计的。**这组数字证明的是评测链路可用，不是模型能力**。换成真实模型后重跑，数字会掉下来——那才是可以写进简历的基线，也是你后续调 prompt / 改检索的对照点。

## 踩过的坑（面试真问）

| 坑 | 表现 | 处理 |
| --- | --- | --- |
| 模型不调工具直接编 | 问"护盾怎么破"它直接给答案，数值全是幻觉 | 系统提示里把"必须先检索"写成硬规则；评测里专门放这类用例盯住 |
| 工具在循环里打转 | 同一个 query 反复检索，步数飙到上限 | 加最大步数熔断；把已调用工具记进上下文，让模型看到"调过了" |
| 工具异常炸掉整条链路 | 参数缺字段时 `TypeError` 直接把 SSE 打断 | `call_tool` 兜住所有异常，把错误文本当作 observation 回灌给模型 |
| 上下文膨胀 | 多轮之后 prompt 越来越长，延迟和成本一起涨 | 滑动窗口只留最近 6 轮；截断次数单独计数，便于观察 |
| 指代丢失 | "它掉什么装备" 里的"它"指谁，模型不知道 | 短问题 + 指代词时把上一轮问题拼进上下文 |
| 检索粒度太粗 | 整篇文档召回，答案里塞满无关段落 | 按二级标题切块，块是检索和引用的最小单位 |

## 目录

```
app/        agent 主循环、工具、检索、记忆、模型适配、HTTP 层
data/wiki/  攻略知识库（Markdown，按二级标题切块）
data/games.json
static/     单页前端（无构建步骤）
eval/       评测用例与脚本
```

## 还可以往上加

- **向量召回**：把 BM25 与 embedding 召回做成两路融合，评测表里直接对比召回率
- **工具级重试**：按错误类型决定重试还是换参数
- **多 Agent**：拆成"检索员 + 数值计算员 + 校对员"，用编排层合并结论
