"""05 多用户平台 —— 零依赖 Web 服务（标准库 http.server + 原生前端）。

    python webapp/server.py                 # 离线 RuleLLM（无需 API Key）
    python webapp/server.py --real           # 真模型（DASHSCOPE_API_KEY / 通义千问）
    python webapp/server.py --demo           # 预置演示账号 demo / demo1234
    python webapp/server.py --port 8123

打开 http://127.0.0.1:8123/

★ 零依赖：不用 Flask/FastAPI，只用标准库 ThreadingHTTPServer + 原生 HTML/CSS/JS。
★ 鉴权：登录后发 HttpOnly cookie（router_session）；也支持 Authorization: Bearer <token>。
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from router_agent import AuthError  # noqa: E402
from router_agent.sales import SALES_ROUTE_LABELS  # noqa: E402
from webapp.platform import Platform, PlatformError  # noqa: E402
from webapp.rule_llm import RuleLLM  # noqa: E402

VERSION = "1.9.0"
STATIC = _HERE / "static"
COOKIE = "router_session"
COOKIE_MAX_AGE = 24 * 3600

EXAMPLES = [
    {"route": "presale", "text": "我们是宁德时代，想了解你们的套餐"},
    {"route": "insale", "text": "客户嫌报价太高，能打几折？"},
    {"route": "aftersale", "text": "系统登录不上，一直转圈"},
    {"route": "fallback", "text": "你好，想了解一下"},
]


def _token_from_headers(headers) -> str:
    auth = headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    cookie = headers.get("Cookie") or ""
    for part in cookie.split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE:
            return value.strip()
    return ""


def _cookie_header(token: str, max_age: int = COOKIE_MAX_AGE) -> str:
    return f"{COOKIE}={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age={max_age}"


class Handler(BaseHTTPRequestHandler):
    server_version = "RouterPlatform/" + VERSION

    @property
    def platform(self) -> Platform:
        return self.server.platform  # type: ignore[attr-defined]

    def log_message(self, fmt, *args):  # noqa: D401  （安静点）
        pass

    # ---------- 响应 helpers ----------
    def _json(self, status: int, obj, headers: dict | None = None) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _static_file(self, path: Path) -> None:
        if not path.is_file():
            self._json(404, {"error": "not found", "code": "not_found"})
            return
        data = path.read_bytes()
        ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        if path.suffix == ".js":
            ctype = "application/javascript"
        if ctype.startswith("text/") or ctype == "application/javascript":
            ctype += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        raw = self.rfile.read(n) if n > 0 else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            raise PlatformError("请求体不是合法 JSON", "bad_json")
        if not isinstance(data, dict):
            raise PlatformError("请求体应为 JSON 对象", "bad_json")
        return data

    # ---------- GET ----------
    def do_GET(self):  # noqa: N802
        path = unquote(urlparse(self.path).path)
        try:
            self._route_get(path)
        except PlatformError as exc:
            self._json(exc.status, {"error": str(exc), "code": exc.code})
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"error": f"服务器内部错误：{type(exc).__name__}", "code": "internal"})

    def _route_get(self, path: str) -> None:
        if path in ("/", "/index.html"):
            self._static_file(STATIC / "index.html")
            return
        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            candidate = (STATIC / rel).resolve()
            if candidate != STATIC.resolve() and STATIC.resolve() not in candidate.parents:
                self._json(404, {"error": "not found", "code": "not_found"})
                return
            self._static_file(candidate)
            return

        token = _token_from_headers(self.headers)

        if path == "/api/meta":
            self._json(200, {
                "version": VERSION,
                "routes": [{"key": k, "label": v} for k, v in SALES_ROUTE_LABELS.items()],
                "examples": EXAMPLES,
            })
            return
        if path == "/api/me":
            self._json(200, {"user": self.platform.me(token)})
            return
        if path == "/api/tickets":
            self._json(200, {"tickets": self.platform.list_tickets(token)})
            return
        if path == "/api/companies":
            self._json(200, {"companies": self.platform.list_companies(token)})
            return
        if path.startswith("/api/tickets/"):
            tid = path[len("/api/tickets/"):]
            self._json(200, {"ticket": self.platform.get_ticket(token, tid)})
            return
        if path.startswith("/api/sessions/"):
            sid = path[len("/api/sessions/"):]
            self._json(200, {"tickets": self.platform.session_tickets(token, sid)})
            return
        if path == "/api/cases":
            self._json(200, {"cases": self.platform.list_cases(token)})
            return
        if path == "/api/stats":
            self._json(200, self.platform.stats(token))
            return
        self._json(404, {"error": "not found", "code": "not_found"})

    # ---------- POST ----------
    def do_POST(self):  # noqa: N802
        path = unquote(urlparse(self.path).path)
        try:
            data = self._read_json()
            self._route_post(path, data)
        except PlatformError as exc:
            self._json(exc.status, {"error": str(exc), "code": exc.code})
        except AuthError as exc:
            self._json(401, {"error": str(exc), "code": "auth_error"})
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"error": f"服务器内部错误：{type(exc).__name__}", "code": "internal"})

    def _route_post(self, path: str, data: dict) -> None:
        token = _token_from_headers(self.headers)

        if path == "/api/auth/register":
            user = self.platform.register(
                data.get("username", ""), data.get("password", ""), data.get("display_name", "")
            )
            sess = self.platform.login(data.get("username", ""), data.get("password", ""))
            me = self.platform.me(sess["token"])
            self._json(200, {"user": me, "token": sess["token"]},
                       headers={"Set-Cookie": _cookie_header(sess["token"])})
            return

        if path == "/api/auth/login":
            sess = self.platform.login(data.get("username", ""), data.get("password", ""))
            me = self.platform.me(sess["token"])
            self._json(200, {"user": me, "token": sess["token"]},
                       headers={"Set-Cookie": _cookie_header(sess["token"])})
            return

        if path == "/api/auth/logout":
            self.platform.logout(token)
            self._json(200, {"ok": True}, headers={"Set-Cookie": _cookie_header("", 0)})
            return

        if path == "/api/ask":
            rec = self.platform.ask(
                token, data.get("text", ""), data.get("customer", ""), data.get("session_id"),
                data.get("company", ""),
            )
            self._json(200, {"ticket": rec})
            return

        if path == "/api/cases":
            result = self.platform.submit_case(token, data)
            self._json(200, {"result": result})
            return

        if path == "/api/feedback":
            fb = self.platform.feedback(token, data.get("ticket_id", ""), data.get("value", ""))
            self._json(200, {"feedback": fb})
            return

        self._json(404, {"error": "not found", "code": "not_found"})


class _Server(ThreadingHTTPServer):
    """默认 listen backlog 只有 5 —— 15 个同事同时连会排队被拒。调到 64。"""

    request_queue_size = 64
    daemon_threads = True


def create_server(platform: Platform, host: str = "127.0.0.1", port: int = 8123) -> ThreadingHTTPServer:
    """建好一个可 serve 的 HTTP server（测试也可以用 port=0 拿随机端口）。"""
    server = _Server((host, port), Handler)
    server.platform = platform  # type: ignore[attr-defined]
    return server


# ---------- 演示数据 ----------
DEMO_CASES = [
    {
        "scene": "制造业客户，年采购 500 万",
        "problem": "客户嫌报价高，卡在价格谈判",
        "solution": "拆成三期交付，首期只上核心模块，降低首年投入",
        "result": "签约，首期 180 万",
    },
    {
        "scene": "连锁零售客户，门店 40 家",
        "problem": "老系统数据迁移担心停机",
        "solution": "双写 + 灰度切换，周末窗口割接",
        "result": "零停机，3 周完成迁移",
    },
    {
        "scene": "教育客户，试用期到期前一周",
        "problem": "用户说「再看看」，不续费",
        "solution": "拉出试用期内的使用数据，约决策人复盘 ROI",
        "result": "续费 2 年，增购 30 个席位",
    },
]


def seed_demo(platform: Platform, password: str = "demo1234") -> None:
    """建演示账号 demo（已存在则跳过）+ 3 条虚构演示案例。"""
    if platform.users.get_by_name("demo") is not None:
        return
    u = platform.users.register("demo", password, display_name="演示用户")
    for c in DEMO_CASES:
        platform.cases.submit(
            user_id=u.user_id,
            session_id="seed",
            scene=c["scene"],
            problem=c["problem"],
            solution=c["solution"],
            result=c["result"],
            confirmed=True,
        )


def build_llm(real: bool = False):
    """--real → 通义千问（OpenAI 兼容端点）；默认 → 离线 RuleLLM。"""
    if not real:
        return RuleLLM()
    from router_agent import OpenAICompatibleClient

    key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not key:
        raise SystemExit("--real 需要环境变量 DASHSCOPE_API_KEY（或先用默认的离线模式）")
    base = os.environ.get("LLM_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
    model = os.environ.get("LLM_MODEL", "qwen-plus")
    return OpenAICompatibleClient(base_url=base, api_key=key, model=model, timeout=90.0)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="05 多用户平台 Web 前端")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8123)
    ap.add_argument("--real", action="store_true", help="用真模型（DASHSCOPE_API_KEY）")
    ap.add_argument("--demo", action="store_true", help="预置演示账号 demo / demo1234")
    ap.add_argument("--mock-company", action="store_true",
                    help="公司查询用本地 10 家 mock（默认：联网搜索）")
    ap.add_argument("--no-mcp", action="store_true",
                    help="公司查询不走 MCP（退回本地 company_lookup 工具）")
    args = ap.parse_args(argv)

    llm = build_llm(args.real)
    mcp_client = None
    company_tools = None
    if args.mock_company:
        from router_agent.company import MockCompanyProvider
        company_provider = MockCompanyProvider()
    elif args.no_mcp:
        from router_agent.company_web import WebCompanyResearcher
        from router_agent.company_registry import build_registry_from_env
        company_provider = WebCompanyResearcher(llm=llm, registry=build_registry_from_env())
    else:
        # ★ v1.9.0：公司查询 = 独立 MCP server（mcp_demo/company_server.py，stdio JSON-RPC）
        #   模型工具 company_lookup + 平台预填 company_profile 都走它
        try:
            from router_agent.mcp import MCPClient, mcp_tool_specs
            from router_agent.company_mcp import MCPCompanyProvider
            srv = str(_ROOT / "mcp_demo" / "company_server.py")
            mcp_client = MCPClient([sys.executable, srv], timeout=240.0).start()
            company_tools = mcp_tool_specs(mcp_client, only=["company_lookup"])
            company_provider = MCPCompanyProvider(mcp_client)
        except Exception as exc:  # noqa: BLE001
            print(f"  [mcp] 起不来（{type(exc).__name__}: {exc}）→ 退回本地 company_lookup")
            mcp_client = None
            company_tools = None
            from router_agent.company_web import WebCompanyResearcher
            from router_agent.company_registry import build_registry_from_env
            company_provider = WebCompanyResearcher(llm=llm, registry=build_registry_from_env())
    platform = Platform(llm=llm, company_provider=company_provider, company_tools=company_tools)
    if args.demo:
        seed_demo(platform)
    server = create_server(platform, args.host, args.port)
    print(f"05 多用户平台前端 v{VERSION} → http://{args.host}:{args.port}/")
    print(f"  LLM: {'真模型 ' + os.environ.get('LLM_MODEL', 'qwen-plus') if args.real else '离线 RuleLLM'}")
    if mcp_client is not None:
        print("  公司查询: MCP server（stdio JSON-RPC）→ company_lookup（模型工具）/ company_profile（平台预填）")
    else:
        print(f"  公司查询: {'本地 mock 10 家' if args.mock_company else '联网（本地 company_lookup 工具）'}")
    _reg = getattr(company_provider, "registry", None)
    if mcp_client is not None:
        print("  工商补全: 在 MCP server 内（build_registry_from_env → 无 key 时 Mock 演示）")
    else:
        print(f"  工商补全: {getattr(_reg, 'name', '关闭') if _reg is not None else '关闭'}")
    if args.demo:
        print("  演示账号：demo / demo1234")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if mcp_client is not None:
            mcp_client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())


