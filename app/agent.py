"""Agent 主循环：ReAct（Reason → Act → Observe）。

一轮对话的事件流：
    start → (tool_call → tool_result)* → final
前端把这串事件流式渲染出来，"对话"就变成了"可观测的事件处理过程"——
这也是岗位 JD 里"对话到处理事件"最直白的实现。

关键设计：
* 最大步数上限，防止模型在工具之间打转（死循环是 Agent 最常见的坑）；
* 工具失败只回灌错误文本，不让整条链路崩溃；
* 每一步都以事件 yield 出去，方便前端展示、也方便离线评测统计步数。
"""
import json
import time

from . import config
from .llm import SYSTEM_PROMPT, build_llm
from .memory import memory
from .tools import TOOLS, call_tool


def run(question: str, session_id: str = "default", llm=None):
    llm = llm or build_llm()
    t0 = time.perf_counter()
    shown = question
    enriched = memory.enrich(session_id, question)
    messages = (
        [{"role": "system", "content": SYSTEM_PROMPT}]
        + memory.history_messages(session_id)
        + [{"role": "user", "content": enriched}]
    )

    yield {
        "type": "start",
        "provider": getattr(llm, "name", "unknown"),
        "rewritten": enriched != question,  # 本轮是否做了指代补全
    }

    for step in range(1, config.MAX_STEPS + 1):
        try:
            reply = llm.chat(messages, TOOLS)
        except Exception as exc:
            yield {"type": "error", "message": f"模型调用失败：{exc}"}
            return

        calls = reply.get("tool_calls") or []
        if not calls:
            answer = (reply.get("content") or "").strip()
            memory.add(session_id, shown, answer)
            yield {
                "type": "final",
                "content": answer,
                "steps": step,
                "ms": round((time.perf_counter() - t0) * 1000, 1),
            }
            return

        messages.append(
            {
                "role": "assistant",
                "content": reply.get("content") or "",
                "tool_calls": [
                    {
                        "id": c["id"],
                        "type": "function",
                        "function": {
                            "name": c["name"],
                            "arguments": json.dumps(c["arguments"], ensure_ascii=False),
                        },
                    }
                    for c in calls
                ],
            }
        )
        for call in calls:
            yield {"type": "tool_call", "step": step, "name": call["name"], "args": call["arguments"]}
            t_tool = time.perf_counter()
            result = call_tool(call["name"], call["arguments"])
            yield {
                "type": "tool_result",
                "step": step,
                "name": call["name"],
                "preview": result[:300] + ("…" if len(result) > 300 else ""),
                "chars": len(result),
                "ms": round((time.perf_counter() - t_tool) * 1000, 1),
            }
            messages.append(
                {"role": "tool", "tool_call_id": call["id"], "name": call["name"], "content": result}
            )

    yield {"type": "error", "message": f"超过最大推理步数（{config.MAX_STEPS}），已中止。"}
