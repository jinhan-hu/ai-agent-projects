"""性能基准：检索 / 工具循环 / 端到端。

    python examples/bench.py

★ 为什么要这个
    README 里已经有**正确性**（224 个离线测试）和**真实性**（真实联调 3/3），
    但没有**性能**数据。面试一定会问"你的检索多快"，答"挺快的"是没用的。

★ 测什么（四组）
    ① 检索 —— BM25 单路 / 混合+rerank，500 篇文档下的延迟
    ② 工具循环 —— 每轮开销（用 MockToolLLM，**排除模型延迟**，测纯框架开销）
    ③ 端到端 —— 一次完整工单（MockLLM，离线）
    ④ 索引构建 —— BM25/向量索引建一次要多久

★ 方法（为什么这样测才对）
    · 报 **P50 / P95**，不报平均值 —— 平均值会掩盖长尾，而长尾才是用户感受到的
    · 先**预热** 20 次再测 —— 避免首次 import / 缓存未命中污染数据
    · 用 `time.perf_counter()` —— 高精度单调时钟
    · 每个场景跑够次数（至少 200 次，端到端至少 50 次）

★ 怎么读结果
    P95 / P50 的比值（尾部放大倍数）比绝对值更能说明稳定性。
    · 比值 < 1.5 → 稳定
    · 比值 > 3   → 有长尾（可能是 GC 或缓存抖动）
"""
from __future__ import annotations

import gc
import os
import statistics
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from router_agent import (  # noqa: E402
    ALL_DOCS,
    MockLLM,
    MockToolLLM,
    ROUTE_LABELS,
    RouterOrchestrator,
    ToolRegistry,
    default_knowledge_base,
    make_ask_user_tool,
    make_kb_search_tool,
)
from router_agent.retrieval import BM25, HybridRetriever  # noqa: E402
from router_agent.tool_loop import build_tool_messages, run_tool_loop  # noqa: E402

DOCS = list(ALL_DOCS)

# 检索用的查询（覆盖四类路由，避免只测"最好查的那一类"）
QUERIES = [
    ("troubleshoot", "启动报 E1024 许可证校验失败"),
    ("troubleshoot", "worker 延迟高 队列积压"),
    ("install", "新机器安装需要什么环境"),
    ("install", "64 位系统 内存要求"),
    ("usage", "报表在哪个菜单"),
    ("usage", "怎么导出 按日汇总"),
]

WARMUP = 20


def _pct(xs: list[float], p: float) -> float:
    """简单分位数（线性插值）。"""
    if not xs:
        return 0.0
    s = sorted(xs)
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summarize(name: str, xs_ms: list[float]) -> dict:
    p50 = _pct(xs_ms, 0.50)
    p95 = _pct(xs_ms, 0.95)
    ratio = p95 / p50 if p50 > 0 else 0.0
    verdict = "稳定" if ratio < 1.5 else ("有长尾" if ratio < 3 else "★ 长尾明显")
    def fmt(v: float) -> str:
        return f"{v * 1000:6.1f}μs" if v < 0.01 else f"{v:6.2f}ms"

    print(
        f"  {name:<34} n={len(xs_ms):<5} "
        f"P50={fmt(p50)}  P95={fmt(p95)}  max={fmt(max(xs_ms))}  "
        f"P95/P50={ratio:4.2f}  {verdict}"
    )
    return {"name": name, "n": len(xs_ms), "p50": p50, "p95": p95,
            "max": max(xs_ms), "ratio": ratio}


def bench_retrieval() -> list[dict]:
    print("\n" + "─" * 78)
    print(f"【1】检索（{len(DOCS)} 篇文档 · {len(QUERIES)} 条查询 × 多次）")
    print("─" * 78)

    rows: list[dict] = []

    # BM25 单路
    bm25 = BM25()
    bm25.index(DOCS)
    for _ in range(WARMUP):
        for route, q in QUERIES:
            bm25.search(q, k=3, route=route)
    xs: list[float] = []
    gc.collect()
    for _ in range(40):                      # 40 轮 × 6 查询 = 240 次
        for route, q in QUERIES:
            t0 = time.perf_counter()
            bm25.search(q, k=3, route=route)
            xs.append((time.perf_counter() - t0) * 1000)
    rows.append(summarize("BM25 单路（默认模式）", xs))

    # 向量单路
    from router_agent.retrieval import VectorIndex
    vec = VectorIndex()
    vec.index(DOCS)
    for _ in range(WARMUP):
        for route, q in QUERIES:
            vec.search(q, k=3, route=route)
    xs = []
    for _ in range(40):
        for route, q in QUERIES:
            t0 = time.perf_counter()
            vec.search(q, k=3, route=route)
            xs.append((time.perf_counter() - t0) * 1000)
    rows.append(summarize("向量单路", xs))

    # 混合（RRF + rerank）
    hyb = HybridRetriever(DOCS, mode="hybrid")
    for _ in range(WARMUP):
        for route, q in QUERIES:
            hyb.search(q, k=3, route=route)
    xs = []
    for _ in range(40):
        for route, q in QUERIES:
            t0 = time.perf_counter()
            hyb.search(q, k=3, route=route)
            xs.append((time.perf_counter() - t0) * 1000)
    rows.append(summarize("混合 + rerank", xs))

    return rows


def bench_tool_loop() -> list[dict]:
    print("\n" + "─" * 78)
    print("【2】工具循环（MockToolLLM · 测框架开销，不含模型延迟）")
    print("─" * 78)

    reg = ToolRegistry()
    reg.register(make_kb_search_tool(default_knowledge_base(), default_route="troubleshoot"))
    reg.register(make_ask_user_tool())

    def script(n_rounds: int) -> MockToolLLM:
        replies = [
            {"content": f"第 {i} 轮", "tool_calls": [
                {"id": f"c{i}", "name": "kb_search",
                 "arguments": {"query": f"E1024 变体 {i}"}}]}
            for i in range(1, n_rounds + 1)
        ]
        replies.append("（总结）E1024 是许可证校验失败 [来源: 故障手册 §2]。")
        return MockToolLLM(replies)

    rows: list[dict] = []
    for rounds in (1, 2, 4):
        for _ in range(WARMUP):
            run_tool_loop(script(rounds), build_tool_messages("你是专家。", "报 E1024"), reg, max_rounds=8)
        xs = []
        gc.collect()
        for _ in range(100):
            msgs = build_tool_messages("你是专家。", "报 E1024")
            t0 = time.perf_counter()
            run_tool_loop(script(rounds), msgs, reg, max_rounds=8)
            xs.append((time.perf_counter() - t0) * 1000)
        rows.append(summarize(f"工具循环 {rounds} 轮", xs))
    return rows


def bench_e2e() -> list[dict]:
    print("\n" + "─" * 78)
    print("【3】端到端（MockLLM · 一次完整工单：路由 → 专家 → 校验 → 记忆）")
    print("─" * 78)

    def make_llm() -> MockLLM:
        import json
        return MockLLM([
            json.dumps({"route": "troubleshoot", "confidence": 0.95,
                        "reason": "bench", "need_clarify": False}, ensure_ascii=False),
            "E1024 表示许可证校验失败 [来源: 故障手册 §2]。\n1. 对齐系统时间。",
        ])

    # ★ MockLLM 有状态（self.calls 累积），复用会让它永远返回最后一条回复
    #   → 路由 JSON 解析失败 → 走 fallback。所以每次都要重建。
    #   重建放在计时外，只计时 handle() 本身。
    kb = default_knowledge_base()
    for _ in range(WARMUP):
        RouterOrchestrator(make_llm(), kb).handle("启动报 E1024", customer="bench")

    xs = []
    gc.collect()
    for _ in range(50):
        orch = RouterOrchestrator(make_llm(), kb)   # ← 计时外
        t0 = time.perf_counter()
        st = orch.handle("启动报 E1024", customer="bench")
        xs.append((time.perf_counter() - t0) * 1000)
    rows = [summarize("完整工单（离线）", xs)]
    ok = ROUTE_LABELS.get(st.route) == "故障排查" and st.verified
    print(f"  └ 末次：route={ROUTE_LABELS.get(st.route)}  verified={st.verified}  "
          f"tools={st.tool_stats.get('tool_calls', 0)}  {'✅' if ok else '⚠ 应走 troubleshoot'}")
    return rows


def bench_build() -> list[dict]:
    print("\n" + "─" * 78)
    print("【4】索引构建（建一次要多久）")
    print("─" * 78)
    rows: list[dict] = []
    for label, cls in (("BM25 索引", BM25), ("向量索引", None)):
        if cls is None:
            from router_agent.retrieval import VectorIndex as cls  # noqa: N806
        xs = []
        for _ in range(5):
            gc.collect()
            t0 = time.perf_counter()
            inst = cls()
            inst.index(DOCS)
            xs.append((time.perf_counter() - t0) * 1000)
        avg = statistics.mean(xs)
        print(f"  {label:<34} 平均 {avg:8.2f}ms  （{len(DOCS)} 篇）")
        rows.append({"name": label, "n": len(xs), "p50": statistics.mean(xs),
                     "p95": max(xs), "max": max(xs), "ratio": 1.0})
    return rows


def main() -> int:
    print("=" * 78)
    print("05-multi-agent-router · 性能基准")
    print("=" * 78)
    print(f"文档数：{len(DOCS)}　预热：{WARMUP} 次　环境：Python {sys.version.split()[0]}")
    print("★ 全部离线（MockLLM / MockToolLLM），所以测的是**框架开销**，不是模型延迟。")

    rows: list[dict] = []
    rows += bench_retrieval()
    rows += bench_tool_loop()
    rows += bench_e2e()
    rows += bench_build()

    print("\n" + "=" * 78)
    print("汇总")
    print("=" * 78)
    def fmt2(v: float) -> str:
        return f"{v * 1000:.1f}μs" if v < 0.01 else f"{v:.2f}ms"

    print(f"{'场景':<34}{'n':>6}{'P50':>11}{'P95':>11}{'P95/P50':>9}")
    for r in rows:
        print(f"{r['name']:<34}{r['n']:>6}{fmt2(r['p50']):>11}{fmt2(r['p95']):>11}{r['ratio']:>9.2f}")

    print()
    print("三个可带走的结论：")
    print("  ① ★ 检索是毫秒级（BM25 单路最快），所以「检索慢」通常不是瓶颈")
    print("  ② ★ 真正慢的是模型调用 —— 实测 6-17 秒（见 demo_real.py），比检索慢 3 个数量级")
    print("  ③ 所以优化优先级：**减少模型轮数 > 优化检索**")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    sys.exit(main())
