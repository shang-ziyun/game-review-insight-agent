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
3. 组织成「结论 → 数据 → 玩家原话」三段式简报（默认最多 5 轮工具决策、实际执行不超过 5 次；预算耗尽后另做一次禁止调用工具的总结，失败则保留原始结果）

整个过程以 SSE 事件流逐条推给前端：`start → (tool_call → tool_result)* → final`。
**「把对话变成可观测的事件处理过程」**，就是这个项目最想演示的东西。

**它不是一个产品**：数据是样例，没有真实用户。选游戏评价当场景，是因为这类问题天然需要「检索原文 + 统计归因 + 跨时间对比」三类动作，能把多工具决策演示清楚；换成本地文档问答或工单归因，架构一行都不用改。

## 三个工具

| 工具 | 干什么 | 实现方式 |
| --- | --- | --- |
| `search_reviews` | 按关键词检索评论原文，带评分、点赞、版本、日期 | 零依赖 BM25（中文 bigram） |
| `analyze_aspects` | 按 8 个维度统计低分评论提及数量、占比，并回带高赞原话及 ID | **关键词规则，不判断方面情感** |
| `compare_versions` | 对比两个版本或明确日期窗口的均分、差评率、各方面低分提及占比 | 各组独立分母，按百分点变化排序 |

8 个维度：性能、付费、数值平衡、剧情文案、玩法手感、BUG 稳定性、运营客服、美术音乐。

**统计口径**：3 分评论「画面很好，但卡顿严重」会同时提及美术和性能。因此输出的是「低分评论提及哪些方面」，不等同「每个方面都被差评」，也不构成因果归因。跨版本按「该方面低分提及数 / 该组总评论数」比较，避免把样本量增加当作口碑恶化。一条评论可多标签，方面占比不能相加。少于 30 条时显示小样本提示；这只是展示阈值，不是统计显著性保证。

日期窗口包含首尾日期，必须完整、有效、按先后排列且不重叠，不能和版本号参数混用。例如：

```python
from app.tools import compare_versions
print(compare_versions('归墟', base_start='2026-11-01', base_end='2026-11-07',
                       target_start='2026-11-08', target_end='2026-11-14'))
```

聊天中可问「归墟对比 2026-11-01 到 2026-11-07 与 2026-11-08 到 2026-11-14」。样例未覆盖的窗口会返回无数据，不代用其他日期。只问「更新前后七天」但未给更新日期时，需要补充日期。未知游戏、未知版本不会自动扩大到全库检索。

## 数据

`data/reviews.json` —— **3 款虚构游戏 × 2 个版本，共 360 条中文评论**，字段：游戏、版本、日期、10 分制评分、点赞数、正文。

不是手写的，是 `scripts/gen_reviews.py` 生成的，思路：

1. 每个维度准备好/中/差三档句式池；
2. 给每个版本写「画像」（比如 1.3 版把性能差评权重拉到 3.2），版本对比才拉得出差异；
3. 评分按平台真实分布生成（两极分化），不按均分截断，否则差评率会永远偏低；
4. 点赞数用幂律，制造少量高赞评论。

好处是**可复现、可调参**，而不是「我抓了一份数据」。

三条版本曲线是刻意设计的：归墟 1.2→1.3 性能与数值恶化（均分 7.28→5.62），星海清扫队 2.0→2.1 付费争议（7.68→4.98），长夜将至 1.0→1.1 修复回温（5.63→7.58）。

### 真实 Steam 中文评论示例

仓库内置 [Counter-Strike 中文评论 CSV](data/real/steam-counter-strike-zh.csv)，可从网页的「数据语料」上传，选择布尔推荐制、预览并确认。导入后可问「Counter-Strike 的低分评论提到了哪些方面？」。同名游戏已有数据会被替换。命令行也可合并到当前语料：

```bash
python scripts/import_reviews.py --input data/real/steam-counter-strike-zh.csv --score-scale bool --merge
```

原始语料来自 [kieranpoc 的 Steam Reviews](https://www.kaggle.com/datasets/kieranpoc/steam-reviews)，本样本取自 [adde023 的 Parquet 转存](https://huggingface.co/datasets/adde023/steam-reviews)。数据集页面标注 [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)，此 CSV 单独沿用该署名与非商业许可。评论文本来自原玩家，代码的 MIT 许可仅适用于代码。

抽样取转存的 default/train 起始 1600 行，筛选简体中文、完整且非空的评论，按评论 ID 去重。另过滤了 2 条不足两字符的文本；共 79 条，日期范围 2023-09-29 至 2023-10-26（UTC），推荐 76 条，不推荐 3 条。保留原文、推荐标记、点赞数和原评论 ID（加 steam- 前缀），转换时间戳为日期，省略账户信息。1/0 表示推荐/不推荐；导入后展示的十分制分数是映射值。数据没有可靠版本字段，按日期窗口比较。顺序抽取且低分样本很少，统计仅适合验证流程。

### 接真实数据集

外部数据集（Steam、TapTap、HuggingFace 上的评论语料，或自己从后台导出的 Excel）字段名和分制都不一样，中间需要一层映射。`scripts/import_reviews.py` 负责这件事。

**① 页面上传（推荐）**：左侧「数据语料」→ 选文件 → 选择评分分制、可选更新切分日期和自定义列名 → **预览** → 核对标准化样例、丢弃统计、将替换的游戏 → **确认写入**。预览不会改变语料；修改配置后必须重新预览。确认后自动刷新检索索引和语料数量，无需重启。预览后若其他导入改变了语料，写入会被拒绝，需重新预览。支持 `.xlsx / .xlsm / .csv / .jsonl / .json`，单文件上限 30MB，Excel 解压总量上限 100MB。

**② 命令行**（同一份逻辑，`scripts/import_reviews.py` 既被页面调用也被 CLI 调用）：

```bash
# Excel 直接传，不用先转 CSV
python scripts/import_reviews.py --input 鸣潮_评论导出.xlsx --out data/reviews.json

# 想保留原有样例数据，加 --merge（同名游戏的旧数据被替换，其他游戏保留）
python scripts/import_reviews.py --input 鸣潮_评论导出.xlsx --merge

# CSV / JSONL 同理
python scripts/import_reviews.py --input steam_reviews.csv --game 归墟 --out data/reviews.json
python scripts/import_reviews.py --input x.jsonl --split-date 2026-09-01

# 10 分制数据可能全部低于 5 分，手动指定以免误判为 5 星制
python scripts/import_reviews.py --input reviews.csv --score-scale 10 --merge --dry-run
# 核对无误后去掉 --dry-run 再执行
```

⚠️ 不加 `--merge` 时会**整表覆盖** `data/reviews.json`（原有 360 条样例会被替换），只想替换某个游戏时记得加这个开关。

它处理四件麻烦事：

1. **格式** —— `.xlsx` 用 `zipfile` + XML 直接解，不依赖 openpyxl（项目保持零第三方依赖）；`.xls` 请先另存为 xlsx 或 CSV；
2. **字段名对齐** —— 按别名表自动找列，中文表头也能认（`游戏名称` / `评论内容` / `发布时间` / `点赞数` / `版本号`），找不到用 `--map text=review_text` 手动指定；
3. **分制归一化** —— 支持自动推测或手动指定 `--score-scale bool/5/10`。0/1 和 true/false 可作为推荐标记；拒绝非有限数值和超出分制范围的评分，不静默截断。自动识别存在歧义，预览会提示核对。统一折到内部 1-10 分（差评阈值 4.0、好评阈值 7.0）；
4. **日期与版本** —— Excel 日期序列号（如 `46338`）自动转 `2026-11-12`；真实评论基本没有 `version` 字段时，用 `--split-date` 按发布日期切成 `before` / `after`，版本对比照常工作。

无日期或日期无效时保留为空，不捏造日期；这类评论可参与版本归因，但不能进入日期窗口。若导入时指定了切分日期，则无法确定所属窗口的记录会被丢弃并计数。空导入不会替换已有数据，写入采用同目录临时文件与原子替换；保留其他游戏的引用 ID，处理新增 ID 碰撞。网页写入后热更新，CLI 写入后需重启已运行的服务。

归因词典主要面向中文，英文或行业黑话的覆盖有限；大样本也不保证代表性，需要关注采样偏差、重复评论和数据来源。

## 为什么不是又一个「调 API 的聊天框」

普通 LLM 应用是「一问一答」，三层混在一起，答错了也不知道错在哪。这里把职责切开：

| 层 | 谁负责 | 出问题时的表现 | 怎么定位 |
| --- | --- | --- | --- |
| **决策** | 模型（Function Calling） | 该归因却去检索了 | 看事件流里调了哪个工具 |
| **执行** | 普通 Python 函数 | 调对了但结果不相关 | 看 `tool_result` 的返回 |
| **生成** | 模型（拿结果写人话） | 数据对，答案跑题 | 看 `final` 与工具结果的对应 |

`eval/` 分别检查工具选择、关键参数、事实组、引用 ID 存在性，以及额外/重复调用。事实组匹配仍属于字符串核对，不能替代人工审核生成内容的忠实度。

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
| `eval/` | 26 条用例的离线评测 + 历史真实模型基线及当前 mock 报告 |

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

模型名称、接口和价格请以你所用服务的控制台为准。`.env.example` 为示例配置；密钥只保留在本地 `.env` 中。

## 评测

```bash
python -m unittest discover -s tests    # 67 项离线单元及 HTTP 接口测试
python eval/run_eval.py --provider mock # 26 条，产出 eval/report.mock.md 和 report.mock.json
# 配置本地 .env 后再运行，调用真实模型会产生费用
python eval/run_eval.py --provider openai --out eval/report.openai.md
```

### 历史基线（旧版 16 条用例和旧判据）

| 指标 | mock（规则路由） | `deepseek-flash` |
| --- | --- | --- |
| 工具选择准确率（集合完全一致） | 100% | **50%** |
| 工具覆盖率（期望的都调到了） | 100% | **93.8%** |
| 关键词命中率 | 100% | **93.8%** |
| 平均工具调用次数 | 1.06 | 2.25 |
| 端到端延迟 p50 | < 10 ms | 6.1 s |
| 报错 | 0 | 0 |

上表保留自原仓库的 `eval/report.md`，不代表本次修改后的表现，也不能与新的 26 条用例直接比较。当前 `report.mock.md` 的 26/26 通过仅证明离线工程链路和断言通过，尚未复跑真实模型。

新版每个事实组都必须命中，组内允许已列出的同义词；不再「命中一个词就整题通过」。有参数断言的用例检查游戏、版本或日期范围；引用检查仅验证 ID 是否存在，无法自动证明原话和结论完全忠实。失败用例令脚本以非零状态退出，便于 CI 阻止回归。

历史数字的解释：

1. **mock 的 100% 不算数**。它是关键词规则路由，16 条用例又照着它写的，满分只证明链路通。真实模型一上来就掉到 50% / 93.8%，这才是「模型能力」的真实起点。
2. **严格一致率的低分主要来自「多调」而非「调错」**。真实模型会在归因之后顺带检索原话、在对比之后再补一次归因，属于合理冗余；所以补了「覆盖率」这个指标，只罚漏调（本期唯一漏调是 q04：问「差评涨了多少」它只做了版本对比，没做归因拆分）。同一个模型连跑两次严格一致率 62.5% / 50%，**说明这个指标本身受采样波动影响大**，单次结果不能当结论。
3. 旧版 q15 强制出现工具英文名，容易误伤自然语言回答；新版允许「检索 / 归因 / 对比」等预先定义的等价表达，仍不是开放式语义评测。

## 已知局限（面试时会被问到的）

1. **归因是规则不是模型**：靠词典映射，遇到反讽、黑话、「明褒暗贬」会漏判；好处是可解释、可复现、不花钱。真实场景应换成小模型分类 + 规则兜底。
2. **数据是样例**：360 条、3 款虚构游戏，指标只对这批数据有意义。
3. **评测仍偏字符串匹配**：已增加全事实组、参数与引用检查，但不能证明语义正确，仍需真实语料、人工标注及真实模型复测。
4. **没有 token 级流式**：SSE 推的是事件（`start/tool_call/tool_result/final`），不是逐字输出。
5. **导入接口没有鉴权**：服务只监听 `127.0.0.1`，所以现在无所谓；要部署到公网，必须先加上传鉴权、文件类型与内容校验，否则任何人都能改语料并让统计结论失真。
6. **时间窗口不等于因果结论**：支持明确日期筛选，但尚未控制评论来源、用户构成、重复刷评等混杂因素，也未计算置信区间。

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
- [x] **修复统计与边界**：未知范围拒绝扩大检索，按比例比较方面变化，明确多标签与方面情感的区别
- [x] **严格日期窗口**：完整日期校验、重叠拒绝、无数据与缺日期处理
- [x] **导入预览与确认**：分制、字段映射、切分日期、覆盖范围、原子写入与预览过期检测
- [x] **调用预算收尾**：限制实际执行次数，耗尽后禁用工具总结，失败保留已有结果
- [x] **加强确定性评测**：全事实组、参数、引用 ID、重复调用；新增 34 项回归测试
- [ ] **语义评测与新版真实模型复测**：人工标注答案、检查引用忠实度、多次运行报告波动
- [ ] **归因升级**：词典规则 → 小模型分类 + 规则兜底，对比两者的误判率
- [ ] **换真实评论数据**：Steam 中文评论按日期切窗口，验证切块与归因在真实噪声下的表现
- [ ] **token 级流式**：把 SSE 从事件级改成逐 token 推送
- [ ] **工具级重试**：按错误类型区分「重试 / 换参数 / 放弃」

## License

MIT

### TapTap App 平台评论实验

数据源为中国区 App Store 的 TapTap 应用（ID 1444595166）用户评价。原始星级采用五星制。仅在本地保存评论及模型，位置为 data/local-taptap。训练输入 reviews.json 需含 text 字段。训练脚本按唯一文本划分训练集与留出集，用八类关键词生成弱标签，再以字符二元组训练多标签线性分类器。输出的匹配指标衡量与弱标签的一致性，人工标注评估尚待完成。

在仓库根目录运行以下命令可重训并启动专用演示实例：

```powershell
python -m scripts.train_taptap_topics
python scripts/import_reviews.py --input data/local-taptap/reviews.json --score-scale 5 --out data/local-taptap/agent.json
$env:REVIEWS_FILE = (Resolve-Path data/local-taptap/agent.json).Path
$env:LLM_PROVIDER = 'mock'
python -m app.server 8011
```
