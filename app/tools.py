"""工具层：模型只能通过这三个函数接触外部世界。

每个工具都是"确定性代码 + 明确 schema"，这是 Agent 与 LLM 分工的落点：
模型负责决定调谁、传什么参数；真正的计算与查库由代码完成，结果可复现、可测试。
"""
import json
import pathlib

from .retriever import BM25Index

ROOT = pathlib.Path(__file__).resolve().parent.parent
WIKI_DIR = ROOT / "data" / "wiki"
GAMES_FILE = ROOT / "data" / "games.json"

_index: BM25Index | None = None

# 查询里出现这些词，说明用户确实在问版本/修复，此时版本公告可以正常参与排序
VERSION_WORDS = ("版本", "更新", "改动", "修复", "补丁", "公告", "削弱", "加强")



def _split_chunks(markdown: str, source: str) -> list[dict]:
    """按二级标题切块，块是检索与引用的最小单位。"""
    chunks, title, buf = [], source, []
    for line in markdown.splitlines():
        if line.startswith("## "):
            if buf:
                chunks.append({"title": title, "source": source, "text": "\n".join(buf).strip()})
            title, buf = line[3:].strip(), []
        elif line.startswith("# "):
            title = line[2:].strip()
        else:
            buf.append(line)
    if buf:
        chunks.append({"title": title, "source": source, "text": "\n".join(buf).strip()})
    return [c for c in chunks if c["text"]]


def get_index() -> BM25Index:
    global _index
    if _index is None:
        docs = []
        for path in sorted(WIKI_DIR.glob("*.md")):
            docs.extend(_split_chunks(path.read_text(encoding="utf-8"), path.name))
        _index = BM25Index(docs)
    return _index


# ---------- 工具实现 ----------

def search_wiki(query: str, top_k: int = 3) -> str:
    # 先多召回一些候选，再做一次"来源先验"重排：
    # 版本公告里常有"XX 机制描述与实机不符"这类句子，字面命中率很高但答不了"怎么打"，
    # 用户没问版本/修复时不应该是第一条。这类领域先验比调 BM25 参数有效得多。
    candidates = get_index().search(query, top_k=max(top_k * 4, 12))
    if not any(w in query for w in VERSION_WORDS):
        for c in candidates:
            if "版本更新" in c["source"]:
                c["score"] = round(c["score"] * 0.55, 3)
        candidates.sort(key=lambda c: -c["score"])
    hits = candidates[:top_k]
    if not hits:
        return "知识库中没有匹配内容。"
    lines = []
    for h in hits:
        lines.append(f"【{h['source']} · {h['title']}】(BM25={h['score']})\n{h['text']}")
    return "\n\n".join(lines)


def get_game_rank(genre: str = "", top_k: int = 5) -> str:
    data = json.loads(GAMES_FILE.read_text(encoding="utf-8"))
    rows = data
    if genre:
        rows = [g for g in data if genre in g["genre"] or genre in g["name"]]
        if not rows:
            return f"没有找到品类为「{genre}」的游戏，可用品类：{sorted({g['genre'] for g in data})}"
    rows = sorted(rows, key=lambda g: -g["score"])[:top_k]
    return "\n".join(
        f"{i+1}. {g['name']}｜{g['genre']}｜评分 {g['score']}｜热度 {g['heat']}｜{g['note']}"
        for i, g in enumerate(rows)
    )


def calc_build(atk: float, crit_rate: float, crit_dmg: float, dmg_bonus: float = 0.0) -> str:
    """期望伤害 = 攻击 × 增伤系数 × (1 + 暴击率×暴击伤害)。"""
    cr = max(0.0, min(crit_rate, 1.0))
    expected = atk * (1 + dmg_bonus) * (1 + cr * crit_dmg)
    advice = []
    if cr < 0.5:
        advice.append(f"暴击率仅 {cr:.0%}，此时每 1% 暴击率收益高于 1% 暴击伤害，优先堆暴击率至 60% 左右。")
    else:
        advice.append(f"暴击率 {cr:.0%} 已进入收益平衡区，继续堆暴击伤害或增伤词条更划算。")
    if dmg_bonus > 0:
        advice.append(f"增伤已叠加 {dmg_bonus:.0%}，注意与 BOSS 的抗性乘区是否重复计算。")
    return (
        f"面板：攻击 {atk:.0f}｜暴击率 {cr:.0%}｜暴击伤害 {crit_dmg:.0%}｜增伤 {dmg_bonus:.0%}\n"
        f"期望单次伤害 ≈ {expected:.0f}（100 次期望 ≈ {expected*100:.0f}）\n"
        f"建议：{' '.join(advice)}"
    )


# ---------- 暴露给模型的 schema ----------

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_wiki",
            "description": "检索游戏攻略知识库（新手开局、配装词条、BOSS 机制、版本更新）。回答任何'怎么打/怎么养/机制是什么'类问题都必须先调用它。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索关键词，尽量包含专有名词，如'熔核巨像 破盾'"},
                    "top_k": {"type": "integer", "description": "返回条数，默认 3"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_game_rank",
            "description": "查询游戏榜单与评分。用户问排名、评分、热门、某品类有什么游戏时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "genre": {"type": "string", "description": "品类或游戏名，可留空表示全榜"},
                    "top_k": {"type": "integer", "description": "返回前几名，默认 5"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calc_build",
            "description": "按面板数值计算期望伤害并给出词条取舍建议。用户给出攻击/暴击率/暴击伤害等数值时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "atk": {"type": "number", "description": "攻击力"},
                    "crit_rate": {"type": "number", "description": "暴击率，0-1 之间的小数"},
                    "crit_dmg": {"type": "number", "description": "暴击伤害，0-1 之间的小数，如 1.5 表示 150%"},
                    "dmg_bonus": {"type": "number", "description": "增伤，0-1 之间的小数，可选"},
                },
                "required": ["atk", "crit_rate", "crit_dmg"],
            },
        },
    },
]

REGISTRY = {
    "search_wiki": search_wiki,
    "get_game_rank": get_game_rank,
    "calc_build": calc_build,
}


def call_tool(name: str, arguments: dict) -> str:
    fn = REGISTRY.get(name)
    if fn is None:
        return f"未知工具：{name}"
    try:
        return str(fn(**arguments))
    except TypeError as exc:
        return f"参数错误：{exc}"
    except Exception as exc:  # 工具失败不应让整条链路崩掉
        return f"工具执行失败：{type(exc).__name__}: {exc}"
