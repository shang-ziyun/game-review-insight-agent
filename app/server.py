"""零依赖 HTTP 服务：只用标准库，clone 下来就能跑。

    python -m app.server          # 默认 http://127.0.0.1:8000

接口与 FastAPI 版（app/main.py）完全一致：
    GET  /              单页前端
    GET  /api/health    当前 provider 与步数上限
    POST /api/chat      SSE 事件流（start → tool_call/tool_result* → final）

为什么用 http.server 而不是 FastAPI：这个项目要能在"没有网络装包"的机器上直接演示。
SSE 的要点只有三条——Content-Type 为 text/event-stream、不设 Content-Length、
每条事件用 \n\n 结尾并立刻 flush；满足这三条，浏览器 fetch 就能边收边渲染。
"""
import importlib.util
import json
import pathlib
import re
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402
from app.agent import run  # noqa: E402
from app.memory import memory  # noqa: E402
from app.tools import TOOLS, all_reviews, games, reload_reviews, DATA_LOCK  # noqa: E402

STATIC = ROOT / "static"
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".js": "application/javascript; charset=utf-8", ".svg": "image/svg+xml"}

TOOL_META = [
    {
        "name": t["function"]["name"],
        "description": t["function"]["description"],
        "params": list(t["function"]["parameters"].get("properties", {}).keys()),
    }
    for t in TOOLS
]




_IMPORTER = None
_IMPORT_LOCK = DATA_LOCK


def _importer():
    """加载 scripts/import_reviews.py（同一份逻辑，CLI 与 HTTP 共用）。"""
    global _IMPORTER
    if _IMPORTER is None:
        path = ROOT / "scripts" / "import_reviews.py"
        spec = importlib.util.spec_from_file_location("import_reviews", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _IMPORTER = mod
    return _IMPORTER


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "TapGuideAgent/1.0"

    def log_message(self, fmt, *args):  # 安静一点，别刷屏
        if "/api/chat" not in self.path:
            return

    # ---------- 工具方法 ----------
    def _json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if status >= 400:
            self.send_header('Connection', 'close')
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: pathlib.Path) -> None:
        if not path.exists() or not path.is_file():
            self._json({"error": "not found"}, 404)
            return
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(path.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---------- 路由 ----------
    def do_GET(self) -> None:
        path = urlsplit(self.path).path  # 忽略 ?q=xxx 这类查询串
        if path in ("/", "/index.html"):
            self._file(STATIC / "index.html")
        elif path == "/api/health":
            self._json({
                "provider": config.PROVIDER,
                "model": config.MODEL if config.PROVIDER != "mock" else "mock(规则模拟)",
                "max_steps": config.MAX_STEPS,
                "max_history_turns": config.MAX_HISTORY_TURNS,
                "reviews": len(all_reviews()),
                "games": len(games()),
                "tools": TOOL_META,
            })
        elif path.startswith("/api/memory/"):
            self._json(memory.stats(path.rsplit("/", 1)[-1]))
        elif path.startswith("/static/"):
            target = (STATIC / path[len("/static/"):]).resolve()
            if not target.is_relative_to(STATIC.resolve()):
                self._json({"error": "not found"}, 404)
                return
            self._file(target)
        else:
            self._json({"error": "not found"}, 404)

    def _import_dataset(self) -> None:
        """接收上传的评论文件（xlsx / csv / jsonl），合并进 data/reviews.json。

        请求体是文件原始字节，文件名放在 ?name= 里——这样就不用解析 multipart，
        标准库也够用。缺游戏名列时用文件名兜底（"鸣潮_评论导出.xlsx" → 鸣潮）。
        """
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._json({"ok": False, "error": "无效的文件长度"}, 400)
            return
        if length <= 0:
            self._json({"ok": False, "error": "文件为空"}, 400)
            return
        if length > 30 * 1024 * 1024:
            self._json({"ok": False, "error": "文件超过 30MB，请先裁剪或拆分"}, 413)
            return
        # 读取有界请求体后再返回配置错误，避免 Windows 在未读完数据时关闭连接导致 RST。
        raw = self.rfile.read(length)
        params = parse_qs(urlsplit(self.path).query)
        def param(key, default=''):
            return (params.get(key) or [default])[0]
        name = param('name', 'upload.dat')
        preview = param('preview') == '1'
        if not preview and not param('dataset_digest'):
            self._json({"ok": False, "error": "请先预览，再确认写入。"}, 400)
            return
        suffix = pathlib.Path(name).suffix.lower()
        if suffix == ".xls":
            self._json({"ok": False, "error": "不支持旧版 .xls，请另存为 .xlsx 或导出 CSV"}, 400)
            return
        if suffix not in (".xlsx", ".xlsm", ".csv", ".jsonl", ".json"):
            self._json({"ok": False, "error": f"不支持的格式 {suffix or '（无扩展名）'}"}, 400)
            return

        tmpdir = ROOT / "data" / "_uploads"
        tmpdir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=tmpdir, suffix=suffix, delete=False) as tmpfile:
            tmpfile.write(raw)
            tmp = pathlib.Path(tmpfile.name)

        stem = pathlib.Path(name).stem
        game_hint = re.split(r"[_\-\s.]+", stem)[0] or "导入数据"
        try:
            overrides = json.loads(param('mapping', '{}'))
            if not isinstance(overrides, dict):
                raise ValueError('字段映射必须是对象')
            with _IMPORT_LOCK:
                payload = _importer().import_file(
                    tmp, out_path=ROOT / "data" / "reviews.json", merge=True,
                    game_override=param('game', game_hint), split_date=param('split_date'),
                    score_scale=param('score_scale', 'auto'), overrides=overrides,
                    dry_run=preview,
                    expected_digest=None if preview else param('dataset_digest'),
                )
                if payload.get("ok") and not preview:
                    payload["reviews"] = reload_reviews()
        except (ValueError, UnicodeError) as exc:
            self._json({"ok": False, "error": f"导入数据无效：{exc}"}, 400)
            return
        except Exception as exc:
            self._json({"ok": False, "error": f"导入异常：{exc}"}, 500)
            return
        finally:
            tmp.unlink(missing_ok=True)

        self._json(payload, 200 if payload.get("ok") else (409 if payload.get('conflict') else 400))

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api/import":
            self._import_dataset()
            return
        if path != "/api/chat":
            self._json({"error": "not found"}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= 65536:
                self._json({"error": "请求体须为 1–65536 字节"}, 400)
                return
            payload = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, UnicodeError):
            self._json({"error": "invalid json"}, 400)
            return
        if not isinstance(payload, dict) or not isinstance(payload.get('question'), str):
            self._json({"error": "question 必须是字符串"}, 400)
            return
        question = payload['question'].strip()
        if not question:
            self._json({"error": "question 不能为空"}, 400)
            return
        session_id = payload.get("session_id", "default")
        if not isinstance(session_id, str) or len(session_id) > 128:
            self._json({"error": "session_id 必须是最多 128 字符的字符串"}, 400)
            return
        session_id = session_id or 'default'

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        try:
            for event in run(question, session_id):
                chunk = "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
                self.wfile.write(chunk.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return  # 用户提前关页面，正常情况，不用报错
        finally:
            self.close_connection = True


def main() -> None:
    port = int((sys.argv[1] if len(sys.argv) > 1 else 8000))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"玩家评价洞察 Agent 已启动：http://127.0.0.1:{port}  （provider={config.PROVIDER}）")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")


if __name__ == "__main__":
    main()
