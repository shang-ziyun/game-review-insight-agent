"""工具层：模型只能通过这三个函数接触外部世界。

评价洞察场景的三个工具，对应运营真实工作流的三步：
    search_reviews   → 玩家到底说了什么（原始证据）
    analyze_aspects  → 问题集中在哪个方面（归因）
    compare_versions → 相比上个版本是变好还是变坏（趋势）

每个工具都是"确定性代码 + 明确 schema"，结果可复现、可测试。
方面归因是关键词规则而非模型分类，局限写在 app/aspects.py 里，不藏着。
"""
import json
import pathlib
from statistics import mean

from .aspects import NEGATIVE_MAX, POSITIVE_MIN, aspects_of
from .retriever import BM25Index

ROOT = pathlib.Path(__file__).resolve().parent.parent
REVIEWS_FILE = ROOT / "data" / "reviews.json"

_reviews: list[dict] | None = None
_index_cache: dict[tuple[str, str], BM25Index] = {}


# ---------- 数据加载与索引 ----------

def all_reviews() -> list[dict]:
    global _reviews
    if _reviews is None:
        _reviews = json.loads(REVIEWS_FILE.read_text(encoding="utf-8"))
    return _reviews


def reload_reviews() -> int:
    """导入新语料后清掉内存缓存与 BM25 索引，返回当前条数。

    检索索引按 (game, version) 缓存，换了数据如果不清，页面上搜到的还是旧评论。
    """
    global _reviews
    _reviews = None
    _index_cache.clear()
    return len(all_reviews())


def games() -> list[str]:
    return sorted({r["game"] for r in all_reviews()})


def versions_of(game: str) -> list[str]:
    """按时间先后返回该游戏的版本列表。"""
    rows = [r for r in all_reviews() if r["game"] == game]
    first_date: dict[str, str] = {}
    for r in rows:
        v = r["version"]
        if v not in first_date or r["date"] < first_date[v]:
            first_date[v] = r["date"]
    return [v for v, _ in sorted(first_date.items(), key=lambda kv: kv[1])]


def _resolve_game(name: str) -> str:
    """容错：玩家可能说'归墟'、'归墟手游'，也可能带空格。"""
    name = (name or "").strip()
    if not name:
        return ""
    pool = games()
    if name in pool:
        return name
    for g in pool:
        if name in g or g in name:
            return g
    return ""


def _resolve_version(game: str, version: str) -> str:
    version = (version or "").strip().lstrip("vV")
    if not game:
        return version
    pool = versions_of(game)
    if not version:
        return ""
    if version in pool:
        return version
    for v in pool:
        if v.startswith(version) or version.startswith(v):
            return v
    return version


def _select(game: str = "", version: str = "") -> list[dict]:
    rows = all_reviews()
    if game:
        rows = [r for r in rows if r["game"] == game]
    if version:
        rows = [r for r in rows if r["version"] == version]
    return rows


def _index_for(game: str, version: str) -> BM25Index:
    key = (game, version)
    if key not in _index_cache:
        docs = [
            {
                "id": r["id"],
                "title": f"{r['game']} {r['version']}",
                "source": r["version"],
                "text": r["text"],
            }
            for r in _select(game, version)
        ]
        _index_cache[key] = BM25Index(docs)
    return _index_cache[key]


def _by_id(rid: str) -> dict:
    return next(r for r in all_reviews() if r["id"] == rid)


def _fmt(r: dict, width: int = 92) -> str:
    text = r["text"] if len(r["text"]) <= width else r["text"][:width] + "…"
    return f"[{r['game']} v{r['version']}｜{r['score']} 分｜赞 {r['likes']}｜{r['date']}] {text}"


def _sentence_for(text: str, aspect: str) -> str:
    """取评论里真正讲到这个方面的那一句。

    一条评论常同时吐槽几个方面，直接取第一句会让"运营客服"下面挂着
    "战令卖 68"这种付费吐槽，看起来像归因错了，其实是引用错了句子。
    """
    from .aspects import ASPECT_KEYS

    keys = ASPECT_KEYS.get(aspect, ())
    for sent in text.split("。"):
        if any(k in sent.lower() for k in keys):
            sent = sent.strip()
            return sent if len(sent) <= 76 else sent[:76] + "…"
    head = text.split("。")[0].strip()
    return head if len(head) <= 76 else head[:76] + "…"


# ---------- 工具实现 ----------

def search_reviews(query: str, game: str = "", version: str = "", limit: int = 8) -> str:
    """按语义关键词检索原始评论，返回原文与评分，作为一切结论的证据。"""
    g = _resolve_game(game)
    v = _resolve_version(g, version) if g else ""
    index = _index_for(g, v)
    if not index.docs:
        scope = f"{g} v{v}" if g and v else (g or "全部")
        return f"{scope} 没有评论数据。可用游戏：{'、'.join(games())}"

    hits = index.search(query, top_k=max(1, min(int(limit or 8), 20)))
    if not hits:
        return f"在 {g or '全部游戏'} 里没有检索到与「{query}」相关的评论。"

    rows = [_by_id(h["id"]) for h in hits]
    rows.sort(key=lambda r: -r["score"])  # 先看好评，方便对比两极观点
    lines = [f"命中 {len(rows)} 条（按评分从高到低）："]
    lines += [_fmt(r) for r in rows]
    return "\n".join(lines)


def analyze_aspects(game: str, version: str = "") -> str:
    """把一个版本的评论按方面归因，回答"差评到底差在哪"。"""
    g = _resolve_game(game)
    if not g:
        return f"没有找到这款游戏。可用：{'、'.join(games())}"
    v = _resolve_version(g, version)

    rows = _select(g, v)
    if not rows:
        return f"{g} 没有 {v} 版本的评论。可用版本：{'、'.join(versions_of(g))}"

    total = len(rows)
    avg = mean(r["score"] for r in rows)
    negs = [r for r in rows if r["score"] <= NEGATIVE_MAX]
    pos = [r for r in rows if r["score"] >= POSITIVE_MIN]

    # 方面归因：统计提及数与其中的差评数
    stats: dict[str, dict] = {}
    for r in rows:
        for a in aspects_of(r["text"]):
            s = stats.setdefault(a, {"mention": 0, "neg": 0, "pos": 0, "top_neg": None, "top_pos": None})
            s["mention"] += 1
            if r["score"] <= NEGATIVE_MAX:
                s["neg"] += 1
                if s["top_neg"] is None or r["likes"] > s["top_neg"]["likes"]:
                    s["top_neg"] = r
            elif r["score"] >= POSITIVE_MIN:
                s["pos"] += 1
                if s["top_pos"] is None or r["likes"] > s["top_pos"]["likes"]:
                    s["top_pos"] = r

    label = f"{g} v{v}" if v else g
    head = (
        f"【{label}】样本 {total} 条，均分 {avg:.2f}，"
        f"差评（≤{NEGATIVE_MAX:.0f} 分）{len(negs)} 条占 {len(negs)/total:.0%}，好评 {len(pos)} 条"
    )

    problems = sorted(
        [a for a in stats if stats[a]["neg"] > 0],
        key=lambda a: -stats[a]["neg"],
    )[:5]
    lines = [head, "", "问题归因（按差评条数降序）："]
    if not problems:
        lines.append("没有明显的差评聚集方面。")
    for i, a in enumerate(problems, 1):
        s = stats[a]
        ratio = s["neg"] / s["mention"]
        line = f"{i}. {a}：提及 {s['mention']} 条，其中差评 {s['neg']} 条（{ratio:.0%}）"
        lines.append(line)
        if s["top_neg"]:
            t = s["top_neg"]
            snippet = _sentence_for(t["text"], a)
            lines.append(f"   高赞差评（赞 {t['likes']}）：{snippet}")

    # 只有"好评多于差评、且在该方面提及中占比过半"的方面才叫口碑好，
    # 否则会和上面的问题清单自相矛盾（同一个方面既在问题里又在优点里）
    merits = sorted(
        [
            a
            for a in stats
            if stats[a]["pos"] >= 3
            and stats[a]["pos"] > stats[a]["neg"]
            and stats[a]["pos"] / stats[a]["mention"] >= 0.35
        ],
        key=lambda a: -stats[a]["pos"] / stats[a]["mention"],
    )[:3]
    if merits:
        lines.append("")
        lines.append("口碑较好的方面：" + "、".join(f"{a}（好评 {stats[a]['pos']} 条）" for a in merits))

    return "\n".join(lines)


def compare_versions(game: str, base_version: str = "", target_version: str = "") -> str:
    """对比同一游戏两个版本的口碑变化，定位是哪个方面恶化/改善。"""
    g = _resolve_game(game)
    if not g:
        return f"没有找到这款游戏。可用：{'、'.join(games())}"

    vs = versions_of(g)
    if len(vs) < 2:
        return f"{g} 只有一个版本（{'、'.join(vs)}），无法对比。"
    base = _resolve_version(g, base_version) or vs[-2]
    target = _resolve_version(g, target_version) or vs[-1]
    if base not in vs or target not in vs:
        return f"版本不存在。{g} 可用版本：{'、'.join(vs)}"
    if base == target:
        return "两个版本相同，无法对比。"

    old, new = _select(g, base), _select(g, target)
    if not old or not new:
        return "其中一个版本没有评论数据。"

    def summary(rows):
        total = len(rows)
        neg = [r for r in rows if r["score"] <= NEGATIVE_MAX]
        return mean(r["score"] for r in rows), len(neg) / total, total

    a_avg, a_neg, a_n = summary(old)
    b_avg, b_neg, b_n = summary(new)

    def aspect_neg(rows):
        counter: dict[str, int] = {}
        for r in rows:
            if r["score"] <= NEGATIVE_MAX:
                for a in aspects_of(r["text"]):
                    counter[a] = counter.get(a, 0) + 1
        return counter

    ao, an = aspect_neg(old), aspect_neg(new)
    deltas = {a: an.get(a, 0) - ao.get(a, 0) for a in set(ao) | set(an)}
    worse = sorted([a for a in deltas if deltas[a] > 0], key=lambda a: -deltas[a])[:3]
    better = sorted([a for a in deltas if deltas[a] < 0], key=lambda a: deltas[a])[:3]

    def span(rows) -> str:
        """每个版本本身是一段发布后的时间窗，对比即"更新前后两个时间窗"的对比。"""
        ds = sorted(r["date"] for r in rows)
        return f"{ds[0]} ~ {ds[-1]}" if ds else "—"

    lines = [
        f"【{g}】更新前 v{base}（{span(old)}） → 更新后 v{target}（{span(new)}），各 {a_n} / {b_n} 条",
        f"均分 {a_avg:.2f} → {b_avg:.2f}（{b_avg - a_avg:+.2f}）",
        f"差评率 {a_neg:.0%} → {b_neg:.0%}（{(b_neg - a_neg) * 100:+.0f} 个百分点）",
    ]
    if worse:
        lines.append("")
        lines.append("差评增加最多的方面：")
        for a in worse:
            lines.append(f"- {a}：差评 {ao.get(a, 0)} → {an.get(a, 0)} 条（{deltas[a]:+d}）")
    if better:
        lines.append("")
        lines.append("差评减少最多的方面：")
        for a in better:
            lines.append(f"- {a}：差评 {ao.get(a, 0)} → {an.get(a, 0)} 条（{deltas[a]:+d}）")
    if not worse and not better:
        lines.append("两个版本的差评方面没有明显变化。")
    return "\n".join(lines)


# ---------- 暴露给模型的 schema ----------

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_reviews",
            "description": "检索玩家评论原文（带评分、点赞、版本、日期）。需要引用玩家具体说法、或被要求'举几个例子'时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索关键词，如'掉帧 卡顿'、'礼包 太贵'"},
                    "game": {"type": "string", "description": "游戏名，如'归墟'；留空表示全库检索"},
                    "version": {"type": "string", "description": "版本号，如'1.3'；留空表示该游戏全部版本"},
                    "limit": {"type": "integer", "description": "返回条数，默认 8"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_aspects",
            "description": "按方面（性能/付费/数值平衡/剧情文案/玩法手感/BUG稳定性/运营客服/美术音乐）归因一个版本的评论，输出各方面差评条数与高赞差评原文。回答'为什么差评多/玩家在抱怨什么'必须先用它。",
            "parameters": {
                "type": "object",
                "properties": {
                    "game": {"type": "string", "description": "游戏名，如'归墟'"},
                    "version": {"type": "string", "description": "版本号，如'1.3'；留空表示该游戏全部版本合并统计"},
                },
                "required": ["game"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_versions",
            "description": "对比同一游戏两个版本的口碑变化：均分、差评率、哪些方面差评增加/减少。回答'这次更新是不是变差了/和上个版本比怎么样'必须用它。",
            "parameters": {
                "type": "object",
                "properties": {
                    "game": {"type": "string", "description": "游戏名"},
                    "base_version": {"type": "string", "description": "作为基准的旧版本，留空取倒数第二个版本"},
                    "target_version": {"type": "string", "description": "要比较的新版本，留空取最新版本"},
                },
                "required": ["game"],
            },
        },
    },
]

REGISTRY = {
    "search_reviews": search_reviews,
    "analyze_aspects": analyze_aspects,
    "compare_versions": compare_versions,
}


def call_tool(name: str, arguments: dict) -> str:
    fn = REGISTRY.get(name)
    if fn is None:
        return f"未知工具：{name}，可用：{'、'.join(REGISTRY)}"
    try:
        return str(fn(**arguments))
    except TypeError as exc:
        return f"参数错误：{exc}"
    except Exception as exc:  # 工具失败不应让整条链路崩掉
        return f"工具执行失败：{type(exc).__name__}: {exc}"
