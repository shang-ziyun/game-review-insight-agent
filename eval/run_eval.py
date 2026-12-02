"""离线评测：把"感觉还行"变成可复现的数字。

跑法（在项目根目录）：
    python eval/run_eval.py

产出：
    eval/report.<provider>.md / .json —— 保留历史基线，记录当前判据与明细。

三个指标各自对应一类失败：
    * 工具命中率低  → 决策层问题（该调没调、调错工具）
    * 关键词命中低  → 生成层问题（检索到了但没答到点上）
    * 平均步数偏高  → 编排问题（绕路、重复调用）
"""
import json
import argparse
import pathlib
import statistics
import sys
import time
import uuid
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402
from app.agent import run  # noqa: E402
from app.tools import all_reviews  # noqa: E402


def check_answer(case, final):
    """每组事实均须出现，组内允许同义表达；不把该指标宣称为语义准确率。"""
    groups = case.get('expect_keyword_groups', [[k] for k in case.get('expect_keywords', [])])
    hits = sum(any(k in final for k in group) for group in groups)
    ids = re.findall(r'\[ID:([^｜\]\s]+)', final)
    known = {str(r['id']) for r in all_reviews()}
    evidence_ok = all(rid in known for rid in ids)
    if case.get('require_evidence'):
        evidence_ok = evidence_ok and bool(ids)
    forbidden = any(k in final for k in case.get('forbid_keywords', []))
    return hits, len(groups), evidence_ok, not forbidden


def load_cases() -> list[dict]:
    path = pathlib.Path(__file__).resolve().parent / "questions.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_case(case: dict) -> dict:
    started = time.perf_counter()
    tools, final, error, calls = [], "", "", []
    for event in run(case["q"], session_id=f"eval-{case['id']}-{uuid.uuid4().hex}"):
        if event["type"] == "tool_call":
            tools.append(event["name"])
            calls.append({'name': event['name'], 'args': event['args']})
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
    keyword_hit, keyword_total, evidence_ok, boundary_ok = check_answer(case, final)
    args_ok = all(any(c['name'] == expected['name'] and
                     all(c['args'].get(k) == v for k, v in expected['args'].items())
                     for c in calls) for expected in case.get('expect_calls', []))
    return {
        "id": case["id"],
        "q": case["q"],
        "expect_tools": sorted(expect),
        "got_tools": tools,
        "tool_ok": tool_ok,
        "tool_covered": tool_covered,
        "keywords_total": keyword_total,
        "keyword_hit": keyword_hit,
        "keyword_ok": keyword_hit == keyword_total and bool(final),
        "args_ok": args_ok,
        "evidence_ok": evidence_ok,
        "boundary_ok": boundary_ok,
        "extra_calls": sum(t not in expect for t in tools),
        "repeated_calls": len(calls) - len({json.dumps(c, sort_keys=True, ensure_ascii=False) for c in calls}),
        "steps": len(tools),
        "ms": round(elapsed, 1),
        "error": error,
        "final": final,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description='离线行为与事实核对评测（不等同语义准确率）')
    parser.add_argument('--provider', choices=['mock', 'openai'])
    parser.add_argument('--out', type=pathlib.Path, help='报告路径；默认按 provider 区分，保留旧基线')
    args = parser.parse_args()
    if args.provider:
        config.PROVIDER = args.provider
    cases = load_cases()
    results = [run_case(c) for c in cases]

    n = len(results)
    tool_rate = sum(r["tool_ok"] for r in results) / n
    cover_rate = sum(r["tool_covered"] for r in results) / n
    kw_rate = sum(r["keyword_ok"] for r in results) / n
    avg_steps = statistics.mean(r["steps"] for r in results)
    p50 = statistics.median(r["ms"] for r in results)
    errs = [r for r in results if r["error"]]
    argument_results = [r for c, r in zip(cases, results) if c.get('expect_calls')]
    argument_label = (f"{sum(r['args_ok'] for r in argument_results)/len(argument_results):.1%} "
                      f"（{len(argument_results)} 条）") if argument_results else '无参数断言'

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
        f"| 事实组全部命中率 | {kw_rate:.1%} | 每组均命中，组内允许指定同义词；非语义准确率 |",
        f"| 参数核对通过率 | {argument_label} | 仅统计含 expect_calls 的用例 |",
        f"| 引用 ID 检查通过率 | {sum(r['evidence_ok'] for r in results)/n:.1%} | 检查 ID 存在；指定 require_evidence 时必须有引用，不验证整句忠实度 |",
        f"| 额外工具调用次数 | {sum(r['extra_calls'] for r in results)} | 调用了期望集合之外的工具，不直接视作错误 |",
        f"| 完全重复调用次数 | {sum(r['repeated_calls'] for r in results)} | 同工具且参数完全一致 |",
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

    failures = [r for r in results if not all(r[k] for k in ('tool_covered', 'keyword_ok', 'args_ok', 'evidence_ok', 'boundary_ok')) or r['error']]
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
        for key in ('args_ok', 'evidence_ok', 'boundary_ok'):
            if not r[key]:
                lines.append(f"  - {key} 未通过")

    out = args.out or pathlib.Path(__file__).resolve().parent / f"report.{config.PROVIDER}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out.with_suffix('.json').write_text(
        json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print("\n".join(lines[:12]))
    print(f"\n报告已写入 {out}")
    print(f"通过 {n-len(failures)}/{n}；mock 仅验证工程链路，不代表真实模型能力。")
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
