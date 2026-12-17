"""tests/test_company_mcp.py —— company_lookup 的 MCP 化（v1.9.0）离线测试。

起一个 fake 的 company MCP server（COMPANY_MCP_FAKE=1，不联网 / 不花 LLM）：
  tools/list · company_lookup（文本）· company_profile（JSON）· 错误处理
  mcp_tool_specs → SalesOrchestrator 的 extra_tools → 模型真的通过 MCP 调它
  MCPCompanyProvider（Platform 预查询）· 多线程并发调用（锁）
"""
from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from router_agent.company_mcp import MCPCompanyProvider  # noqa: E402
from router_agent.llm import MockToolLLM  # noqa: E402
from router_agent.mcp import MCPClient, mcp_tool_specs, register_mcp_tools  # noqa: E402
from router_agent.sales import SalesOrchestrator  # noqa: E402
from router_agent.tools import ToolRegistry  # noqa: E402

SERVER = os.path.join(ROOT, "mcp_demo", "company_server.py")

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


def main() -> int:
    print("=" * 60)
    print("company_lookup → MCP server（离线 · COMPANY_MCP_FAKE=1）")
    print("=" * 60)

    env = dict(os.environ)
    env["COMPANY_MCP_FAKE"] = "1"
    env.pop("DASHSCOPE_API_KEY", None)   # fake 模式不需要 key

    with MCPClient([sys.executable, SERVER], timeout=30.0, env=env) as client:
        # ── 1. 握手 / 工具清单 ──
        print("\n[1] MCP 握手 & tools/list")
        check("serverInfo = company-server", client.server_info.get("name") == "company-server",
              str(client.server_info))
        tools = {t["name"]: t for t in client.list_tools()}
        check("暴露 2 个工具：company_lookup / company_profile",
              set(tools) == {"company_lookup", "company_profile"}, str(set(tools)))
        check("company_lookup inputSchema: query 必填",
              tools["company_lookup"]["inputSchema"].get("required") == ["query"])
        check("description 说明使用场景", "客户" in tools["company_lookup"]["description"])

        # ── 2. company_lookup（文本档案，给 LLM）──
        print("\n[2] tools/call company_lookup（文本）")
        ok, text = client.call_tool("company_lookup", {"query": "泡泡玛特"})
        check("调用成功", ok is True, text[:80])
        check("文本含公司全称 / 注册资本 / 法人",
              "北京泡泡玛特文化创意有限公司" in text and "20000" in text and "王宁" in text)
        check("文本含 统一社会信用代码", "911101055636846881" in text)
        check("文本含来源（工商补全）", "工商" in text)

        ok, text = client.call_tool("company_lookup", {"query": "不存在的公司"})
        check("查不到 → 未找到提示（不是错误）", ok is True and "未找到" in text, text[:80])

        ok, text = client.call_tool("company_lookup", {})
        check("缺 query → isError（bad_arguments）", ok is False and "bad_arguments" in text, text[:80])

        ok, text = client.call_tool("no_such_tool", {})
        check("未知工具 → isError", ok is False and "未知工具" in text, text[:80])

        # ── 3. company_profile（JSON，给平台预填）──
        print("\n[3] tools/call company_profile（JSON）")
        ok, text = client.call_tool("company_profile", {"query": "泡泡玛特"})
        prof = json.loads(text) if ok else {}
        check("JSON 可解析", isinstance(prof, dict) and prof.get("name") == "北京泡泡玛特文化创意有限公司")
        check("JSON 含 credit_code / legal_rep / reg_capital",
              prof.get("credit_code") == "911101055636846881" and prof.get("legal_rep") == "王宁"
              and "20000" in prof.get("reg_capital", ""))
        ok, text = client.call_tool("company_profile", {"query": "不存在的公司"})
        check("查不到 → null", ok and json.loads(text) is None, text[:40])

        # ── 4. mcp_tool_specs → ToolSpec ──
        print("\n[4] mcp_tool_specs → ToolSpec")
        specs = mcp_tool_specs(client, only=["company_lookup"])
        check("only 过滤 → 1 个 spec named company_lookup",
              len(specs) == 1 and specs[0].name == "company_lookup")
        check("spec.parameters 是 JSON Schema（query 必填）",
              specs[0].parameters.get("required") == ["query"])
        reg = ToolRegistry()
        names = register_mcp_tools(reg, client)
        check("register_mcp_tools 仍可用（2 个）", set(names) == {"company_lookup", "company_profile"})
        res = reg.execute("company_lookup", {"query": "宁德时代"})
        check("registry.execute → MCP 调通（宁德时代）", res.ok and "宁德时代新能源科技股份有限公司" in res.content,
              (res.error or res.content)[:80])

        # ── 5. SalesOrchestrator：模型经 MCP 调 company_lookup ──
        print("\n[5] SalesOrchestrator 工具循环 → MCP company_lookup")
        llm = MockToolLLM([
            '{"route":"presale","confidence":0.95,"reason":"问套餐","need_clarify":false}',
            {"content": "先查客户公司", "tool_calls": [
                {"id": "c1", "name": "company_lookup", "arguments": {"query": "泡泡玛特"}}]},
            "泡泡玛特是潮流文化娱乐公司，建议专业版… [来源: 客户公司档案]",
        ])
        orch = SalesOrchestrator(llm, company_tools=specs)
        st = orch.handle("我们是泡泡玛特，想了解你们的套餐", customer="王女士")
        check("路由 = presale", st.route == "presale", st.route)
        check("tool_stats：used_tools / 1 次调用",
              st.tool_stats.get("used_tools") is True and st.tool_stats.get("tool_calls") == 1, str(st.tool_stats))
        calls = st.tool_stats.get("calls") or []
        check("calls[0].name = company_lookup（工具来自 MCP）",
              calls and calls[0].get("name") == "company_lookup"
              and calls[0].get("arguments", {}).get("query") == "泡泡玛特")
        check("MCP 返回的档案文本进 message",
              any("北京泡泡玛特文化创意有限公司" in str(c["messages"]) for c in llm.calls))
        check("回答引用 → 校验通过", st.verified is True, st.verify_note)

        # ── 6. MCPCompanyProvider（Platform 预查询）──
        print("\n[6] MCPCompanyProvider（平台预填）")
        prov = MCPCompanyProvider(client)
        p = prov.lookup("泡泡玛特")
        check("lookup → dict 档案", isinstance(p, dict) and p.get("name") == "北京泡泡玛特文化创意有限公司")
        check("未知公司 → None", prov.lookup("不存在的公司") is None)
        check("空串 → None", prov.lookup("") is None)

        # ── 7. 多线程并发（webapp 多线程共享一个 stdio 客户端，_lock 串行化）──
        print("\n[7] 并发调用（锁）")
        def one(i: int):
            q = "泡泡玛特" if i % 2 == 0 else "宁德时代"
            ok_, text_ = client.call_tool("company_lookup", {"query": q})
            want = "北京泡泡玛特文化创意有限公司" if i % 2 == 0 else "宁德时代新能源科技股份有限公司"
            return ok_ and (want in text_)

        with ThreadPoolExecutor(max_workers=6) as ex:
            results = list(ex.map(one, range(12)))
        check("12 次并发调用全部正确（不串响应）", all(results), str(results))

    # server 关闭后
    check("MCPClient 已关闭（_proc=None）", client._proc is None)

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
