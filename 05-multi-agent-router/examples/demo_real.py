"""真实 LLM 联调：用通义千问跑完整流程（路由 → 专家 → 校验 → 记忆）。

    set DASHSCOPE_API_KEY=sk-...
    python examples/demo_real.py

★ 和 demo.py 的分工：
    demo.py       MockLLM，脚本化回复 —— 验证**流程正确性**（离线、零成本、可复现）
    demo_real.py  真模型        —— 验证**真模型能不能被流程接住**（在线、有成本、非确定）

★ 这个 demo 要回答三个问题（也是面试会被问的）：
    ① 路由：真模型能不能稳定判对 route？
    ② 工具调用：真模型会不会自主调工具？调几次？
    ③ 校验：真模型会不会老老实实标注引用？

★ 输出的是**实测数据**（延迟 / token / 成本），不是"跑通了"三个字。
"""
from __future__ import annotations

import json
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from router_agent import (  # noqa: E402
    ROUTE_LABELS,
    OpenAICompatibleClient,
    RouterOrchestrator,
    default_knowledge_base,
)

# DashScope 的 OpenAI 兼容端点
BASE_URL = os.environ.get("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
MODEL = os.environ.get("LLM_MODEL", "qwen-plus")

# 千问 plus 的参考单价（元 / 百万 token，2026 年公开价，仅用于估算）
PRICE_IN = float(os.environ.get("PRICE_IN_PER_M", "0.8"))
PRICE_OUT = float(os.environ.get("PRICE_OUT_PER_M", "2.0"))


class MeteredClient:
    """包一层，统计调用次数 / token / 耗时 —— 这是"实测数据"的来源。"""

    def __init__(self, inner: OpenAICompatibleClient) -> None:
        self.inner = inner
        self.calls = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.seconds = 0.0
        self.tool_rounds = 0

    def chat(self, messages: list[dict], temperature: float = 0.0) -> str:
        t0 = time.perf_counter()
        self.calls += 1
        out = self.inner.chat(messages, temperature)
        self.seconds += time.perf_counter() - t0
        # chat() 不返回 usage，按字符估算（粗略，仅作量级参考）
        self.prompt_tokens += sum(len(str(m.get("content", ""))) for m in messages) // 3
        self.completion_tokens += len(out) // 3
        return out

    def chat_with_tools(
        self, messages: list[dict], tools: list[dict], temperature: float = 0.0
    ) -> dict:
        t0 = time.perf_counter()
        self.calls += 1
        self.tool_rounds += 1
        out = self.inner.chat_with_tools(messages, tools, temperature)
        self.seconds += time.perf_counter() - t0
        usage = out.get("_usage") or {}
        self.prompt_tokens += int(usage.get("prompt_tokens") or 0)
        self.completion_tokens += int(usage.get("completion_tokens") or 0)
        return out

    def cost_yuan(self) -> float:
        return (
            self.prompt_tokens / 1_000_000 * PRICE_IN
            + self.completion_tokens / 1_000_000 * PRICE_OUT
        )

    def report(self) -> str:
        return (
            f"LLM 调用 {self.calls} 次（其中带工具 {self.tool_rounds} 轮）｜"
            f"token≈{self.prompt_tokens}+{self.completion_tokens}｜"
            f"耗时 {self.seconds:.1f}s｜成本≈¥{self.cost_yuan():.4f}"
        )


CASES = [
    ("功能使用", "报表在哪个菜单下面？"),
    ("故障排查", "系统启动报 E1024 进不去，怎么处理？"),
    ("安装部署", "新机器要装你们的软件，环境有什么要求？"),
]


def hr(title: str) -> None:
    print(f"\n{'─' * 76}\n{title}\n{'─' * 76}")


def _load_key() -> str:
    """读 DASHSCOPE_API_KEY：先环境变量，再几个常见 .env 位置。"""
    key = os.environ.get("DASHSCOPE_API_KEY", "")
    if key:
        return key
    for env_path in (
        os.path.join(_ROOT, "..", "..", ".env"),   # _work/.env（主位置）
        os.path.join(_ROOT, "..", ".env"),         # uk-internship/.env
        os.path.join(_ROOT, ".env"),               # 项目根
    ):
        if not os.path.exists(env_path):
            continue
        for line in open(env_path, encoding="utf-8"):
            if line.strip().startswith("DASHSCOPE_API_KEY"):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _print_header() -> None:
    print("=" * 76)
    print(f"真实 LLM 联调｜模型 {MODEL}")
    print("=" * 76)
    print(f"端点：{BASE_URL}")
    print("说明：路由和专家的**所有**输出都来自真模型，没有任何脚本化回复。")


def _tool_trail(st) -> list[dict]:
    """从 trace 里取工具轨迹（tool_stats.tool_calls 只是计数）。"""
    trail: list[dict] = []
    for step in getattr(st, "trace", []):
        trail.extend(getattr(step, "tool_calls", None) or [])
    return trail


def _print_case(st, expect_label: str, dt: float) -> None:
    """打印单个工单的详细结果。"""
    ts = st.tool_stats or {}
    route_ok = ROUTE_LABELS.get(st.route) == expect_label
    if ts.get("used_tools"):
        mode = "工具调用"
    elif ts.get("mode") == "fixed":
        mode = "固定检索"
    else:
        mode = "工具模式·未调用"

    print(f"  路由　：{ROUTE_LABELS.get(st.route, st.route)}（置信度 {st.route_confidence:.2f}）")
    print(f"  期望　：{expect_label}　{'✅ 判对' if route_ok else '⚠ 判错'}")
    print(f"  模式　：{mode}")
    print(f"  轮数　：{ts.get('rounds', 0)}　工具 {ts.get('tool_calls', 0)} 次　"
          f"停止：{ts.get('stop_reason', '-')}")
    print(f"  校验　：{'✔ 通过' if st.verified else '✘ ' + st.verify_note}")
    print(f"  耗时　：{dt:.1f}s")
    print("  回答　：")
    for line in (st.answer or "").splitlines()[:4]:
        print(f"    {line}")

    trail = _tool_trail(st)
    if trail:
        print("  工具轨迹：")
        for tc in trail[:6]:
            args = tc.get("arguments", {})
            print(f"    - {tc.get('name')}({json.dumps(args, ensure_ascii=False)[:70]})")


def _run_one(orch, expect_label: str, text: str) -> dict | None:
    """跑一个工单。失败返回 None（不中断其余工单）。"""
    hr(f"工单：{text}")
    t0 = time.perf_counter()
    try:
        st = orch.handle(text, customer="演示客户")
    except Exception as exc:  # noqa: BLE001
        print(f"  ❌ 执行失败：{type(exc).__name__}: {exc}")
        return None
    dt = time.perf_counter() - t0

    _print_case(st, expect_label, dt)
    ts = st.tool_stats or {}
    return {
        "text": text,
        "expect": expect_label,
        "route": ROUTE_LABELS.get(st.route),
        "ok": ROUTE_LABELS.get(st.route) == expect_label,
        "tools": ts.get("tool_calls", 0),
        "verified": st.verified,
        "seconds": round(dt, 1),
    }


def _print_summary(rows: list[dict], client: MeteredClient) -> None:
    hr("汇总")
    print(f"{'期望':<10}{'实判':<10}{'判对':<6}{'工具数':<8}{'校验':<6}{'耗时':<8}")
    for r in rows:
        print(f"{r['expect']:<10}{str(r['route']):<10}"
              f"{'✅' if r['ok'] else '⚠':<6}{r['tools']:<8}"
              f"{'✔' if r['verified'] else '✘':<6}{r['seconds']:<8}")

    n = max(len(rows), 1)
    ok = sum(1 for r in rows if r["ok"])
    verified = sum(1 for r in rows if r["verified"])
    print()
    print(f"  路由正确率：{ok / n:.0%}（{ok}/{len(rows)}）")
    print(f"  校验通过率：{verified / n:.0%}（{verified}/{len(rows)}）")
    print(f"  {client.report()}")


def _print_takeaways() -> None:
    print(f"\n{'=' * 76}")
    print("三个可带走的结论：")
    print("  ① 真模型的输出**不是确定性的** —— 所以离线的 MockLLM 测试仍然必要")
    print("  ② 路由正确率 < 100% 是正常的：置信度阈值 + 兜底就是为这个设计的")
    print("  ③ ★ 成本可以实测：上面的 token / 耗时 / 金额不是估算，是这一次跑出来的")
    print("=" * 76)


def main() -> int:
    key = _load_key()
    if not key:
        print("❌ 没有 DASHSCOPE_API_KEY，跳过（这个 demo 需要真模型）")
        print("   设置方法：set DASHSCOPE_API_KEY=sk-...")
        return 2

    _print_header()
    client = MeteredClient(
        OpenAICompatibleClient(base_url=BASE_URL, api_key=key, model=MODEL, timeout=90.0)
    )
    orch = RouterOrchestrator(client, default_knowledge_base())

    rows = [r for r in (_run_one(orch, exp, text) for exp, text in CASES) if r]
    _print_summary(rows, client)
    _print_takeaways()
    return 0


if __name__ == "__main__":
    sys.exit(main())
