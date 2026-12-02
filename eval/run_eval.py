"""离线评测：把"感觉还行"变成可复现的数字。

跑法（在项目根目录）：
    python eval/run_eval.py

产出：
    eval/report.md    —— 指标汇总 + 每条用例的明细（可直接贴进 README 或简历附件）

三个指标各自对应一类失败：
    * 工具命中率低  → 决策层问题（该调没调、调错工具）
    * 关键词命中低  → 生成层问题（检索到了但没答到点上）
    * 平均步数偏高  → 编排问题（绕路、重复调用）
"""
import json
import pathlib
import statistics
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402
from app.agent import run  # noqa: E402


def load_cases() -> list[dict]:
    path = pathlib.Path(__file__).resolve().parent / "questions.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_case(case: dict) -> dict:
    started = time.perf_counter()
    tools, final, error = [], "", ""
    for event in run(case["q"], session_id=f"eval-{case['id']}"):
        if event["type"] == "tool_call":
            tools.append(event["name"])
        elif event["type"] == "final":
            final = event["content"]
        elif event["type"] == "error":
            error = event["message"]
    elapsed = (time.perf_counter() - started) * 1000

    expect = set(case["expect_tools"])
    # 严格一致：调用集合与期望完全相同（mock 时代的标准，适合规则实现）
    tool_ok = expect == set(tools)
    # 覆盖率：期望的工具全被调用即算达成（真实模型会多查一步，属合理冗余）
    tool_covered = expect.issubset(set(tools))
    keyword_hit = [k for k in case["expect_keywords"] if k in final]
    return {
        "id": case["id"],
        "q": case["q"],
        "expect_tools": sorted(expect),
        "got_tools": tools,
        "tool_ok": tool_ok,
        "tool_covered": tool_covered,
        "keywords_total": len(case["expect_keywords"]),
        "keyword_hit": len(keyword_hit),
        "keyword_ok": bool(keyword_hit),
        "steps": len(tools),
        "ms": round(elapsed, 1),
        "error": error,
        "final": final,
    }


def main() -> None:
    cases = load_cases()
    results = [run_case(c) for c in cases]

    n = len(results)
    tool_rate = sum(r["tool_ok"] for r in results) / n
    cover_rate = sum(r["tool_covered"] for r in results) / n
    kw_rate = sum(r["keyword_ok"] for r in results) / n
    avg_steps = statistics.mean(r["steps"] for r in results)
    p50 = statistics.median(r["ms"] for r in results)
    errs = [r for r in results if r["error"]]

    lines = [
        "# 评测报告",
        "",
        f"- 运行时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 模型：`{config.MODEL if config.PROVIDER != 'mock' else 'mock(规则模拟)'}`（provider={config.PROVIDER}）",
        f"- 用例数：{n}",
        "",
        "## 指标",
        "",
        "| 指标 | 数值 | 说明 |",
        "| --- | --- | --- |",
        f"| 工具选择准确率 | {tool_rate:.1%} | 期望的工具集合与实际调用集合完全一致 |",
        f"| 工具覆盖率 | {cover_rate:.1%} | 期望的工具是否都被调用（允许多调，防漏调） |",
        f"| 关键词命中率 | {kw_rate:.1%} | 答案中至少命中一个关键事实 |",
        f"| 平均工具调用次数 | {avg_steps:.2f} | 越高说明越绕路 |",
        f"| 响应延迟 p50 | {p50:.0f} ms | 端到端，含工具执行 |",
        f"| 报错用例 | {len(errs)} | — |",
        "",
        "## 明细",
        "",
        "| # | 问题 | 期望工具 | 实际工具 | 严格✓ | 覆盖✓ | 关键词 | 步数 | ms |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| {r['id']} | {r['q']} | {','.join(r['expect_tools'])} | {','.join(r['got_tools']) or '—'} | "
            f"{'✓' if r['tool_ok'] else '✗'} | {'✓' if r['tool_covered'] else '✗'} | "
            f"{r['keyword_hit']}/{r['keywords_total']} | {r['steps']} | {r['ms']:.0f} |"
        )

    failures = [r for r in results if not r["tool_covered"] or not r["keyword_ok"] or r["error"]]
    lines += ["", "## 未通过用例（下一次迭代的输入）", ""]
    if not failures:
        lines.append("全部通过。")
    for r in failures:
        lines.append(f"- **{r['id']}** {r['q']}")
        if r["error"]:
            lines.append(f"  - 报错：{r['error']}")
        if not r["tool_covered"]:
            missed = sorted(set(r["expect_tools"]) - set(r["got_tools"]))
            lines.append(f"  - 漏调工具：{missed}（实际 {r['got_tools']}）")
        if not r["keyword_ok"]:
            lines.append(f"  - 答案未命中关键事实：{r['final'][:120]}")

    out = pathlib.Path(__file__).resolve().parent / "report.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (pathlib.Path(__file__).resolve().parent / "results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print("\n".join(lines[:12]))
    print(f"\n报告已写入 {out}")


if __name__ == "__main__":
    main()
