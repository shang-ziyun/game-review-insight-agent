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

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        question = ""
        for msg in reversed(messages):
            if msg["role"] == "user":
                question = msg["content"]
                break
        called = [m.get("name") for m in messages if m["role"] == "tool"]
        observations = [m["content"] for m in messages if m["role"] == "tool"]
        low = question.lower()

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
        """从工具结果里挑与问题最相关的句子拼答案（模拟模型的摘要能力）。"""
        if not observations:
            return "知识库暂无相关记录。"
        q_bigrams = {question[i : i + 2] for i in range(len(question) - 1)}

        def score(sentence: str) -> float:
            hits = sum(1 for i in range(len(sentence) - 1) if sentence[i : i + 2] in q_bigrams)
            return hits / (len(sentence) + 1) ** 0.5

        scored: list[tuple[float, int, int, str]] = []
        for rank, obs in enumerate(observations):
            # 去掉【来源 · 标题】这类元信息，只留正文句子
            body = "\n".join(l for l in obs.splitlines() if not l.strip().startswith("【"))
            for pos, sentence in enumerate(re.split(r"[。；\n]", body)):
                sentence = sentence.strip(" ｜|")
                if len(sentence) < 6:
                    continue
                # 排在前面的 chunk 更相关，给一点位置权重
                scored.append((score(sentence) * (1 - 0.12 * rank), rank, pos, sentence))

        scored.sort(key=lambda x: x[0], reverse=True)
        best = scored[:3]
        # 选中的句子按原文顺序输出，读起来才像人话
        best.sort(key=lambda x: (x[1], x[2]))
        seen = [item[3] for item in best]
        body = "\n".join(f"· {s}" for s in seen)
        return (
            "根据知识库与工具计算结果：\n\n"
            f"{body}\n\n"
            "以上内容来自检索到的资料与工具测算，若与当前版本不符请以官方公告为准。"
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
