"""HTTP 层：一个 SSE 接口 + 一个静态页面。

用 SSE 而不是 WebSocket：单向推送够用，实现简单，浏览器原生支持，
面试时"为什么不用 WebSocket"也有得聊（单向、可走 HTTP/2、断线重连成本低）。
"""
import json
import pathlib

from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config
from .agent import run
from .memory import memory

ROOT = pathlib.Path(__file__).resolve().parent.parent
app = FastAPI(title="Tap 游戏攻略 Agent", version="1.0.0")


class ChatIn(BaseModel):
    question: str
    session_id: str = "default"


@app.get("/api/health")
def health() -> dict:
    return {
        "provider": config.PROVIDER,
        "model": config.MODEL if config.PROVIDER != "mock" else "mock(规则模拟)",
        "max_steps": config.MAX_STEPS,
    }


@app.get("/api/memory/{session_id}")
def memory_stats(session_id: str) -> dict:
    return memory.stats(session_id)


@app.post("/api/chat")
def chat(payload: ChatIn) -> StreamingResponse:
    def event_stream():
        for event in run(payload.question, payload.session_id):
            yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )


app.mount("/", StaticFiles(directory=str(ROOT / "static"), html=True), name="static")
