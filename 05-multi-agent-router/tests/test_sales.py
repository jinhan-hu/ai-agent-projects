"""tests/test_sales.py —— 智能销售场景（售前 / 售中 / 售后）离线测试。

用 RuleLLM（离线关键词路由）跑 SalesOrchestrator：不花一分钱、不需要 API Key。
验的是销售场景的「场景数据 + 路由 + 专家 + 校验 + 记忆」是否接对。
"""
from __future__ import annotations

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from router_agent.experts import ExpertBase, _extract_citations  # noqa: E402
from router_agent.memory import Memory  # noqa: E402
from router_agent.sales import (  # noqa: E402
    SALES_DOCS,
    SALES_EXPERTS,
    SALES_ROUTE_LABELS,
    SALES_ROUTES,
    SALES_SYSTEM,
    SalesOrchestrator,
    default_sales_kb,
)
from webapp.rule_llm import RuleLLM  # noqa: E402

PASS = 0
FAIL = 0
FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        FAILED.append(name)
        print(f"  FAIL {name}  {detail}")


class LowConfLLM:
    """永远返回低置信度 → 应触发「低于阈值转兜底」。"""

    def chat(self, messages, temperature=0.0):
        return json.dumps(
            {"route": "presale", "confidence": 0.3, "reason": "拿不准", "need_clarify": False},
            ensure_ascii=False,
        )


def main() -> int:
    print("=" * 60)
    print("智能销售场景（售前 / 售中 / 售后）· 离线测试")
    print("=" * 60)

    # ── 1. 场景定义 ──
    print("\n[1] 场景定义")
    check("4 个路由 = 售前/售中/售后/兜底", SALES_ROUTES == ("presale", "insale", "aftersale", "fallback"))
    check("4 个中文标签", len(SALES_ROUTE_LABELS) == 4 and SALES_ROUTE_LABELS["presale"] == "售前咨询")
    check("路由 prompt 含「总指挥官」", "总指挥官" in SALES_SYSTEM and "售前" in SALES_SYSTEM)
    check("4 个销售专家", set(SALES_EXPERTS) == set(SALES_ROUTES))
    check("专家都是 ExpertBase 子类", all(issubclass(c, ExpertBase) for c in SALES_EXPERTS.values()))
    check("专家 config.route 对齐", all(c.config.route == k for k, c in SALES_EXPERTS.items()))

    # ── 2. 知识库 ──
    print("\n[2] 销售知识库（虚构「云客通」）")
    kb = default_sales_kb()
    check("24 篇文档", len(SALES_DOCS) == 24, str(len(SALES_DOCS)))
    counts = {r: sum(1 for d in SALES_DOCS if d.route == r) for r in ("presale", "insale", "aftersale")}
    check("每条业务线 8 篇", counts == {"presale": 8, "insale": 8, "aftersale": 8}, str(counts))
    check("文档都有 source / title / text",
          all(d.source and d.title and len(d.text) > 20 for d in SALES_DOCS))
    hits = kb.search("套餐 价格 多少钱", k=3, route="presale")
    check("presale 检索命中且不跨类", bool(hits) and all(d.route == "presale" for d, _ in hits))
    hits = kb.search("故障 SLA 响应", k=3, route="aftersale")
    check("aftersale 检索命中", bool(hits) and all(d.route == "aftersale" for d, _ in hits))
    hits = kb.search("合同 付款 发票", k=3, route="insale")
    check("insale 检索命中", bool(hits) and all(d.route == "insale" for d, _ in hits))

    # ── 3. 路由（RuleLLM 离线）──
    print("\n[3] 路由 4 类")
    orch = SalesOrchestrator(RuleLLM(), kb, memory=Memory())
    cases = [
        ("你们的套餐怎么收费？", "presale", "售前咨询"),
        ("客户嫌报价太高，能打几折？", "insale", "售中推进"),
        ("合同签了之后多久能开通？", "insale", "售中推进"),
        ("系统登录不上，一直转圈", "aftersale", "售后支持"),
    ]
    for q, exp, label in cases:
        st = orch.handle(q, customer="测试客户")
        ok = st.route == exp and st.verified is True and len(st.citations) >= 1
        check(f"{exp}：{q[:14]}…", ok, f"route={st.route} verified={st.verified} note={st.verify_note}")

    st = orch.handle("你们的套餐怎么收费？", customer="王总")
    check("route_label = 售前咨询", SALES_ROUTE_LABELS.get(st.route) == "售前咨询")
    check("trace 5 步", len(st.trace) == 5, str(len(st.trace)))
    check("引用来自销售文档", any("价格表" in c or "产品手册" in c or "§" in c for c in st.citations), str(st.citations))

    # ── 4. 兜底 + 低置信度 ──
    print("\n[4] 兜底")
    st = orch.handle("你好，想了解一下")
    check("信息不足 → fallback", st.route == "fallback" and st.need_clarify is True)
    check("兜底向客户提问 → 校验通过", st.verified is True, st.verify_note)
    st2 = SalesOrchestrator(LowConfLLM(), kb, memory=Memory()).handle("随便说点什么")
    check("低置信度 → 转兜底", st2.route == "fallback" and "阈值" in st2.route_reason, st2.route_reason)

    # ── 5. 记忆 ──
    print("\n[5] 记忆")
    st = orch.handle("你们的套餐怎么收费？", customer="张老板", session_id="sales-s1")
    hist = orch.memory.session_history("sales-s1")
    check("会话记忆有记录", len(hist) >= 1)
    check("记忆里的 route_label 是销售口径", hist and hist[-1].get("route_label") == "售前咨询", str(hist[-1] if hist else None))
    prof = orch.memory.profile_context("张老板")
    check("客户档案有记录", bool(prof))

    # ── 6. 引用抽取：多种写法（v1.7.0 抗脆性）──
    print("\n[6] _extract_citations 变体")
    check("标准 [来源: …]", _extract_citations("方案见上 [来源: 价格表 §1.1]。") == ["价格表 §1.1"])
    check("【来源：…】", _extract_citations("见【来源：销售政策 §2.1】") == ["销售政策 §2.1"])
    check("（来源：…）", _extract_citations("（来源：产品手册 §1.1）") == ["产品手册 §1.1"])
    check("裸来源：…", "合同模板 §1" in _extract_citations("条款如下 来源：合同模板 §1，请查收"))
    sec = _extract_citations("根据销售政策 §2.1，10%–20% 折扣由大客户总监审批。", default_sales_kb())
    check("章节式引用（命中 kb.source）", "销售政策 §2.1" in sec, str(sec))
    check("章节式：不给 kb 时不认", _extract_citations("根据销售政策 §2.1。") == [])
    check("没有出处 → 空", _extract_citations("报表在左边菜单里。") == [])

    print("\n" + "=" * 60)
    print(f"通过 {PASS} / {PASS + FAIL}")
    if FAILED:
        print("失败项：")
        for f in FAILED:
            print("  -", f)
    print("=" * 60)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
