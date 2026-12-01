"""会话记忆：只做两件事——保留最近若干轮、处理指代。

刻意不引入向量长期记忆：游戏的对话多是"刚才那个 BOSS"这类短期指代，
滑动窗口 + 指代改写就能解决 90% 的问题，剩下的属于过度设计。
上下文超长时的截断动作也会被记录，方便在面试里讲"上下文膨胀"到底怎么处理。
"""
import re

from . import config

PRONOUNS = ("它", "他", "这个", "那个", "上面", "刚才", "继续", "还有呢")


class SessionMemory:
    def __init__(self, max_turns: int | None = None):
        self.max_turns = max_turns or config.MAX_HISTORY_TURNS
        self._sessions: dict[str, dict] = {}

    def _get(self, session_id: str) -> dict:
        return self._sessions.setdefault(session_id, {"turns": [], "truncated": 0})

    def history_messages(self, session_id: str) -> list[dict]:
        turns = self._get(session_id)["turns"][-self.max_turns :]
        messages: list[dict] = []
        for turn in turns:
            messages.append({"role": "user", "content": turn["q"]})
            messages.append({"role": "assistant", "content": turn["a"]})
        return messages

    def enrich(self, session_id: str, question: str) -> str:
        """短问题 + 指代词 → 把上一轮问题补进去，缓解"它指谁"的丢参。

        注意：裸"那"不算指代词。"那你可以做什么""那我该选哪个"里的"那"只是句首语气词，
        若也算指代，就会把上一轮的问题（甚至上一轮面板里的数字）拼进来，
        导致下一轮误判成"数值测算"，调错工具。所以只认真正的指代对象。
        """
        state = self._get(session_id)
        if not state["turns"]:
            return question
        if len(question) <= 15 and any(p in question for p in PRONOUNS):
            last_q = state["turns"][-1]["q"]
            return f"{question}\n（上下文提示：上一轮用户问的是「{last_q}」）"
        return question

    def add(self, session_id: str, question: str, answer: str) -> None:
        state = self._get(session_id)
        state["turns"].append({"q": question, "a": answer})
        if len(state["turns"]) > self.max_turns:
            dropped = len(state["turns"]) - self.max_turns
            state["turns"] = state["turns"][-self.max_turns :]
            state["truncated"] += dropped

    def stats(self, session_id: str) -> dict:
        state = self._get(session_id)
        return {"turns": len(state["turns"]), "truncated": state["truncated"]}


memory = SessionMemory()


def strip_context_hint(text: str) -> str:
    return re.sub(r"\n（上下文提示：.*?）$", "", text, flags=re.S)
