<div align="center">

# ✦ 玩家评价洞察 Agent

**输入一句话，自动定位「这款游戏为什么被骂」——模型负责决策，代码负责执行**

问句 → 自行决定查评论 / 做归因 / 比版本 → 把「规划 · 调用 · 观测」全过程推送到前端

[![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![deps](https://img.shields.io/badge/third--party%20deps-0-brightgreen)]()
[![LLM](https://img.shields.io/badge/LLM-OpenAI%20Compatible-7c6bff)]()
[![SSE](https://img.shields.io/badge/streaming-SSE-35d399)]()
[![License](https://img.shields.io/badge/License-MIT-blue)]()

</div>

> 简历中的「**玩家评价洞察 Agent**」即本仓库。

![对话与决策路径](docs/screenshot-chat.png)

左侧是工具与记忆状态，中间是「决策路径」——模型调了哪个工具、传了什么参数、拿到什么、耗时多少，全都摊开。答错时能立刻看出是检索错、归因错还是生成错。

---

## 这是什么

游戏每次版本更新后，商店页会在两三天内堆出几百条差评，运营想知道「到底哪里炸了」，只能人工一条条翻。这个工具把这件事做成一次问答：

用户问「归墟 1.3 为什么差评这么多」，它不会张口就编，而是：

1. 判断这是「归因」问题 → 调 `analyze_aspects(game="归墟", version="1.3")`
2. 拿到各维度差评分布后，判断还需要玩家原话做佐证 → 调 `search_reviews(query="掉帧 卡顿", ...)`
3. 组织成「结论 → 数据 → 玩家原话」三段式简报（最多 5 步）

整个过程以 SSE 事件流逐条推给前端：`start → (tool_call → tool_result)* → final`。
**「把对话变成可观测的事件处理过程」**，就是这个项目最想演示的东西。

**它不是一个产品**：数据是样例，没有真实用户。选游戏评价当场景，是因为这类问题天然需要「检索原文 + 统计归因 + 跨时间对比」三类动作，能把多工具决策演示清楚；换成本地文档问答或工单归因，架构一行都不用改。

## 三个工具

| 工具 | 干什么 | 实现方式 |
| --- | --- | --- |
| `search_reviews` | 按关键词检索评论原文，带评分、点赞、版本、日期 | 零依赖 BM25（中文 bigram） |
| `analyze_aspects` | 把评论按 8 个维度归类，统计差评集中度并回带高赞原话 | **关键词规则，不是模型** |
| `compare_versions` | 对比更新前后两个时间窗的均分、差评率与各维度增减 | 集合差分 |

8 个维度：性能、付费、数值平衡、剧情文案、玩法手感、BUG 稳定性、运营客服、美术音乐。

## 数据

`data/reviews.json` —— **3 款虚构游戏 × 2 个版本，共 360 条中文评论**，字段：游戏、版本、日期、10 分制评分、点赞数、正文。

不是手写的，是 `scripts/gen_reviews.py` 生成的，思路：

1. 每个维度准备好/中/差三档句式池；
2. 给每个版本写「画像」（比如 1.3 版把性能差评权重拉到 3.2），版本对比才拉得出差异；
3. 评分按平台真实分布生成（两极分化），不按均分截断，否则差评率会永远偏低；
4. 点赞数用幂律，制造少量高赞评论。

好处是**可复现、可调参**，而不是「我抓了一份数据」。

三条版本曲线是刻意设计的：归墟 1.2→1.3 性能与数值恶化（均分 7.28→5.62），星海清扫队 2.0→2.1 付费争议（7.68→4.98），长夜将至 1.0→1.1 修复回温（5.63→7.58）。

### 接真实数据集

外部数据集（Steam、TapTap、HuggingFace 上的评论语料，或自己从后台导出的 Excel）字段名和分制都不一样，中间需要一层映射。`scripts/import_reviews.py` 负责这件事。

**① 页面上传（推荐）**：左侧「数据语料」→ 点「导入评论数据集」→ 选文件。上传后会自动合并进语料、清掉检索缓存、刷新左侧条数，并给新游戏生成一张示例卡片，可以直接点着问。支持 `.xlsx / .xlsm / .csv / .jsonl / .json`，单文件上限 30MB。

**② 命令行**（同一份逻辑，`scripts/import_reviews.py` 既被页面调用也被 CLI 调用）：

```bash
# Excel 直接传，不用先转 CSV
python scripts/import_reviews.py --input 鸣潮_评论导出.xlsx --out data/reviews.json

# 想保留原有样例数据，加 --merge（同名游戏的旧数据被替换，其他游戏保留）
python scripts/import_reviews.py --input 鸣潮_评论导出.xlsx --merge

# CSV / JSONL 同理
python scripts/import_reviews.py --input steam_reviews.csv --game 归墟 --out data/reviews.json
python scripts/import_reviews.py --input x.jsonl --split-date 2026-09-01
```

⚠️ 不加 `--merge` 时会**整表覆盖** `data/reviews.json`（原有 360 条样例会被替换），只想替换某个游戏时记得加这个开关。

它处理四件麻烦事：

1. **格式** —— `.xlsx` 用 `zipfile` + XML 直接解，不依赖 openpyxl（项目保持零第三方依赖）；`.xls` 请先另存为 xlsx 或 CSV；
2. **字段名对齐** —— 按别名表自动找列，中文表头也能认（`游戏名称` / `评论内容` / `发布时间` / `点赞数` / `版本号`），找不到用 `--map text=review_text` 手动指定；
3. **分制归一化** —— 自动识别布尔推荐（0/1）、5 星制、10 分制，统一折到内部 1-10 分（差评阈值 4.0、好评阈值 7.0）；
4. **日期与版本** —— Excel 日期序列号（如 `46338`）自动转 `2026-11-12`；真实评论基本没有 `version` 字段时，用 `--split-date` 按发布日期切成 `before` / `after`，版本对比照常工作。

导入只写文件、不碰代码：追加完重启服务，页面左侧的「评论数/游戏数」就会变。**数据是通过文件进系统的，不是聊天框上传的** —— 聊天框只接问题，这是刻意的边界：检索与归因必须基于可审计的固定语料，不能让用户随手塞进来的文本直接影响统计口径。

两个前提要说清楚：**归因词典目前是中文关键词**，纯英文语料会归不出维度（实测返回空），得先补英文同义词或改 embedding 分类；另外**每个版本至少 30–50 条**才有统计意义，样本太少的百分比是噪声。

## 为什么不是又一个「调 API 的聊天框」

普通 LLM 应用是「一问一答」，三层混在一起，答错了也不知道错在哪。这里把职责切开：

| 层 | 谁负责 | 出问题时的表现 | 怎么定位 |
| --- | --- | --- | --- |
| **决策** | 模型（Function Calling） | 该归因却去检索了 | 看事件流里调了哪个工具 |
| **执行** | 普通 Python 函数 | 调对了但结果不相关 | 看 `tool_result` 的返回 |
| **生成** | 模型（拿结果写人话） | 数据对，答案跑题 | 看 `final` 与工具结果的对应 |

`eval/` 就是按这个拆法写的：**工具选择准确率**卡决策层，**关键词命中率**卡执行 + 生成层。

## 架构

```mermaid
flowchart LR
    UI["浏览器<br/>static/index.html + app.js"] -->|"POST /api/chat"| SRV["HTTP 层<br/>标准库 + SSE"]
    SRV --> AG["ReAct 主循环<br/>app/agent.py"]
    AG --> MEM["会话记忆<br/>滑动窗口 + 指代改写"]
    AG --> LLM["模型层<br/>mock / OpenAI 兼容"]
    AG --> TOOL["工具层<br/>app/tools.py"]
    TOOL --> R1["search_reviews<br/>BM25 检索"]
    TOOL --> R2["analyze_aspects<br/>8 维度归因"]
    TOOL --> R3["compare_versions<br/>时间窗对比"]
    AG -.->|"事件流逐条推送"| SRV
```

| 文件 | 职责 |
| --- | --- |
| `app/agent.py` | ReAct 主循环：最大步数熔断、异常回灌、事件 yield |
| `app/tools.py` | 3 个工具 + JSON Schema，含容错与参数解析 |
| `app/aspects.py` | 8 维度关键词词典（工具与造数据脚本共用） |
| `app/retriever.py` | 零依赖 BM25（中文 bigram） |
| `app/memory.py` | 最近 6 轮滑动窗口 + 指代改写，记录截断次数 |
| `app/llm.py` | 统一接口，`mock` / `openai-compatible` 两种实现 |
| `app/server.py` | 标准库 HTTP + SSE，clone 下来就能跑 |
| `static/` | 单页前端，无构建、无框架 |
| `eval/` | 16 条用例的离线评测 + 报告 |

## 快速开始

**零依赖**——只用 Python 标准库，不需要 `pip install`：

```bash
python -m app.server          # 默认 http://127.0.0.1:8000
```

Windows 直接双击 `start.bat`。打开后点示例卡片即可。

**接真实模型**——复制 `.env.example` 为 `.env`，改三行，业务代码一行不用动：

```ini
LLM_PROVIDER=openai
LLM_API_KEY=sk-xxxxxxxx
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_MODEL=deepseek-flash
```

任何 OpenAI 兼容网关都行：DeepSeek、通义、智谱、硅基流动，或本地 Ollama 的 `/v1`。

实测成本：16 条评测用例跑一遍约 **0.08 元**（输入 4.6 万 / 输出 7.4 千 tokens），单轮页面演示约 5 厘。`deepseek-chat` 这个旧模型名已于 2026-07 下线，现在用 `deepseek-flash`。

## 评测

```bash
python -m unittest discover -s tests    # 33 个单元测试
python eval/run_eval.py                 # 16 条用例，产出 eval/report.md
```

### mock vs 真实模型

| 指标 | mock（规则路由） | `deepseek-flash` |
| --- | --- | --- |
| 工具选择准确率（集合完全一致） | 100% | **50%** |
| 工具覆盖率（期望的都调到了） | 100% | **93.8%** |
| 关键词命中率 | 100% | **93.8%** |
| 平均工具调用次数 | 1.06 | 2.25 |
| 端到端延迟 p50 | < 10 ms | 6.1 s |
| 报错 | 0 | 0 |

这组数字才是能对外讲的基线。三点必须说清楚：

1. **mock 的 100% 不算数**。它是关键词规则路由，16 条用例又照着它写的，满分只证明链路通。真实模型一上来就掉到 50% / 93.8%，这才是「模型能力」的真实起点。
2. **严格一致率的低分主要来自「多调」而非「调错」**。真实模型会在归因之后顺带检索原话、在对比之后再补一次归因，属于合理冗余；所以补了「覆盖率」这个指标，只罚漏调（本期唯一漏调是 q04：问「差评涨了多少」它只做了版本对比，没做归因拆分）。同一个模型连跑两次严格一致率 62.5% / 50%，**说明这个指标本身受采样波动影响大**，单次结果不能当结论。
3. **q15「你能做什么」是评测用例的缺陷，不是模型的错**。期望里写的是「答案里要有 `search_reviews` 字样」，而真实模型会用自己的话说「归因、检索、对比」，反而更像人话。下一版应该改成语义判定，而不是字符串匹配。

## 已知局限（面试时会被问到的）

1. **归因是规则不是模型**：靠词典映射，遇到反讽、黑话、「明褒暗贬」会漏判；好处是可解释、可复现、不花钱。真实场景应换成小模型分类 + 规则兜底。
2. **数据是样例**：360 条、3 款虚构游戏，指标只对这批数据有意义。
3. **评测判据偏字符串匹配**：`expect_keywords` 按字面命中，真实模型换一种说法就判错（见上一节 q15）；严格一致率对「多调一步」零容忍，需要改成覆盖率 + 冗余度分开看。
4. **没有 token 级流式**：SSE 推的是事件（`start/tool_call/tool_result/final`），不是逐字输出。
5. **导入接口没有鉴权**：服务只监听 `127.0.0.1`，所以现在无所谓；要部署到公网，必须先加上传鉴权、文件类型与内容校验，否则任何人都能改语料并让统计结论失真。
6. **对比的是版本而非严格时间窗**：数据里每个版本带独立的发布日期区间，所以按版本切等价于按时间窗切；换真实数据（如 Steam 评论，无版本号）时要改成按日期切窗口。

## 目录结构

```
app/            业务代码（agent / tools / aspects / retriever / memory / llm / server）
data/           reviews.json + games.json
scripts/        gen_reviews.py（造样例数据）+ import_reviews.py（导入外部数据集）
eval/           questions.jsonl + run_eval.py + report.md
tests/          零依赖单元测试
static/         单页前端
docs/           截图
```

## Roadmap

- [x] **接真实模型跑基线**：`deepseek-flash` 下工具覆盖率 93.8%、关键词命中 93.8%，与 mock 并列见「评测」一节
- [ ] **改评测判据**：关键词改成语义判定；严格一致率拆成「漏调率 + 冗余调用率」
- [ ] **归因升级**：词典规则 → 小模型分类 + 规则兜底，对比两者的误判率
- [ ] **换真实评论数据**：Steam 中文评论按日期切窗口，验证切块与归因在真实噪声下的表现
- [ ] **token 级流式**：把 SSE 从事件级改成逐 token 推送
- [ ] **工具级重试**：按错误类型区分「重试 / 换参数 / 放弃」

## License

MIT
