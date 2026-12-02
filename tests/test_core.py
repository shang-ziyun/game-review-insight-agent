"""零依赖单元测试：只覆盖"改坏了会立刻出错"的逻辑。

跑法：
    python -m unittest discover -s tests -v
    （或 python -m tests）

刻意不引入 pytest：项目本身零第三方依赖，测试也保持零依赖，
换台机器 clone 下来就能跑，这是面试官最容易验证的一件事。
"""
import unittest

from app import config
from app.memory import SessionMemory, strip_context_hint
from app.retriever import BM25Index, tokenize
from app.tools import (
    TOOLS,
    all_reviews,
    analyze_aspects,
    call_tool,
    compare_versions,
    games,
    search_reviews,
)


def setUpModule():
    """单元测试必须与本地 .env 解耦。

    开发机上 .env 可能已经指向真实模型，那时候再跑测试会联网、变慢、结果不稳定，
    还会把"mock 的固定措辞"断言打挂。这里强制切回 mock，保证测试可复现。
    """
    config.PROVIDER = "mock"


class TestTokenizer(unittest.TestCase):
    def test_中文按bigram(self):
        self.assertEqual(tokenize("掉帧"), ["掉帧"])

    def test_英文数字保留整词(self):
        tokens = tokenize("v1.3 版本 BUG")
        self.assertIn("bug", tokens)
        self.assertIn("3", tokens)

    def test_单字不丢(self):
        self.assertIn("帧", tokenize("帧"))


class TestBM25(unittest.TestCase):
    def setUp(self):
        self.docs = [
            {"id": 1, "title": "归墟 v1.3", "text": "新地图一进去就掉帧，845 的机器也扛不住。"},
            {"id": 2, "title": "归墟 v1.3", "text": "闪退三次了，每次都是进副本的时候。"},
            {"id": 3, "title": "星海清扫队 v2.1", "text": "新战令塞了一堆没用的材料还卖 68。"},
        ]
        self.index = BM25Index(self.docs)

    def test_命中相关文档(self):
        hits = self.index.search("掉帧", top_k=2)
        self.assertTrue(hits)
        self.assertIn("掉帧", hits[0]["text"])

    def test_top_k生效(self):
        hits = self.index.search("掉帧", top_k=1)
        self.assertEqual(len(hits), 1)

    def test_无匹配返回空(self):
        self.assertEqual(self.index.search("完全不相关的词汇组合xyz", top_k=3), [])

    def test_分数降序(self):
        hits = self.index.search("闪退 掉帧", top_k=3)
        scores = [h["score"] for h in hits]
        self.assertEqual(scores, sorted(scores, reverse=True))


class TestMemory(unittest.TestCase):
    def test_历史按轮次返回(self):
        mem = SessionMemory(max_turns=2)
        mem.add("s1", "问题一", "答案一")
        mem.add("s1", "问题二", "答案二")
        msgs = mem.history_messages("s1")
        self.assertEqual(len(msgs), 4)
        self.assertEqual([m["role"] for m in msgs], ["user", "assistant", "user", "assistant"])

    def test_超出窗口时截断并计数(self):
        mem = SessionMemory(max_turns=2)
        for i in range(5):
            mem.add("s2", f"问题{i}", f"答案{i}")
        stats = mem.stats("s2")
        self.assertEqual(stats["turns"], 2)
        self.assertEqual(stats["truncated"], 3)

    def test_指代问题补上下文(self):
        mem = SessionMemory(max_turns=3)
        mem.add("s3", "归墟 1.3 为什么差评多", "性能和数值")
        enriched = mem.enrich("s3", "它最近怎么样")
        self.assertIn("上下文提示", enriched)
        self.assertIn("归墟 1.3 为什么差评多", enriched)

    def test_完整问题不加提示(self):
        mem = SessionMemory(max_turns=3)
        mem.add("s4", "归墟 1.3 为什么差评多", "性能和数值")
        q = "星海清扫队 2.1 的付费问题有多严重"
        self.assertEqual(mem.enrich("s4", q), q)

    def test_提示可被剥离(self):
        text = "它呢\n（上下文提示：上一轮用户问的是「X」）"
        self.assertEqual(strip_context_hint(text), "它呢")


class TestTools(unittest.TestCase):
    def test_评论数据集已加载(self):
        self.assertGreaterEqual(len(all_reviews()), 300)

    def test_三款游戏都在(self):
        self.assertEqual(set(games()), {"归墟", "星海清扫队", "长夜将至"})

    def test_检索结果带版本评分与日期(self):
        out = search_reviews("掉帧", "归墟", "1.3", 3)
        self.assertIn("[", out)
        self.assertIn("v1.3", out)
        self.assertIn("分", out)

    def test_归因指出性能问题(self):
        out = analyze_aspects("归墟", "1.3")
        self.assertIn("性能", out)
        self.assertIn("问题归因", out)

    def test_归因回带高赞原话(self):
        self.assertIn("高赞差评", analyze_aspects("星海清扫队", "2.1"))

    def test_版本对比显示差评率变化(self):
        out = compare_versions("归墟")
        self.assertIn("差评率", out)
        self.assertIn("35%", out)

    def test_修复版本显示好转(self):
        self.assertIn("7.58", compare_versions("长夜将至"))

    def test_未知游戏给出可用清单(self):
        self.assertIn("没有找到", analyze_aspects("不存在的游戏"))

    def test_未知工具不抛异常(self):
        self.assertIn("未知工具", call_tool("not_a_tool", {}))

    def test_三个工具都在registry(self):
        names = {t["function"]["name"] for t in TOOLS}
        self.assertEqual(names, {"search_reviews", "analyze_aspects", "compare_versions"})


class TestAgentLoop(unittest.TestCase):
    def test_归因问题先调归因工具(self):
        from app.agent import run

        events = list(run("归墟 1.3 为什么差评这么多", session_id="t-aspect"))
        kinds = [e["type"] for e in events]
        self.assertEqual(kinds[0], "start")
        self.assertIn("tool_call", kinds)
        self.assertEqual(kinds[-1], "final")

        call = next(e for e in events if e["type"] == "tool_call")
        self.assertEqual(call["name"], "analyze_aspects")
        self.assertTrue(events[-1]["content"])

    def test_对比问题走对比工具(self):
        from app.agent import run

        events = list(run("归墟 1.2 和 1.3 比，口碑变差了吗", session_id="t-cmp"))
        names = [e["name"] for e in events if e["type"] == "tool_call"]
        self.assertIn("compare_versions", names)

    def test_能力问句不调任何工具(self):
        from app.agent import run

        events = list(run("你能做什么", session_id="t-ability"))
        self.assertEqual([e for e in events if e["type"] == "tool_call"], [])
        self.assertIn("search_reviews", events[-1]["content"])

    def test_未提游戏时反问而不是乱调工具(self):
        from app.agent import run

        events = list(run("最近口碑怎么样", session_id="t-nogame"))
        self.assertEqual([e for e in events if e["type"] == "tool_call"], [])
        self.assertIn("归墟", events[-1]["content"])

    def test_问了库外游戏时说清边界而不是反问(self):
        """用户报了「原神」但库里没有——该说"我没有它的数据"，
        而不是反问"你问的是哪款游戏"（那是在审问用户）。"""
        from app.agent import run

        events = list(run("原神为什么差评那么多", session_id="t-outside"))
        self.assertEqual([e for e in events if e["type"] == "tool_call"], [])
        answer = events[-1]["content"]
        self.assertIn("原神", answer)          # 认得出用户问的是哪款
        self.assertIn("没有", answer)          # 明确说缺数据
        self.assertNotIn("你问的是哪款游戏", answer)

    def test_库内游戏不会被误判成库外(self):
        from app.llm import MockLLM

        for q in ("归墟为什么差评这么多", "星海清扫队最近更新怎么样"):
            self.assertEqual(MockLLM._unknown_game(q), "", q)
        self.assertEqual(MockLLM._unknown_game("为什么差评这么多"), "")
        self.assertEqual(MockLLM._unknown_game("这个游戏为什么差评多"), "")

    def test_模型异常时给出error事件而不是崩溃(self):
        from app.agent import run

        class BrokenLLM:
            name = "broken"

            def chat(self, messages, tools=None):
                raise RuntimeError("模拟模型超时")

        events = list(run("随便问点什么", session_id="t-broken", llm=BrokenLLM()))
        self.assertEqual(events[-1]["type"], "error")
        self.assertIn("模型调用失败", events[-1]["message"])

    def test_多轮记忆被带入下一轮(self):
        from app.agent import memory, run

        list(run("归墟 1.3 为什么差评多", session_id="t-mem"))
        self.assertGreaterEqual(memory.stats("t-mem")["turns"], 1)


class TestDatasetImport(unittest.TestCase):
    """导入器是"外部数据进系统"的唯一入口，改坏了整个演示就断了。"""

    @classmethod
    def setUpClass(cls):
        import importlib.util
        import pathlib

        path = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "import_reviews.py"
        spec = importlib.util.spec_from_file_location("import_reviews_under_test", path)
        cls.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.mod)

    def _write(self, tmpdir, name, text):
        import pathlib

        f = pathlib.Path(tmpdir) / name
        f.write_text(text, encoding="utf-8")
        return f

    def test_中文表头能识别并归一化到10分制(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            src = self._write(d, "a.csv",
                              "游戏名称,评分,评论内容,点赞数,发布时间,版本号\n"
                              "鸣潮,2,更新后发烫掉帧,156,2026-11-12,3.2\n"
                              "鸣潮,5,剧情还行,12,2026-10-02,3.1\n")
            out = __import__("pathlib").Path(d) / "out.json"
            r = self.mod.import_file(src, out_path=out, merge=False)
            self.assertTrue(r["ok"])
            self.assertEqual(r["written"], 2)
            self.assertEqual(r["scale"], "5")            # 最大 5 分 → 判成 5 星制
            self.assertEqual(r["games"]["鸣潮"], ["3.1", "3.2"])
            import json as _json

            rows = _json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual([x["score"] for x in rows], [4.0, 10.0])  # 已 ×2 折到 10 分制

    def test_合并保留其他游戏且替换同名游戏(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            import pathlib

            out = pathlib.Path(d) / "out.json"
            out.write_text(json.dumps([
                {"id": "r1", "game": "归墟", "version": "1.3", "user": "u1",
                 "score": 3.0, "likes": 1, "date": "2026-09-01", "text": "旧数据"},
                {"id": "r2", "game": "鸣潮", "version": "3.1", "user": "u2",
                 "score": 9.0, "likes": 1, "date": "2026-10-01", "text": "要被替换"},
            ], ensure_ascii=False), encoding="utf-8")
            src = self._write(d, "b.csv",
                              "游戏名称,评分,评论内容,点赞数,发布时间,版本号\n"
                              "鸣潮,2,新数据进来了,9,2026-11-12,3.2\n")
            r = self.mod.import_file(src, out_path=out, merge=True)
            self.assertTrue(r["ok"])
            self.assertEqual(r["written"], 1)
            self.assertEqual(r["kept"], 1)               # 只留下归墟那条
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(len(data), 2)
            self.assertEqual({x["game"] for x in data}, {"归墟", "鸣潮"})
            self.assertNotIn("要被替换", {x["text"] for x in data})

    def test_缺正文的行会被丢弃(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            import pathlib

            src = self._write(d, "c.csv",
                              "游戏名称,评分,评论内容,发布时间\n"
                              "鸣潮,2,,2026-11-12\n"
                              "鸣潮,3,有内容,2026-11-13\n")
            out = pathlib.Path(d) / "out.json"
            r = self.mod.import_file(src, out_path=out, merge=False)
            self.assertEqual(r["written"], 1)
            self.assertEqual(r["dropped"].get("无正文"), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
