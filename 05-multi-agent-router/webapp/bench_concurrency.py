"""05 多用户平台 —— 并发压测：15 个「员工」同时用。

用法（先起服务）：
    python webapp/server.py --real --demo
    python webapp/bench_concurrency.py --base http://127.0.0.1:8123 --users 15

每个「员工」的一次完整操作：
    注册 → [barrier 卡齐] → 提问 POST /api/ask → 我的工单列表 → 工单详情 → 反馈 👍

统计：成功率 · 校验通过 · 路由分布 · 隔离检查 · p50/p95/max 延迟 · 并发度 · 总墙钟。
「并发度 = Σ延迟 / 同时提问窗口」：≈1 = 串行排队；≈15 = 15 人真正并行。
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import statistics
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

QUESTIONS = [
    "你们的套餐怎么收费？能先试用吗？",
    "客户嫌报价太高，能打几折？",
    "系统登录不上，一直转圈",
    "你好，想了解一下",
]


class Client:
    def __init__(self, base: str) -> None:
        self.base = base
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))

    def _do(self, req, timeout=240):
        try:
            with self.opener.open(req, timeout=timeout) as resp:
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


def one_user(idx: int, base: str, run_id: str, barrier: threading.Barrier) -> dict:
    c = Client(base)
    uname = f"bench{run_id}_{idx:02d}"
    out = {"idx": idx, "username": uname, "ok": False}
    t_start = time.perf_counter()
    try:
        code, r = c.post("/api/auth/register", {
            "username": uname, "password": "bench-pass-2026", "display_name": f"同事{idx:02d}",
        })
        if code != 200:
            out["error"] = f"register {code}: {str(r)[:120]}"
            return out

        q = QUESTIONS[idx % len(QUESTIONS)]
        barrier.wait(timeout=120)                      # ★ 15 人同一瞬间出发
        a0 = time.perf_counter()
        code, r = c.post("/api/ask", {"text": q, "customer": f"客户{idx:02d}"})
        a1 = time.perf_counter()
        out["ask_s"] = a1 - a0
        if code != 200:
            out["error"] = f"ask {code}: {str(r)[:160]}"
            return out
        t = r["ticket"]
        out["ticket_id"] = t["ticket_id"]
        out["route"] = t["route"]
        out["route_label"] = t["route_label"]
        out["verified"] = bool(t["verified"])
        out["citations"] = len(t.get("citations", []))
        out["answer_len"] = len(t.get("answer", ""))

        # 以下：列表 / 详情 / 反馈 —— 并发下也要正常
        code, lst = c.get("/api/tickets")
        tickets = lst.get("tickets", []) if isinstance(lst, dict) else []
        out["list_count"] = len(tickets)
        out["isolation_ok"] = (len(tickets) == 1 and tickets[0]["ticket_id"] == out["ticket_id"])
        code, det = c.get("/api/tickets/" + out["ticket_id"])
        out["detail_ok"] = (code == 200 and det.get("ticket", {}).get("ticket_id") == out["ticket_id"])
        code, _ = c.post("/api/feedback", {"ticket_id": out["ticket_id"], "value": "up"})
        out["feedback_ok"] = (code == 200)

        out["total_s"] = time.perf_counter() - t_start
        out["ok"] = bool(out["isolation_ok"] and out["detail_ok"] and out["feedback_ok"])
        return out
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="05 多用户平台并发压测")
    ap.add_argument("--base", default="http://127.0.0.1:8123")
    ap.add_argument("--users", type=int, default=15)
    ap.add_argument("--save", default="", help="可选：把 JSON 结果存到文件")
    args = ap.parse_args(argv)

    run_id = format(int(time.time()), "x")[-5:]
    barrier = threading.Barrier(args.users)
    wall0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.users) as ex:
        results = list(ex.map(lambda i: one_user(i, args.base, run_id, barrier), range(args.users)))
    wall = time.perf_counter() - wall0

    ok = [r for r in results if r.get("ok")]
    lat = sorted(r["ask_s"] for r in ok)
    bad = [r for r in results if not r.get("ok")]

    print("=" * 64)
    print(f"05 多用户平台 · 并发压测  |  {args.users} 个员工同时提问")
    print(f"base: {args.base}   run_id: {run_id}")
    print("=" * 64)
    print(f"  成功             {len(ok)} / {args.users}")
    print(f"  校验通过         {sum(1 for r in ok if r['verified'])} / {len(ok) or 1}")
    routes = Counter(r.get("route_label") for r in ok)
    print("  路由分布         " + " · ".join(f"{k} {v}" for k, v in routes.items()))
    print(f"  多用户隔离       {'OK（每人只看到自己的 1 张工单）' if all(r.get('isolation_ok') for r in ok) else 'FAIL'}")
    if ok:
        print(f"  延迟 POST /api/ask   p50 {statistics.median(lat):.2f}s · "
              f"p95 {lat[min(len(lat) - 1, int(len(lat) * 0.95))]:.2f}s · max {lat[-1]:.2f}s · "
              f"mean {statistics.mean(lat):.2f}s")
        # 同时提问窗口（第一人开跑到最后一人答完）
        # 用「最慢的人」与 Σ延迟 粗算并发度：Σ延迟 / 墙钟 ≈ 有效并行数
        print(f"  Σ延迟 / 墙钟     {sum(lat):.1f}s / {wall:.1f}s = 并发度 ≈ {sum(lat) / wall:.1f}")
    if bad:
        print("  失败：")
        for r in bad[:20]:
            print("   -", r.get("idx"), r.get("error", "")[:160])
    print("=" * 64)

    if args.save:
        data = {"users": args.users, "run_id": run_id, "wall_s": wall,
                "results": results}
        with open(args.save, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        print("saved:", args.save)
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
