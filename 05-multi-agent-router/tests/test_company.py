"""tests/test_company.py —— 客户公司查询（company_lookup · demo 10 家中国公司）。

验 4 层：
  ① MockCompanyProvider：10 家；全称/简称/别名都能查；查无 → None
  ② company_lookup 工具：返回结构化档案文本；查不到如实说「未找到」
  ③ 工具循环：专家自己调 company_lookup（工具确实挂给专家、结果进 message）
  ④ 固定模式：company_profile 注入专家 prompt（company 字段 → Ticket → memory_context）
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from router_agent.company import (  # noqa: E402
    COMPANIES,
    MockCompanyProvider,
    format_company,
    make_company_lookup_tool,
)
from router_agent.llm import MockLLM, MockToolLLM  # noqa: E402
from router_agent.sales import SalesOrchestrator  # noqa: E402

PASS = 0
FAIL = 0
FAILED: list[str] = []

REQUIRED = ("name", "short_name", "industry", "company_type", "address",
            "founded", "employees", "employees_label", "reg_capital", "legal_rep", "source")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        FAILED.append(name)
        print(f"  FAIL {name}  {detail}")


def main() -> int:
    print("=" * 60)
    print("客户公司查询 company_lookup（demo · 10 家中国公司）")
    print("=" * 60)

    provider = MockCompanyProvider()

    # ── 1. Provider ──
    print("\n[1] MockCompanyProvider")
    check("10 家中国公司", len(COMPANIES) == 10, str(len(COMPANIES)))
    check("每家字段齐全", all(all(getattr(c, k) for k in REQUIRED) for c in COMPANIES),
          str([c.short_name for c in COMPANIES if not all(getattr(c, k) for k in REQUIRED)]))
    check("全是中文公司名", all(any("\u4e00" <= ch <= "\u9fff" for ch in c.name) for c in COMPANIES))
    check("全称能查：宁德时代", (provider.lookup("宁德时代新能源科技股份有限公司") or COMPANIES[0]).short_name == "宁德时代")
    check("简称能查：宁德", (provider.lookup("宁德") or COMPANIES[0]).short_name == "宁德时代")
    check("别名能查：CATL", (provider.lookup("CATL") or COMPANIES[0]).short_name == "宁德时代")
    check("简称能查：美的集团", (provider.lookup("美的集团") or COMPANIES[0]).short_name == "美的")
    check("简称能查：海康", (provider.lookup("海康") or COMPANIES[0]).short_name == "海康威视")
    check("查无此司 → None", provider.lookup("不存在的公司") is None)
    check("空查询 → []", provider.search("") == [])

    # ── 2. 工具 ──
    print("\n[2] company_lookup 工具")
    tool = make_company_lookup_tool(provider)
    check("工具名 company_lookup", tool.name == "company_lookup")
    check("参数 schema：query 必填", tool.parameters.get("required") == ["query"])
    out = tool.func({"query": "宁德时代"})
    check("返回档案文本（含公司全称）", "宁德时代新能源科技股份有限公司" in out, out[:80])
    check("档案含 规模 / 地址 / 性质", all(k in out for k in ("员工规模", "注册地址", "公司性质")))
    check("档案标注来源（演示数据）", "来源" in out and "演示数据" in out)
    missing = tool.func({"query": "不存在的公司"})
    check("查不到 → 说「未找到」+ 列出可用", "未找到" in missing and "宁德时代" in missing, missing[:80])
    check("空 query → 提示", "需要 query" in tool.func({"query": ""}))

    # ── 3. 工具循环：专家自己调 company_lookup ──
    print("\n[3] 工具循环：专家调 company_lookup")
    llm = MockToolLLM([
        '{"route":"presale","confidence":0.95,"reason":"问套餐","need_clarify":false}',
        {"content": "先查客户公司档案",
         "tool_calls": [{"id": "c1", "name": "company_lookup", "arguments": {"query": "宁德时代"}}]},
        "宁德时代是新能源龙头，建议专业版… [来源: 客户公司档案]",
    ])
    orch = SalesOrchestrator(llm, company_provider=provider)
    st = orch.handle("我们是宁德时代，想了解你们的套餐", customer="王总")
    check("路由 = presale", st.route == "presale", st.route)
    check("used_tools=True / 1 次调用", st.tool_stats.get("used_tools") is True and st.tool_stats.get("tool_calls") == 1,
          str(st.tool_stats))
    names_seen = [t["function"]["name"] for c in llm.calls for t in c["tools"]]
    check("工具清单里有 company_lookup", "company_lookup" in names_seen, str(set(names_seen)))
    check("工具结果进 message（公司档案）",
          any("宁德时代新能源科技股份有限公司" in str(c["messages"]) for c in llm.calls))
    check("回答引用 → 校验通过", st.verified is True, st.verify_note)
    calls = st.tool_stats.get("calls") or []
    check("★ tool_stats.calls 明细：name / arguments / ok",
          bool(calls) and calls[0].get("name") == "company_lookup"
          and calls[0].get("arguments", {}).get("query") == "宁德时代"
          and calls[0].get("ok") is True, str(calls)[:160])

    # ── 4. 固定模式：公司档案注入 prompt ──
    print("\n[4] 固定模式：company_profile 注入 prompt")
    co = provider.lookup("宁德时代")
    profile = format_company(co)
    llm2 = MockLLM([
        '{"route":"presale","confidence":0.95,"reason":"问套餐","need_clarify":false}',
        "针对贵司情况：建议专业版… [来源: 价格表 §1.1]",
    ])
    orch2 = SalesOrchestrator(llm2, company_provider=provider)
    st2 = orch2.handle("我们公司想了解套餐", customer="王总",
                       company="宁德时代", company_profile=profile)
    msgs = llm2.calls[1]["messages"] if len(llm2.calls) > 1 else []
    blob = "\n".join(m.get("content", "") for m in msgs)
    check("company 进 Ticket", st2.ticket.company == "宁德时代")
    check("固定模式 tool_stats.calls == []", st2.tool_stats.get("calls") == [], str(st2.tool_stats)[:120])
    check("company_profile 进 Ticket", "员工规模" in st2.ticket.company_profile)
    check("prompt 里有公司全称", "宁德时代新能源科技股份有限公司" in blob, blob[:120])
    check("prompt 里有员工规模 131,988", "131,988" in blob)
    llm3 = MockLLM([
        '{"route":"presale","confidence":0.95,"reason":"问套餐","need_clarify":false}',
        "套餐分三档… [来源: 价格表 §1.1]",
    ])
    SalesOrchestrator(llm3).handle("套餐怎么收费", customer="李总")
    blob3 = "\n".join(m.get("content", "") for m in llm3.calls[1]["messages"])
    check("没填公司 → prompt 不含公司档案", "客户公司档案" not in blob3)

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
