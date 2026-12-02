"""集中读取配置。没有 .env 时全部走默认值（mock provider），保证零配置可跑。"""
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_env() -> None:
    """极简 .env 解析，避免为一个文件引入额外依赖。"""
    path = ROOT / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env()

# mock：不联网的规则版模型，用于跑通链路与离线评测
# openai：任何 OpenAI 兼容接口（DeepSeek / 通义 / 智谱 / 硅基流动 / Ollama 均可）
PROVIDER = os.getenv("LLM_PROVIDER", "mock")
API_KEY = os.getenv("LLM_API_KEY", "")
BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
MODEL = os.getenv("LLM_MODEL", "deepseek-flash")

MAX_STEPS = max(1, int(os.getenv("AGENT_MAX_STEPS", "5")))
MAX_HISTORY_TURNS = int(os.getenv("AGENT_MAX_HISTORY_TURNS", "6"))
