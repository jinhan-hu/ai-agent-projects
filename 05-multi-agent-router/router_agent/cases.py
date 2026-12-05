"""成功案例入库：四道闸。

    from router_agent import CaseStore

    store = CaseStore()
    r = store.submit(
        user_id="u-zhang", session_id="s-001",
        scene="制造业客户，年采购 500 万",
        problem="客户嫌报价高，卡在价格谈判",
        solution="拆成三期交付，首期只上核心模块，降低首年投入",
        result="签约，首期 180 万",
    )
    # r.should_warn → 第一次提交会提醒
    # 用户确认后再提交：store.submit(..., confirmed=True)

★ 为什么要四道闸
    知识库是**共享**的（所有销售都能搜到）。一个人写假的，会污染所有人的检索结果。
    但**不搞人工事前审批** —— 因为那是把所有人当贼，成本高且阻碍分享。
    改用「信任 + 事后追责」：

        ① 结构校验 + 去重      —— 挡住"敷衍"和"重复"
        ② 可追溯               —— 谁/何时/基于哪次对话，能回放验证
        ③ 使用反馈降权          —— 从没被命中过 → 自动降权，不靠人审
        ④ 提交前警告            —— ★ 在**动作前**提醒后果（用户提出）

★ 关于第 ④ 道闸的措辞
    必须用**利益语言**，不能用技术语言：
      ✗ 「污染知识库、降低决策精度」 → 销售无感（"关我什么事"）
      ✓ 「会混进你下次的搜索结果，你会照着错的方案去谈客户」 → 有感
    并且**不每次弹**（会警告疲劳），只在四个疑点条件触发。

★ 已知风险
    公地悲剧：单条假案例对个人几乎无感，累积才拉低整体检索质量。
    缓解靠 ②③（可追溯 + 自动降权），而不是事前审批。
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

# ══════════════════════ 常量 ══════════════════════

REQUIRED_FIELDS = ("scene", "problem", "solution", "result")

#: 描述太短 → 大概率是敷衍（触发警告 + 降低去重容忍度）
MIN_CONTENT_CHARS = 50

#: 同一天提交超过这个数 → 可能是凑数（触发警告）
DAILY_SOFT_LIMIT = 5

#: 去重阈值（字符 bigram 的 Jaccard）
DEDUP_THRESHOLD = 0.72

#: 案例创建超过这么多天且一次都没被命中 → 降权
STALE_DAYS = 30

#: 降权后的权重
STALE_WEIGHT = 0.4

#: 追问率超过这个值 → 说明这条案例帮不上忙 → 降权
FOLLOWUP_RATIO_THRESHOLD = 0.5
FOLLOWUP_WEIGHT = 0.6

#: ④ 提交前警告的文案（利益语言，不是技术语言）
WARNING_TEXT = (
    "这条案例会进入共享知识库，其他人也能搜到。\n"
    "如果掺了水分，它也会混进**你下次的搜索结果**里 —— "
    "那时候你会照着一条错的方案去谈客户。\n"
    "写真的，对你也是保护。"
)

WARNING_TITLE = "提交前确认"


# ══════════════════════ 数据结构 ══════════════════════

@dataclass
class Case:
    """一条成功案例。

    ★ `user_id` / `session_id` / `created_at` 就是「第 ② 道闸：可追溯」的载体 ——
      任何一条进库的案例，都能回答"谁写的、什么时候、基于哪次对话"。
    """

    case_id: str
    user_id: str
    session_id: str
    created_at: str
    scene: str
    problem: str
    solution: str
    result: str
    # ---- 使用反馈（第 ③ 道闸：自动降权）----
    hit_count: int = 0
    followup_count: int = 0
    weight: float = 1.0
    tag: str = ""

    def text(self) -> str:
        return f"{self.scene} {self.problem} {self.solution} {self.result}"

    def content_chars(self) -> int:
        return len(re.sub(r"\s+", "", self.text()))

    def to_dict(self) -> dict:
        return {
            "case_id": self.case_id,
            "user_id": self.user_id,
            "session_id": self.session_id,
            "created_at": self.created_at,
            "scene": self.scene,
            "problem": self.problem,
            "solution": self.solution,
            "result": self.result,
            "hit_count": self.hit_count,
            "followup_count": self.followup_count,
            "weight": round(self.weight, 4),
            "tag": self.tag,
        }


@dataclass
class SubmitResult:
    """提交结果。三种结局：

        ① 拒绝       accepted=False, reason=...
        ② 需要确认    accepted=False, should_warn=True（把 warning 弹给用户）
        ③ 接受       accepted=True, case=...
    """

    accepted: bool
    case: Case | None = None
    reason: str = ""
    should_warn: bool = False
    warning: str = ""
    merged_into: str = ""
    duplicate_of: str = ""

    def to_dict(self) -> dict:
        return {
            "accepted": self.accepted,
            "case": self.case.to_dict() if self.case else None,
            "reason": self.reason,
            "should_warn": self.should_warn,
            "warning": self.warning,
            "merged_into": self.merged_into,
            "duplicate_of": self.duplicate_of,
        }


# ══════════════════════ 工具函数 ══════════════════════

def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _bigrams(text: str) -> set[str]:
    """字符 bigram 集合（中文无需分词，对短文本够用）。"""
    t = re.sub(r"\s+", "", text or "")
    if len(t) < 2:
        return {t} if t else set()
    return {t[i : i + 2] for i in range(len(t) - 1)}


def similarity(a: str, b: str) -> float:
    """Jaccard 相似度（基于字符 bigram）。"""
    sa, sb = _bigrams(a), _bigrams(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def _make_case_id(user_id: str, session_id: str, text: str) -> str:
    h = hashlib.sha256(f"{user_id}|{session_id}|{text}".encode("utf-8")).hexdigest()
    return "case-" + h[:12]


# ══════════════════════ 主类 ══════════════════════

class CaseStore:
    """成功案例库。共享给所有用户，但每条案例都可追溯。"""

    def __init__(self, dedup_threshold: float = DEDUP_THRESHOLD) -> None:
        self.dedup_threshold = dedup_threshold
        self._cases: dict[str, Case] = {}          # case_id → Case
        self._by_day: dict[tuple[str, str], int] = {}   # (user_id, 日期) → 当天提交数
        self._seen_users: set[str] = set()

    # ---------- 查询 ----------
    def __len__(self) -> int:
        return len(self._cases)

    def all_cases(self) -> list[Case]:
        return list(self._cases.values())

    def by_user(self, user_id: str) -> list[Case]:
        return [c for c in self._cases.values() if c.user_id == user_id]

    def today_count(self, user_id: str, now: str | None = None) -> int:
        day = (now or _now_iso())[:10]
        return self._by_day.get((user_id, day), 0)

    def is_first_submission(self, user_id: str) -> bool:
        return user_id not in self._seen_users

    # ---------- ★ 第 ④ 道闸：判断要不要弹警告 ----------
    def check_warn(
        self,
        user_id: str,
        scene: str = "",
        problem: str = "",
        solution: str = "",
        result: str = "",
        now: str | None = None,
    ) -> tuple[bool, str]:
        """返回 (要不要弹警告, 触发了哪些条件)。

        ★ 四个条件，任一命中就弹 —— 但不是每次都弹（警告疲劳）。
        """
        hits: list[str] = []
        text = f"{scene}{problem}{solution}{result}"
        chars = len(re.sub(r"\s+", "", text))

        if self.is_first_submission(user_id):
            hits.append("首次提交")
        if 0 < chars < MIN_CONTENT_CHARS:
            hits.append(f"描述过短（{chars} 字 < {MIN_CONTENT_CHARS}）")
        if chars == 0:
            hits.append("内容为空")
        if self.today_count(user_id, now) >= DAILY_SOFT_LIMIT:
            hits.append(f"今日已提交 {self.today_count(user_id, now)} 条")

        return (bool(hits), "、".join(hits))

    # ---------- 提交 ----------
    def submit(
        self,
        user_id: str,
        session_id: str,
        scene: str,
        problem: str,
        solution: str,
        result: str,
        *,
        confirmed: bool = False,
        tag: str = "",
        now: str | None = None,
    ) -> SubmitResult:
        """提交一条案例。

        ★ `confirmed=False` 时，如果触发警告条件 → **不写入**，只返回 warning。
          用户确认后传 `confirmed=True` 再来一次。
        """
        now = now or _now_iso()

        # ── 第 ① 道闸：结构校验 ──
        fields = {"scene": scene, "problem": problem, "solution": solution, "result": result}
        missing = [k for k in REQUIRED_FIELDS if not str(fields[k] or "").strip()]
        if missing:
            return SubmitResult(
                accepted=False,
                reason=f"缺少必填字段：{', '.join(missing)}",
            )

        text = f"{scene} {problem} {solution} {result}"

        # ── 第 ① 道闸续：去重 ──
        best_id, best_sim = "", 0.0
        for c in self._cases.values():
            s = similarity(text, c.text())
            if s > best_sim:
                best_id, best_sim = c.case_id, s
        if best_sim >= self.dedup_threshold:
            # ★ 不新增，只累加一次"被提到"的计数（合并而不是复制）
            return SubmitResult(
                accepted=True,
                case=self._cases[best_id],
                reason=f"与已有案例高度相似（{best_sim:.0%}），已合并，未新增",
                merged_into=best_id,
                duplicate_of=best_id,
            )

        # ── 第 ④ 道闸：警告（未确认则先不写）──
        if not confirmed:
            warn, why = self.check_warn(user_id, scene, problem, solution, result, now)
            if warn:
                return SubmitResult(
                    accepted=False,
                    should_warn=True,
                    warning=f"{WARNING_TITLE}\n\n{WARNING_TEXT}\n\n（触发：{why}）",
                    reason=why,
                )

        # ── 写入（第 ② 道闸：可追溯）──
        case_id = _make_case_id(user_id, session_id, text)
        if case_id in self._cases:      # 同一会话重复提交同一条
            return SubmitResult(
                accepted=True,
                case=self._cases[case_id],
                reason="重复提交，返回已有案例",
                duplicate_of=case_id,
            )

        case = Case(
            case_id=case_id,
            user_id=user_id,
            session_id=session_id,
            created_at=now,
            scene=scene.strip(),
            problem=problem.strip(),
            solution=solution.strip(),
            result=result.strip(),
            tag=tag,
        )
        self._cases[case_id] = case
        day = now[:10]
        self._by_day[(user_id, day)] = self._by_day.get((user_id, day), 0) + 1
        self._seen_users.add(user_id)
        return SubmitResult(accepted=True, case=case, reason="已入库")

    # ---------- ★ 第 ③ 道闸：使用反馈 + 自动降权 ----------
    def record_hit(self, case_id: str, followed_up: bool = False) -> None:
        """记录一次"被检索命中"。

        `followed_up=True` 表示命中后用户又追问了 —— 说明这条案例没解决问题。
        """
        c = self._cases.get(case_id)
        if not c:
            return
        c.hit_count += 1
        if followed_up:
            c.followup_count += 1

    def recompute_weights(self, now: str | None = None) -> list[Case]:
        """重算所有案例的权重。

        两条降权规则：
          ① 创建超过 STALE_DAYS 天且 `hit_count == 0` → 从没帮上忙
          ② `followup_count / hit_count` 过高 → 命中了但没解决问题
        """
        now_dt = datetime.strptime((now or _now_iso())[:19], "%Y-%m-%dT%H:%M:%S")
        changed: list[Case] = []
        for c in self._cases.values():
            old = c.weight
            w = 1.0
            try:
                created = datetime.strptime(c.created_at[:19], "%Y-%m-%dT%H:%M:%S")
                age_days = (now_dt - created).days
            except ValueError:
                age_days = 0
            if c.hit_count == 0 and age_days >= STALE_DAYS:
                w *= STALE_WEIGHT
            if c.hit_count and c.followup_count / c.hit_count >= FOLLOWUP_RATIO_THRESHOLD:
                w *= FOLLOWUP_WEIGHT
            c.weight = round(w, 4)
            if abs(c.weight - old) > 1e-9:
                changed.append(c)
        return changed

    # ---------- 检索（供 demo 用；生产里会走 BM25）----------
    def search(self, query: str, k: int = 3) -> list[tuple[Case, float]]:
        """朴素检索：相似度 × 权重。★ 权重低的自然后排。"""
        scored = []
        for c in self._cases.values():
            s = similarity(query, c.text()) * c.weight
            if s > 0:
                scored.append((c, s))
        scored.sort(key=lambda x: (-x[1], x[0].created_at))
        return scored[:k]

    def stats(self) -> dict:
        total_hits = sum(c.hit_count for c in self._cases.values())
        zero_hit = sum(1 for c in self._cases.values() if c.hit_count == 0)
        return {
            "cases": len(self._cases),
            "users": len(self._seen_users),
            "total_hits": total_hits,
            "never_hit": zero_hit,
            "avg_weight": (
                round(sum(c.weight for c in self._cases.values()) / len(self._cases), 4)
                if self._cases
                else 0.0
            ),
        }
