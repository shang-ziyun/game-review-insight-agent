"""零依赖单元测试：只覆盖"改坏了会立刻出错"的逻辑。

跑法：
    python -m unittest discover -s tests -v
    （或 python -m tests.run）

刻意不引入 pytest：项目本身零第三方依赖，测试也保持零依赖，
换台机器 clone 下来就能跑，这是评委/面试官最容易验证的一件事。
"""
import unittest

from app.memory import SessionMemory, strip_context_hint
from app.retriever import BM25Index, tokenize
from app.tools import TOOLS, calc_build, call_tool, get_index, search_wiki


class TestTokenizer(unittest.TestCase):
    def test_中文按bigram(self):
        self.assertEqual(tokenize("破盾"), ["破盾"])

    def test_英文数字保留整词(self):
        tokens = tokenize("BOSS 3.5 版本")
        self.assertIn("boss", tokens)
        self.assertIn("3", tokens)

    def test_单字不丢(self):
        self.assertIn("盾", tokenize("盾"))


class TestBM25(unittest.TestCase):
    def setUp(self):
        self.docs = [
            {"id": 1, "title": "熔核巨像", "source": "03-BOSS", "text": "熔核巨像一阶段会周期释放导弹雨，注意侧移。"},
            {"id": 2, "title": "熔核巨像", "source": "03-BOSS", "text": "熔核巨像二阶段有两层护盾，普通攻击无效，需要破盾技能。"},
            {"id": 3, "title": "新手开局", "source": "01-新手", "text": "新手开局优先做主线，不要过早抽卡。"},
        ]
        self.index = BM25Index(self.docs)

    def test_命中相关文档(self):
        hits = self.index.search("破盾", top_k=2)
        self.assertTrue(hits)
        self.assertIn("破盾", hits[0]["text"])

    def test_top_k生效(self):
        hits = self.index.search("熔核巨像", top_k=1)
        self.assertEqual(len(hits), 1)

    def test_无匹配返回空(self):
        self.assertEqual(self.index.search("完全不相关的词汇组合xyz", top_k=3), [])

    def test_分数降序(self):
        hits = self.index.search("熔核巨像 护盾", top_k=3)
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
        mem.add("s3", "熔核巨像怎么打", "先破盾")
        enriched = mem.enrich("s3", "它掉什么")
        self.assertIn("上下文提示", enriched)
        self.assertIn("熔核巨像怎么打", enriched)

    def test_完整问题不加提示(self):
        mem = SessionMemory(max_turns=3)
        mem.add("s4", "熔核巨像怎么打", "先破盾")
        q = "新手开局应该优先提升哪个属性比较划算"
        self.assertEqual(mem.enrich("s4", q), q)

    def test_提示可被剥离(self):
        text = "它掉什么\n（上下文提示：上一轮用户问的是「X」）"
        self.assertEqual(strip_context_hint(text), "它掉什么")


class TestTools(unittest.TestCase):
    def test_期望伤害公式(self):
        out = calc_build(atk=3000, crit_rate=0.45, crit_dmg=1.5)
        # 3000 * (1 + 0.45*1.5) = 5025
        self.assertIn("5025", out)

    def test_暴击率上限被夹紧(self):
        out = calc_build(atk=1000, crit_rate=3, crit_dmg=1.0)
        self.assertIn("100%", out)

    def test_低暴击率给出堆暴击建议(self):
        self.assertIn("优先堆暴击率", calc_build(atk=1000, crit_rate=0.2, crit_dmg=2.0))

    def test_增伤参与计算(self):
        out = calc_build(atk=1000, crit_rate=0.5, crit_dmg=1.0, dmg_bonus=0.2)
        # 1000 * 1.2 * 1.5 = 1800
        self.assertIn("1800", out)

    def test_检索结果带来源标记(self):
        out = search_wiki("熔核巨像 护盾", top_k=2)
        self.assertIn("【", out)

    def test_未知工具不抛异常(self):
        self.assertIn("未知工具", call_tool("not_a_tool", {}))

    def test_知识库已加载(self):
        self.assertGreater(len(get_index().docs), 5)

    def test_三个工具都在registry(self):
        names = {t["function"]["name"] for t in TOOLS}
        self.assertEqual(names, {"search_wiki", "get_game_rank", "calc_build"})


class TestAgentLoop(unittest.TestCase):
    def test_攻略问题会先检索再回答(self):
        from app.agent import run

        events = list(run("熔核巨像二阶段怎么打", session_id="t-wiki"))
        kinds = [e["type"] for e in events]
        self.assertEqual(kinds[0], "start")
        self.assertIn("tool_call", kinds)
        self.assertEqual(kinds[-1], "final")

        call = next(e for e in events if e["type"] == "tool_call")
        self.assertEqual(call["name"], "search_wiki")
        final = events[-1]
        self.assertTrue(final["content"])

    def test_数值问题走计算工具(self):
        from app.agent import run

        events = list(run("攻击3000 暴击率45% 暴击伤害150%，期望伤害多少", session_id="t-calc"))
        names = [e["name"] for e in events if e["type"] == "tool_call"]
        self.assertIn("calc_build", names)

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

        list(run("熔核巨像怎么打", session_id="t-mem"))
        self.assertGreaterEqual(memory.stats("t-mem")["turns"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
