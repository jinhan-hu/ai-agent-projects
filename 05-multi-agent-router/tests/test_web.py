"""tests/test_web.py —— 多用户平台 Web 前端（API / 鉴权 / 隔离 / 案例库）的离线测试。

跑法：
    python tests/test_web.py

用标准库起一个临时 HTTP server（port=0 随机端口）+ RuleLLM（离线），
不需要真实 API Key —— 验的是「壳」：路由、鉴权、隔离、JSON 形状。
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import sys
import threading
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from webapp.platform import Platform  # noqa: E402
from webapp.rule_llm import RuleLLM  # noqa: E402
from webapp.server import create_server  # noqa: E402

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


class Client:
    """带 cookie jar 的小客户端。"""

    def __init__(self, base: str) -> None:
        self.base = base
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))

    def _do(self, req):
        try:
            with self.opener.open(req, timeout=30) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def get(self, path: str):
        code, raw = self._do(urllib.request.Request(self.base + path))
        try:
            return code, json.loads(raw.decode("utf-8"))
        except Exception:
            return code, raw

    def post(self, path: str, body: dict | None = None):
        data = json.dumps(body or {}).encode("utf-8")
        req = urllib.request.Request(
            self.base + path, data=data, headers={"Content-Type": "application/json"}, method="POST"
        )
        code, raw = self._do(req)
        try:
            return code, json.loads(raw.decode("utf-8"))
        except Exception:
            return code, raw


def main() -> int:
    print("=" * 60)
    print("多用户平台 Web 前端 · 离线测试")
    print("=" * 60)

    plat = Platform(llm=RuleLLM())
    srv = create_server(plat, "127.0.0.1", 0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    a, b = Client(base), Client(base)

    try:
        # ── 1. 静态页 + meta ──
        print("\n[1] 静态页 / meta")
        code, raw = a._do(urllib.request.Request(base + "/"))
        check("首页 200", code == 200)
        check("首页是 HTML", b"<html" in raw.lower() and b"login-view" in raw)
        check("登录页有密码显示切换 + 确认密码字段",
              b"pw-toggle" in raw and b"password2" in raw and b"confirm-field" in raw)
        code, meta = a.get("/api/meta")
        check("meta 200", code == 200)
        check("meta 有 4 个路由", len(meta.get("routes", [])) == 4, str(meta)[:80])
        check("meta 有 examples", len(meta.get("examples", [])) >= 3)
        code, _ = a.get("/static/app.js")
        check("静态 app.js 可访问", code == 200)
        code, _ = a.get("/static/styles.css")
        check("静态 styles.css 可访问", code == 200)
        code, _ = a.get("/static/../platform.py")
        check("静态路径穿越被拒", code == 404, str(code))

        # ── 2. 未登录 → 401 ──
        print("\n[2] 鉴权")
        code, err = a.get("/api/me")
        check("未登录 /api/me → 401", code == 401 and "error" in err, str(err)[:60])
        code, _ = a.get("/api/tickets")
        check("未登录 /api/tickets → 401", code == 401)

        # ── 3. 注册 / 登录 / me ──
        code, r = a.post("/api/auth/register", {"username": "zhang", "password": "zhang-pass-2026", "display_name": "张销售"})
        check("注册 200", code == 200 and r.get("user", {}).get("username") == "zhang", str(r)[:80])
        check("注册即登录（拿到 user）", r.get("user", {}).get("display_name") == "张销售")
        code, me = a.get("/api/me")
        check("注册后 cookie 可直接 /api/me", code == 200 and me["user"]["username"] == "zhang")
        code, r = a.post("/api/auth/login", {"username": "zhang", "password": "wrong-pass"})
        check("错密码 → 401", code == 401, str(code))
        code, r = a.post("/api/auth/login", {"username": "zhang", "password": "zhang-pass-2026"})
        check("重新登录 200", code == 200)
        code, r = b.post("/api/auth/register", {"username": "li", "password": "li-pass-2026", "display_name": "李销售"})
        check("第二个用户注册 200", code == 200)

        # ── 4. 提问 → 路由 / 回答 / 校验 ──
        print("\n[3] 工单 → 路由 → 专家 → 校验")
        code, r = a.post("/api/ask", {"text": "系统登录不上，一直转圈", "customer": "客户A"})
        check("ask 200", code == 200, str(r)[:80])
        t = r.get("ticket", {})
        check("路由 = aftersale（售后）", t.get("route") == "aftersale", str(t.get("route")))
        check("有回答", bool(t.get("answer")))
        check("校验通过（有引用）", t.get("verified") is True, str(t.get("verify_note")))
        check("有 citations", len(t.get("citations", [])) >= 1)
        check("trace 有 5 步", len(t.get("trace", [])) == 5, str(len(t.get("trace", []))))
        check("有 ticket_id", bool(t.get("ticket_id")))
        tid = t.get("ticket_id", "")

        # ── 回答反馈 👍/👎 ──
        code, r = a.post("/api/feedback", {"ticket_id": tid, "value": "up"})
        check("回答反馈 200（up）", code == 200 and r.get("feedback", {}).get("value") == "up", str(r)[:80])
        code, r = a.post("/api/feedback", {"ticket_id": tid, "value": "meh"})
        check("非法反馈值 → 400", code == 400, str(code))
        code, r = b.post("/api/feedback", {"ticket_id": tid, "value": "up"})
        check("B 不能给 A 的工单反馈 → 404", code == 404, str(code))

        # 其余三类：presale / insale / fallback
        code, r2 = a.post("/api/ask", {"text": "你们的套餐怎么收费？", "customer": "客户A"})
        check("presale 路由（售前）", r2.get("ticket", {}).get("route") == "presale", str(r2)[:60])
        code, r2b = a.post("/api/ask", {"text": "客户嫌报价太高，能打几折？", "customer": "客户A"})
        check("insale 路由（售中）", r2b.get("ticket", {}).get("route") == "insale", str(r2b)[:60])
        code, r3 = a.post("/api/ask", {"text": "你好，想了解一下"})
        t3 = r3.get("ticket", {})
        check("兜底 + 需澄清", t3.get("route") == "fallback" and t3.get("need_clarify") is True, str(t3.get("route")))
        check("兜底校验通过（有向用户提问）", t3.get("verified") is True, str(t3.get("verify_note")))
        check("route_label 是销售口径", t.get("route_label") == "售后支持", str(t.get("route_label")))

        # ── 客户公司档案（company_lookup · demo 10 家中国公司）──
        print("\n[3b] 客户公司档案")
        code, r = a.post("/api/ask", {"text": "我们公司想了解你们的套餐", "customer": "客户A", "company": "宁德时代"})
        tc = r.get("ticket", {})
        co = tc.get("company") or {}
        check("带 company → 返回公司档案", co.get("short_name") == "宁德时代", str(co)[:80])
        check("档案含 规模/地址/性质", all(co.get(k) for k in ("employees_label", "address", "company_type")))
        check("company_note 为空（查到）", tc.get("company_note") == "")
        code, r = a.post("/api/ask", {"text": "你好", "company": "不存在的公司"})
        tmiss = r.get("ticket", {})
        check("查无此公司 → company=None + note",
              tmiss.get("company") is None and "没找到" in tmiss.get("company_note", ""),
              str(tmiss.get("company_note"))[:80])
        code, cc = a.get("/api/companies")
        check("GET /api/companies → 10 家", len(cc.get("companies", [])) == 10, str(len(cc.get("companies", []))))
        code, cc2 = b.get("/api/companies")
        check("B 也能看公司库（共享）", len(cc2.get("companies", [])) == 10)

        # ── 会话线程：同一 session 多轮 → /api/sessions/<sid> 全部按旧→新返回 ──
        print("\n[3c] 会话线程（多轮）")
        code, r1 = a.post("/api/ask", {"text": "想了解一下你们的套餐", "customer": "王女士"})
        sid = r1["ticket"]["session_id"]
        code, r2 = a.post("/api/ask", {"text": "报价太高能不能调整", "customer": "王女士", "session_id": sid})
        check("同一 session 追问 → session_id 不变", r2["ticket"]["session_id"] == sid)
        check("两轮 ticket_id 不同", r1["ticket"]["ticket_id"] != r2["ticket"]["ticket_id"])
        code, sess = a.get("/api/sessions/" + sid)
        sts = sess.get("tickets", [])
        check("GET /api/sessions/<sid> → 2 轮", len(sts) == 2, str(len(sts)))
        check("按时间旧 → 新", sts and sts[0]["ticket_id"] == r1["ticket"]["ticket_id"]
              and sts[1]["ticket_id"] == r2["ticket"]["ticket_id"])
        check("每轮带完整 answer/citations/trace",
              all(k in sts[0] for k in ("answer", "citations", "trace", "route_label", "verified")))
        check("第二轮路由 = 售中（报价）", r2["ticket"]["route"] == "insale", r2["ticket"]["route"])
        code, sessb = b.get("/api/sessions/" + sid)
        check("B 看 A 的会话 → 0 条（隔离）", len(sessb.get("tickets", [])) == 0, str(len(sessb.get("tickets", []))))

        # ── 5. 多用户隔离 ──
        print("\n[4] 多用户隔离")
        code, lst = a.get("/api/tickets")
        check("A 有 8 张工单", len(lst.get("tickets", [])) == 8, str(len(lst.get("tickets", []))))
        code, lstb = b.get("/api/tickets")
        check("B 看不到 A 的工单", len(lstb.get("tickets", [])) == 0, str(len(lstb.get("tickets", []))))
        code, r = b.get("/api/tickets/" + tid)
        check("B 直接取 A 的工单 → 404", code == 404, str(code))
        code, r = a.get("/api/tickets/" + tid)
        check("A 取自己的工单 200", code == 200 and r["ticket"]["ticket_id"] == tid)

        # ── 6. 共享案例库（四道闸）──
        print("\n[5] 共享案例库（四道闸）")
        payload = {
            "scene": "制造业客户，年采购 500 万",
            "problem": "客户嫌报价高，卡在价格谈判",
            "solution": "拆成三期交付，首期只上核心模块",
            "result": "签约，首期 180 万",
        }
        code, r = a.post("/api/cases", payload)
        res = r.get("result", {})
        check("首次提交 → 触发警告（should_warn）", res.get("should_warn") is True, str(res)[:80])
        code, r = a.post("/api/cases", {**payload, "confirmed": True})
        check("确认后入库 accepted", r.get("result", {}).get("accepted") is True, str(r)[:80])
        code, c = b.get("/api/cases")
        cases = c.get("cases", [])
        check("B 也能看到 A 的案例（共享）", len(cases) == 1 and cases[0]["scene"].startswith("制造业"), str(len(cases)))
        check("案例带 author", cases and cases[0].get("author") == "张销售", str(cases[0].get("author") if cases else None))
        code, r = a.post("/api/cases", {**payload, "confirmed": True})
        check("重复提交 → merged/duplicate", "合并" in r.get("result", {}).get("reason", "") or r["result"].get("duplicate_of"), str(r)[:80])

        # ── 7. 退出 / 会话失效 ──
        print("\n[6] 退出")
        code, r = a.post("/api/auth/logout")
        check("logout 200", code == 200)
        code, r = a.get("/api/me")
        check("退出后 /api/me → 401", code == 401, str(code))

    finally:
        srv.shutdown()
        srv.server_close()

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
