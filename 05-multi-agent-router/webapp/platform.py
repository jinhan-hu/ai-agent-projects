"""05 多用户平台 —— 智能销售 Agent 场景的「产品壳」。

    from webapp.platform import Platform

    p = Platform(llm=...)
    u = p.register("zhang", "zhang-pass-2026", display_name="张销售")
    s = p.login("zhang", "zhang-pass-2026")
    r = p.ask(s["token"], "报 E1024 怎么办", customer="客户A")
    p.list_tickets(s["token"])

★ 这一层做的四件事
    ① 账户        —— 复用 UserStore（PBKDF2 加盐哈希 / 会话 token / 禁用即失效）
    ② 每用户 Memory —— 一个用户一个 Memory：会话历史、客户档案互不可见
    ③ 工单记录     —— 每用户自己的历史（route / 置信度 / 引用 / 校验 / trace）
    ④ 共享         —— 知识库（KnowledgeBase）+ 成功案例库（CaseStore，带 user_id 可追溯）

★ 线程安全：HTTP server 是多线程的 → 所有状态改动放在 self._lock（RLock）里。
  （演示版对单个请求串行化；生产可换异步 + 外部存储，见 README 扩展点。）
"""
from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from router_agent import (
    CaseStore,
    Memory,
    UserStore,
)
from router_agent.sales import (
    SALES_ROUTE_LABELS,
    SalesOrchestrator,
    default_sales_kb,
)
from router_agent.company import MockCompanyProvider, format_company


def _now_iso() -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


class PlatformError(Exception):
    """平台层错误：带 HTTP 状态码语义。"""

    def __init__(self, message: str, code: str = "bad_request", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


class Platform:
    """多用户平台：账户 / 每用户记忆 / 工单 / 共享案例库。"""

    def __init__(self, llm: Any, kb=None, company_provider=None, company_tools=None) -> None:
        self.llm = llm
        # ★ 默认场景 = 智能销售（售前 / 售中 / 售后）—— 杭州实习项目的公开复刻
        self.kb = kb if kb is not None else default_sales_kb()
        self.companies = company_provider or MockCompanyProvider()
        # ★ v1.9.0：MCP server 提供的 company_lookup ToolSpec（None → 本地函数工具）
        self.company_tools = list(company_tools) if company_tools else None
        self.users = UserStore()
        self.cases = CaseStore()
        self._lock = threading.RLock()
        self._user_locks: dict[str, threading.RLock] = {}   # 每用户一把锁（并发：不同用户互不阻塞）
        self._memories: dict[str, Memory] = {}
        self._tickets: dict[str, list[dict]] = {}     # user_id → [ticket, ...]（新在前）
        self._by_id: dict[str, dict] = {}             # ticket_id → ticket
        self._feedback: dict[str, dict] = {}          # ticket_id → {value, user_id, created_at}

    # ══════════════════ 账户 ══════════════════
    def register(self, username: str, password: str, display_name: str = "") -> dict:
        u = self.users.register(username or "", password or "", display_name=display_name or "")
        return u.public_dict()

    def login(self, username: str, password: str) -> dict:
        s = self.users.login(username or "", password or "")
        u = self.users.get_user(s.user_id)
        d = s.public_dict()
        d["display_name"] = (u.display_name if u else s.username) or s.username
        return d

    def _require_session(self, token: str):
        sess = self.users.verify(token or "")
        if sess is None:
            raise PlatformError("未登录，或会话已失效", "unauthorized", 401)
        return sess

    def me(self, token: str) -> dict:
        sess = self._require_session(token)
        u = self.users.get_user(sess.user_id)
        return {
            "user_id": sess.user_id,
            "username": sess.username,
            "role": sess.role,
            "display_name": (u.display_name if u else sess.username) or sess.username,
            "created_at": sess.created_at,
        }

    def logout(self, token: str) -> bool:
        return self.users.logout(token or "")

    # ══════════════════ 工单 ══════════════════
    def _user_lock(self, user_id: str) -> threading.RLock:
        """每用户一把锁：同一用户的请求串行（保护他的 Memory），不同用户可并行。"""
        with self._lock:
            lk = self._user_locks.get(user_id)
            if lk is None:
                lk = self._user_locks[user_id] = threading.RLock()
            return lk

    def ask(
        self,
        token: str,
        text: str,
        customer: str = "",
        session_id: str | None = None,
        company: str = "",
    ) -> dict:
        """处理一张工单 → 返回完整结果（路由 / 回答 / 引用 / 校验 / trace）。"""
        sess = self._require_session(token)
        text = (text or "").strip()
        if not text:
            raise PlatformError("工单内容不能为空")
        if len(text) > 4000:
            raise PlatformError("工单太长（最多 4000 字）")

        # ★ 客户公司档案（demo：本地 10 家中国公司 · 公开资料整理）
        company = (company or "").strip()
        co = self.companies.lookup(company) if company else None
        company_dict = None
        company_profile = ""
        if co is not None:
            company_dict = co.to_dict() if hasattr(co, "to_dict") else co
            company_profile = format_company(company_dict)
        company_note = ""
        if company and co is None:
            company_note = f"已联网搜索，但没找到「{company}」的公司信息"

        uid = sess.user_id
        # ★ v1.2 并发改造：慢的 LLM 调用不再占全局锁 —— 只锁「这个用户」。
        #   15 个员工同时提问 → 15 个线程各自跑 LLM，互不排队。
        with self._user_lock(uid):
            with self._lock:
                mem = self._memories.get(uid)
                if mem is None:
                    mem = Memory()
                    self._memories[uid] = mem
            orch = SalesOrchestrator(self.llm, self.kb, memory=mem,
                                     company_provider=self.companies,
                                     company_tools=self.company_tools)
            sid = (session_id or "").strip() or ("s-" + uuid.uuid4().hex[:10])
            try:
                state = orch.handle(
                    text,
                    customer=(customer or "").strip(),
                    session_id=sid,
                    company=company,
                    company_profile=company_profile,
                )
            except Exception as exc:  # noqa: BLE001
                raise PlatformError(f"处理失败：{type(exc).__name__}: {exc}", "internal", 500) from exc

            rec = {
                "ticket_id": state.ticket.ticket_id,
                "session_id": sid,
                "user_id": uid,
                "created_at": _now_iso(),
                "text": text,
                "customer": (customer or "").strip(),
                "company": company_dict,
                "company_note": company_note,
                "route": state.route,
                "route_label": SALES_ROUTE_LABELS.get(state.route, state.route),
                "route_confidence": round(float(state.route_confidence), 3),
                "route_reason": state.route_reason,
                "need_clarify": bool(state.need_clarify),
                "answer": state.answer,
                "citations": list(state.citations),
                "next_steps": list(state.next_steps),
                "verified": bool(state.verified),
                "verify_note": state.verify_note,
                "tool_stats": dict(state.tool_stats or {}),
                "asked_user": list(state.asked_user),
                "trace": [t.to_dict() for t in state.trace],
                "error": state.error,
            }
            with self._lock:                      # 只有写两个 dict 这一小段需要全局锁
                self._tickets.setdefault(uid, []).insert(0, rec)
                self._by_id[rec["ticket_id"]] = rec
            return rec

    def list_companies(self, token: str) -> list[dict]:
        """演示公司库（给前端「客户公司」下拉提示）；联网模式没有固定库 → 空。"""
        self._require_session(token)
        if not hasattr(self.companies, "all"):
            return []
        return [
            {"name": c.name, "short_name": c.short_name, "industry": c.industry,
             "city": c.city, "company_type": c.company_type}
            for c in self.companies.all()
        ]

    def list_tickets(self, token: str, limit: int = 100) -> list[dict]:
        """当前用户的工单列表（简版，用于左侧列表）。"""
        sess = self._require_session(token)
        with self._lock:
            rows = self._tickets.get(sess.user_id, [])[:limit]
            return [self._brief(r) for r in rows]

    @staticmethod
    def _brief(rec: dict) -> dict:
        return {
            "ticket_id": rec["ticket_id"],
            "session_id": rec["session_id"],
            "created_at": rec["created_at"],
            "text": rec["text"][:80],
            "customer": rec.get("customer", ""),
            "route": rec["route"],
            "route_label": rec["route_label"],
            "route_confidence": rec["route_confidence"],
            "verified": rec["verified"],
        }

    def get_ticket(self, token: str, ticket_id: str) -> dict:
        sess = self._require_session(token)
        with self._lock:
            rec = self._by_id.get(ticket_id or "")
            if rec is None or rec.get("user_id") != sess.user_id:
                raise PlatformError("工单不存在（或不属于当前用户）", "not_found", 404)
            return rec

    def session_tickets(self, token: str, session_id: str) -> list[dict]:
        """同一会话的全部轮次（旧 → 新）—— 前端「对话线程」渲染用。"""
        sess = self._require_session(token)
        sid = (session_id or "").strip()
        if not sid:
            return []
        with self._lock:
            rows = [r for r in self._tickets.get(sess.user_id, []) if r.get("session_id") == sid]
            rows.reverse()          # _tickets 是「新在前」，反转 → 旧 → 新（不依赖时间戳精度）
            return list(rows)

    # ══════════════════ 回答反馈（👍 / 👎）══════════════════
    def feedback(self, token: str, ticket_id: str, value: str) -> dict:
        """记录用户对一条回答的反馈（up / down）。"""
        sess = self._require_session(token)
        if value not in ("up", "down"):
            raise PlatformError("反馈值只能是 up 或 down", "bad_request")
        with self._lock:
            rec = self._by_id.get(ticket_id or "")
            if rec is None or rec.get("user_id") != sess.user_id:
                raise PlatformError("工单不存在（或不属于当前用户）", "not_found", 404)
            fb = {
                "ticket_id": ticket_id,
                "value": value,
                "user_id": sess.user_id,
                "created_at": _now_iso(),
            }
            self._feedback[ticket_id] = fb
            return fb

    # ══════════════════ 共享案例库（四道闸）══════════════════
    def submit_case(self, token: str, data: dict) -> dict:
        sess = self._require_session(token)
        with self._lock:
            r = self.cases.submit(
                user_id=sess.user_id,
                session_id=str(data.get("session_id") or "web"),
                scene=str(data.get("scene") or ""),
                problem=str(data.get("problem") or ""),
                solution=str(data.get("solution") or ""),
                result=str(data.get("result") or ""),
                confirmed=bool(data.get("confirmed")),
                tag=str(data.get("tag") or ""),
            )
            return r.to_dict()

    def list_cases(self, token: str) -> list[dict]:
        sess = self._require_session(token)
        with self._lock:
            out = []
            for c in self.cases.all_cases():
                d = c.to_dict()
                u = self.users.get_user(c.user_id)
                d["author"] = ((u.display_name or u.username) if u else c.user_id)
                out.append(d)
            out.sort(key=lambda x: x.get("created_at", ""), reverse=True)
            return out

    # ══════════════════ 概览统计 ══════════════════
    def stats(self, token: str) -> dict:
        sess = self._require_session(token)
        with self._lock:
            mine = self._tickets.get(sess.user_id, [])
            return {
                "tickets": len(mine),
                "cases": len(self.cases),
                "members": len(self.users),
                "knowledge_docs": len(getattr(self.kb, "docs", []) or []),
                "routes": [{"key": k, "label": v} for k, v in SALES_ROUTE_LABELS.items()],
            }
