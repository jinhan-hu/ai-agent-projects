"""MCP 版 CompanyProvider —— Platform 的「客户公司」预查询走 MCP server（v1.9.0）。

链路：
    Platform.ask（前端填了「客户公司」）
      → self.companies.lookup(name)            ← 这里换成 MCPCompanyProvider
      → MCPClient.call_tool("company_profile")  ← stdio JSON-RPC，另一个进程里的 company_server.py
      → 拿到档案 JSON dict → ticket.company → 前端公司卡

★ 模型那边的 `company_lookup` 工具同样来自这个 MCP server（mcp_tool_specs → extra_tools）。
  两条路都走同一个 MCP server、同一个 WebCompanyResearcher 实例 → 共享它的查询缓存。
"""
from __future__ import annotations

import json


class MCPCompanyProvider:
    """把 MCP 的 company_profile 工具包装成 Platform 认识的 company_provider。"""

    def __init__(self, client, timeout: float = 240.0) -> None:
        self.client = client
        self.timeout = timeout

    def lookup(self, company_name: str) -> dict | None:
        q = (company_name or "").strip()
        if not q:
            return None
        try:
            ok, text = self.client.call_tool("company_profile", {"query": q})
        except Exception:  # noqa: BLE001
            return None
        if not ok:
            return None
        try:
            data = json.loads(text)
        except Exception:  # noqa: BLE001
            return None
        if not isinstance(data, dict) or data.get("error"):
            return None
        return data


__all__ = ["MCPCompanyProvider"]
