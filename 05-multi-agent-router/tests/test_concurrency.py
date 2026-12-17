"""tests/test_concurrency.py —— 15 个用户同时提问：并发正确性 + 确实并行。

用一个「慢 LLM」（RuleLLM + time.sleep(0.3)）模拟真模型的延迟：
    · 如果 Platform.ask 还拿着全局锁 → 15 个人串行 ≈ 15 × 0.6s = 9s
    · 修好（每用户一把锁）→ 15 个人并行 ≈ 0.6～1.2s
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from webapp.platform import Platform  # noqa: E402
from webapp.rule_llm import RuleLLM  # noqa: E402
from webapp.server import create_server  # noqa: E402

PASS = 0
FAIL = 0
FAILED: list[str] = []

QUESTIONS = [
    ("你们的套餐怎么收费？能先试用吗？", "presale"),
    ("客户嫌报价太高，能打几折？", "insale"),
    ("系统登录不上，一直转圈", "aftersale"),
    ("你好，想了解一下", "fallback"),
]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        FAILED.append(name)
        print(f"  FAIL {name}  {detail}")


class SlowLLM(RuleLLM):
    """在 RuleLLM 外面套一层 sleep —— 模拟真模型 ~0.3s 延迟。"""

    def __init__(self, delay: float = 0.30) -> None:
        self.delay = delay

    def chat(self, messages, temperature: float = 0.0) -> str:
        time.sleep(self.delay)
        return super().chat(messages, temperature)


class Client:
    def __init__(self, base: str) -> None:
        self.base = base
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))

    def _do(self, req):
        try:
            with self.opener.open(req, timeout=60) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def get(self, path: str):
        code, raw = self._do(urllib.request.Request(self.base + path))
        return code, json.loads(raw.decode("utf-8"))

    def post(self, path: str, body: dict | None = None):
        data = json.dumps(body or {}).encode("utf-8")
        req = urllib.request.Request(
            self.base + path, data=data, headers={"Content-Type": "application/json"}, method="POST"
        )
        code, raw = self._do(req)
        return code, json.loads(raw.decode("utf-8"))


def main() -> int:
    print("=" * 60)
    print("并发：15 个用户同时提问（慢 LLM 模拟真模型延迟）")
    print("=" * 60)

    plat = Platform(llm=SlowLLM(0.30))
    srv = create_server(plat, "127.0.0.1", 0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    N = 15
    barrier = threading.Barrier(N)

    def worker(i: int) -> dict:
        c = Client(base)
        out = {"idx": i, "ok": False}
        code, r = c.post("/api/auth/register", {
            "username": f"conc_{i:02d}", "password": "conc-pass-2026",
            "display_name": f"同事{i:02d}",
        })
        if code != 200:
            out["err"] = f"register {code}"
            return out
        q, exp_route = QUESTIONS[i % len(QUESTIONS)]
        barrier.wait(timeout=30)
        t0 = time.perf_counter()
        code, r = c.post("/api/ask", {"text": q, "customer": f"客户{i:02d}"})
        t1 = time.perf_counter()
        if code != 200:
            out["err"] = f"ask {code}: {str(r)[:100]}"
            return out
        t = r["ticket"]
        code, lst = c.get("/api/tickets")
        tickets = lst.get("tickets", [])
        out.update({
            "ok": True, "ask_s": t1 - t0, "route": t["route"], "expect": exp_route,
            "verified": t["verified"], "ticket_id": t["ticket_id"],
            "isolation": len(tickets) == 1 and tickets[0]["ticket_id"] == t["ticket_id"],
        })
        code, _ = c.post("/api/feedback", {"ticket_id": t["ticket_id"], "value": "up"})
        out["feedback_ok"] = code == 200
        return out

    try:
        w0 = time.perf_counter()
        with ThreadPoolExecutor(max_workers=N) as ex:
            res = list(ex.map(worker, range(N)))
        wall = time.perf_counter() - w0
    finally:
        srv.shutdown()
        srv.server_close()

    ok = [r for r in res if r.get("ok")]
    lat = [r["ask_s"] for r in ok]

    print(f"\n  成功 {len(ok)}/{N} · 墙钟 {wall:.2f}s · "
          f"延迟 mean {sum(lat)/len(lat):.2f}s max {max(lat):.2f}s" if ok else "  no ok")
    if not ok:
        print(res[:3])

    check("15 个用户同时注册 → 全部 200", len(ok) == N, str([r.get("err") for r in res[:5]]))
    check("15 个 ask 全部成功", all(r.get("ok") for r in res))
    check("15 条全部校验通过", all(r.get("verified") for r in ok), str([r.get("verified") for r in ok]))
    check("路由 4 类都对", all(r["route"] == r["expect"] for r in ok),
          str([(r["route"], r["expect"]) for r in ok if r["route"] != r["expect"]]))
    check("隔离：每人只看到自己的 1 张工单", all(r.get("isolation") for r in ok))
    check("15 个反馈全部 200", all(r.get("feedback_ok") for r in ok))

    # ★ 关键：不是串行排队
    if ok:
        total_lat = sum(lat)
        conc = total_lat / wall
        check("不是串行：并发度 > 3", conc > 3, f"concurrency={conc:.1f}")
        check("墙钟 < 5s（串行要 ~9s）", wall < 5.0, f"wall={wall:.2f}s")
        print(f"  Σ延迟 {total_lat:.1f}s / 墙钟 {wall:.2f}s = 并发度 ≈ {conc:.1f}")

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
