"""模型层：一个统一接口，两种实现。

MockLLM          —— 规则版"假模型"，不联网，用于跑通链路与离线评测；
OpenAICompatLLM  —— 走 OpenAI 兼容协议，DeepSeek / 通义 / 智谱 / 硅基流动 / Ollama 都能接。

切换只改 .env 里的 LLM_PROVIDER 与 LLM_API_KEY，不改任何业务代码——
这是"模型可替换"的工程底线，也是面试里被追问"换模型要改多少"时的答案。
"""
import json
import re
import urllib.error
import urllib.request

from . import config

SYSTEM_PROMPT = """你是 TapTap 风格的游戏攻略助手「星轨小助手」。
规则：
1. 回答游戏机制、打法、养成、配装问题前，必须先调用 search_wiki 检索知识库，不要凭记忆编造数值。
2. 涉及排名、评分、品类推荐时调用 get_game_rank。
3. 用户给了攻击/暴击率/暴击伤害等面板数值时调用 calc_build 做期望伤害测算。
4. 可以连续调用多个工具；拿到结果后给出简洁结论，并注明依据来自哪份资料。
5. 如果检索不到，直接说明"知识库暂无相关记录"，不要猜测。"""


class MockLLM:
    """用关键词规则模拟"会走 ReAct"的模型，保证没有 API Key 也能演示全链路。"""

    name = "mock"

    _WIKI_KEYS = ("攻略", "怎么", "如何", "机制", "新手", "开局", "打法", "破盾", "boss", "配装", "词条", "养成", "资源")
    _RANK_KEYS = ("排名", "榜单", "排行", "评分", "热门", "什么游戏", "推荐", "品类", "好玩")
    _ABILITY_KEYS = ("你能做什么", "你可以做什么", "你会做什么", "你会什么", "能干什么",
                     "有什么功能", "能帮我做什么", "你是谁")

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        question = ""
        for msg in reversed(messages):
            if msg["role"] == "user":
                question = msg["content"]
                break
        called = [m.get("name") for m in messages if m["role"] == "tool"]
        observations = [m["content"] for m in messages if m["role"] == "tool"]
        low = question.lower()

        # 问"你能做什么"是在问能力边界，不该去调任何工具。
        # 这条分支存在的意义：把"该不该调工具"本身也当作一种决策来对待。
        if any(k in question for k in self._ABILITY_KEYS):
            return {"content": self._intro(tools), "tool_calls": []}

        # 按优先级挑一个"还没调用过"的工具
        if any(k in low for k in self._RANK_KEYS) and "get_game_rank" not in called:
            return self._call("get_game_rank", {"genre": self._guess_genre(low), "top_k": 5})
        if self._has_numbers(question) and "calc_build" not in called:
            args = self._parse_panel(question)
            if args:
                return self._call("calc_build", args)
        if any(k in low for k in self._WIKI_KEYS) and "search_wiki" not in called:
            return self._call("search_wiki", {"query": self._clean_query(question), "top_k": 3})
        if not called:
            return self._call("search_wiki", {"query": self._clean_query(question), "top_k": 3})

        return {"content": self._compose(observations, question), "tool_calls": []}

    # ---- 内部工具 ----
    @staticmethod
    def _call(name: str, arguments: dict) -> dict:
        return {
            "content": None,
            "tool_calls": [{"id": f"mock-{name}", "name": name, "arguments": arguments}],
        }

    @staticmethod
    def _intro(tools: list[dict] | None) -> str:
        """能力自述：直接读工具清单，不在代码里另写一份说明书（避免两处不同步）。"""
        lines = ["我先把能做的事说清楚——都是**先查资料再回答**，不凭记忆报数值："]
        for tool in tools or []:
            fn = tool.get("function", {})
            desc = (fn.get("description") or "").split("。")[0]
            lines.append(f"- `{fn.get('name')}`：{desc}")
        lines.append("")
        lines.append("直接问就行，比如「熔核巨像二阶段怎么打」，"
                     "或「面板：攻击 3000｜暴击率 45%｜暴击伤害 150%，该换什么词条」。")
        return "\n".join(lines)

    @staticmethod
    def _has_numbers(text: str) -> bool:
        return len(re.findall(r"\d+(?:\.\d+)?", text)) >= 2

    @staticmethod
    def _guess_genre(text: str) -> str:
        for word in ("回合制", "卡牌", "RPG", "动作", "策略", "模拟"):
            if word.lower() in text:
                return word
        return ""

    @staticmethod
    def _parse_panel(text: str) -> dict | None:
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)]
        if len(nums) < 3:
            return None
        atk, cr, cd = nums[0], nums[1], nums[2]
        if cr > 1:
            cr = cr / 100
        if cd > 5:
            cd = cd / 100
        args = {"atk": atk, "crit_rate": cr, "crit_dmg": cd}
        if len(nums) >= 4:
            bonus = nums[3] / 100 if nums[3] > 1 else nums[3]
            args["dmg_bonus"] = bonus
        return args

    @staticmethod
    def _clean_query(text: str) -> str:
        for w in ("请问", "帮我", "告诉我", "一下", "怎么样", "怎么办", "？", "?", "吗", "呢"):
            text = text.replace(w, " ")
        return text.strip()

    @staticmethod
    def _compose(observations: list[str], question: str = "") -> str:
        """mock 模式不做"生成"，只做"直出"：

        - 检索结果 → 取 BM25 排名第一的切块，摘前两句原文，并标出来源；
        - 榜单/测算 → 结构化文本原样输出。
        这样答案质量 == 检索质量，不会出现"规则拼句子拼出个跑题答案"的尴尬，
        也让评测分数真正反映检索与工具选择，而不是模板文笔。
        """
        if not observations:
            return "知识库暂无相关记录。"

        wiki = [o for o in observations if o.lstrip().startswith("【")]
        others = [o for o in observations if not o.lstrip().startswith("【")]
        parts: list[str] = []

        if wiki:
            head = re.match(r"【([^】]+)】(?:\(BM25=[^)]*\))?\n(.*)", wiki[0], re.S)
            title, body = (head.group(1), head.group(2)) if head else ("知识库", wiki[0])
            sentences = [s.strip() for s in re.split(r"[。\n]", body) if len(s.strip()) > 5]
            excerpt = "。".join(sentences[:2])
            if excerpt:
                excerpt += "。"
            if len(excerpt) > 240:
                excerpt = excerpt[:240] + "…"
            parts.append(f"**{title}**\n{excerpt}".rstrip())

            cited = [m.group(1) for w in wiki[1:] if (m := re.match(r"【([^】]+)】", w))]
            if cited:
                parts.append("另见：" + "、".join(cited))

        if others:
            parts.append(others[0].strip())

        return (
            "\n\n".join(parts)
            + "\n\n（mock 模式不做生成：以上为检索原文与工具计算结果。"
              "接入真实模型后，这一段会由模型改写为自然语言回答。）"
        )


class OpenAICompatLLM:
    name = "openai-compatible"

    def __init__(self) -> None:
        if not config.API_KEY:
            raise RuntimeError("缺少 LLM_API_KEY，请检查 .env")

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        body: dict = {"model": config.MODEL, "messages": messages, "temperature": 0.2}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        req = urllib.request.Request(
            f"{config.BASE_URL}/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {config.API_KEY}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "ignore")[:300]
            raise RuntimeError(f"模型接口 {exc.code}：{detail}") from exc
        message = payload["choices"][0]["message"]
        calls = []
        for call in message.get("tool_calls") or []:
            fn = call["function"]
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            calls.append({"id": call["id"], "name": fn["name"], "arguments": args})
        return {"content": message.get("content"), "tool_calls": calls}


def build_llm():
    if config.PROVIDER == "mock":
        return MockLLM()
    return OpenAICompatLLM()
