"""MCP Server（stdio）：把「联网查公司 company_lookup」包装成 MCP 工具（v1.9.0）。

    python mcp_demo/company_server.py

暴露 2 个工具：
  company_lookup(query)  → 可读的「客户公司档案」文本（给 LLM 读；和本地工具同款）
  company_profile(query) → 档案 JSON（给平台 / 前端预填用：ticket.company）

内部 = WebCompanyResearcher（今日头条 / 360 → 百度百科卡片 / 维基 → 抓页 → LLM 抽取）
     + build_registry_from_env()（工商 API enrich；无 key → Mock 演示）

★ 与 kb_server.py 同款：只实现 Tools 原语（initialize / tools/list / tools/call），
  传输 stdin/stdout 每行一条 JSON-RPC 2.0；日志一律走 stderr（stdout 只能出协议）。
★ 测试可设环境变量 COMPANY_MCP_FAKE=1 → 固定假数据（不联网、不花 LLM）。
"""
from __future__ import annotations

import json
import os
import sys

# 让 server 能 import 到 router_agent（单独进程启动时路径不同）
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

PROTOCOL_VERSION = "2024-11-05"
_FAKE = os.environ.get("COMPANY_MCP_FAKE") == "1"


# ══════════════════ 数据 / Researcher ══════════════════

_FAKE_PROFILES = {
    "泡泡玛特": {
        "name": "北京泡泡玛特文化创意有限公司", "short_name": "泡泡玛特",
        "industry": "潮流文化娱乐·盲盒及IP衍生品", "company_type": "民营企业·港股上市",
        "city": "北京", "address": "北京市朝阳区望京东园四区13号楼-4至33层101内A座36层3606室",
        "founded": "2010-10-20", "employees_label": "4000余名员工",
        "reg_capital": "20000 万元人民币（2 亿元）", "legal_rep": "王宁",
        "status": "存续", "website": "www.popmart.com", "tags": ["潮玩", "IP运营", "盲盒"],
        "summary": "泡泡玛特是中国的潮流文化娱乐公司，主营盲盒与 IP 衍生品。",
        "sources": ["https://m.baike.com/wiki/Adidas/426851"],
        "source": "联网检索 · 今日头条搜索 + 网页摘录 + LLM 抽取（公开信息，非实时工商数据）；工商字段：工商登记 API 补全",
        "web": True, "credit_code": "911101055636846881",
        "enriched_by": "演示工商数据（公开信息摘录 · 非实时）",
    },
    "宁德时代": {
        "name": "宁德时代新能源科技股份有限公司", "short_name": "宁德时代",
        "industry": "新能源 / 动力电池", "company_type": "民营企业 · 创业板上市（300750）",
        "city": "福建宁德", "address": "福建省宁德市蕉城区漳湾镇新港路2号",
        "founded": "2011-12-16", "employees_label": "131,988 人（2024 年报）",
        "reg_capital": "440339.4911 万元人民币（约 44.03 亿元）", "legal_rep": "曾毓群",
        "status": "存续", "website": "www.catl.com", "tags": ["动力电池", "储能"],
        "summary": "全球动力电池龙头。", "sources": [], "source": "联网检索（fake）",
        "web": True, "credit_code": "", "enriched_by": "演示工商数据（公开信息摘录 · 非实时）",
    },
}


class _FakeResearcher:
    """离线测试用（COMPANY_MCP_FAKE=1）：固定返回假档案，不联网。"""

    def lookup(self, name: str):
        q = (name or "").strip()
        if not q:
            return None
        for k, v in _FAKE_PROFILES.items():
            if k in q or q in k:
                return dict(v)
        return None


_researcher = None


def _get_researcher():
    """懒加载：第一次 tools/call 才起（避免 initialize 就花时间 / 缺 key 报错）。"""
    global _researcher
    if _researcher is not None:
        return _researcher
    if _FAKE:
        _researcher = _FakeResearcher()
        return _researcher

    from router_agent import OpenAICompatibleClient
    from router_agent.company_web import WebCompanyResearcher
    from router_agent.company_registry import build_registry_from_env

    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    llm = None
    if key:
        llm = OpenAICompatibleClient(
            base_url=os.environ.get("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
            api_key=key,
            model=os.environ.get("LLM_MODEL", "qwen-plus"),
            timeout=90.0,
        )
    _researcher = WebCompanyResearcher(llm=llm, registry=build_registry_from_env())
    return _researcher


def _not_found_text(q: str) -> str:
    return (
        f"（未找到「{q}」的公司信息：已联网搜索（今日头条 / 360 / 百度百科 / 维基）"
        "并查过工商 API，都没有命中。可向客户确认公司全称，或如实说明未查到。）"
    )


# ══════════════════ 工具实现 ══════════════════

def _company_lookup(args: dict) -> str:
    q = str(args.get("query", "")).strip()
    if not q:
        return "（company_lookup 需要 query：公司名称）"
    prof = _get_researcher().lookup(q)
    if not prof:
        return _not_found_text(q)
    from router_agent.company import format_company
    return format_company(prof)


def _company_profile(args: dict) -> str:
    """返回档案 JSON 字符串（给平台 / 前端预填公司卡用）。"""
    q = str(args.get("query", "")).strip()
    if not q:
        return "null"
    try:
        prof = _get_researcher().lookup(q)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)
    return json.dumps(prof, ensure_ascii=False)


_QUERY_SCHEMA = {
    "type": "object",
    "properties": {"query": {"type": "string", "description": "公司名称（全称或简称）"}},
    "required": ["query"],
}

TOOLS = {
    "company_lookup": {
        "description": (
            "按公司名称查询客户公司的公开工商档案（行业 / 公司性质 / 规模 / 地址 / 成立 / 注册资本 / 法定代表人 等）。\n"
            "① 客户提到自己的公司、或问「你们了解我们公司吗」时使用；\n"
            "② query 传公司全称或常见简称（如 宁德时代、比亚迪、泡泡玛特）；\n"
            "③ 数据来自联网搜索 + 公开页面 + LLM 抽取 + 工商 API 补全；查不到时如实说明。"
        ),
        "inputSchema": _QUERY_SCHEMA,
        "fn": _company_lookup,
    },
    "company_profile": {
        "description": (
            "按公司名称返回结构化公司档案 JSON（与 company_lookup 同源）。"
            "供平台 / 前端预填公司卡使用，不是给模型读的。"
        ),
        "inputSchema": _QUERY_SCHEMA,
        "fn": _company_profile,
    },
}


# ══════════════════ JSON-RPC 处理（同 kb_server.py 协议） ══════════════════

def _ok(rid, result):
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def _err(rid, code, message):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def handle(msg: dict) -> dict | None:
    method = msg.get("method")
    rid = msg.get("id")

    if method == "initialize":
        return _ok(rid, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "company-server", "version": "1.9.0"},
        })

    if method == "notifications/initialized":
        return None

    if method == "tools/list":
        return _ok(rid, {
            "tools": [
                {"name": name, "description": spec["description"], "inputSchema": spec["inputSchema"]}
                for name, spec in TOOLS.items()
            ]
        })

    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        spec = TOOLS.get(name)
        if spec is None:
            return _ok(rid, {
                "content": [{"type": "text", "text": f"未知工具：{name}"}],
                "isError": True,
            })
        required = spec["inputSchema"].get("required", [])
        missing = [k for k in required if k not in args]
        if missing:
            return _ok(rid, {
                "content": [{"type": "text", "text": f"bad_arguments: {name} 缺少必填参数 {missing}"}],
                "isError": True,
            })
        try:
            text = spec["fn"](args)
        except Exception as exc:  # noqa: BLE001
            return _ok(rid, {
                "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
                "isError": True,
            })
        return _ok(rid, {"content": [{"type": "text", "text": text}], "isError": False})

    if rid is None:
        return None
    return _err(rid, -32601, f"Method not found: {method}")


def main() -> int:
    try:   # Windows 下管道默认可能是 GBK → 中文 description 会编码失败
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            print(f"[company-server] 非法 JSON: {exc}", file=sys.stderr)
            continue
        try:
            resp = handle(msg)
        except Exception as exc:  # noqa: BLE001
            print(f"[company-server] 处理异常: {exc}", file=sys.stderr)
            resp = _err(msg.get("id"), -32603, str(exc))
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
