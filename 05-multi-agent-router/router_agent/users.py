"""用户层：账户 + 密码哈希 + 会话。

    from router_agent import UserStore

    store = UserStore()
    u = store.register("zhang", "s3cret-pass")
    sess = store.login("zhang", "s3cret-pass")
    print(sess.user_id)      # 之后所有会话数据都按 user_id 隔离

★ 为什么要有这一层
    之前 Memory 是全局单例 —— 所有"销售"共用一个会话历史。
    但真实场景里：
        · 每个销售有**自己的账户**，看到的是**自己的对话和客户档案**
        · 而**知识库是所有销售共享的**（一个人学到的，别人也能搜到）
    所以必须区分三层（见 `05-待办清单.md` 的多用户设计）：

        全局层（共享）：知识库、成功案例库
        用户层（隔离）：账户、密码哈希、姓名、角色
        会话层（隔离）：对话历史、客户档案、当前任务

★ 安全上的三个选择
    ① 密码用 **PBKDF2-HMAC-SHA256 + 每人独立随机盐**，绝不明文存
    ② 迭代次数 100_000（够慢，挡住离线爆破；又不至于让登录卡顿）
    ③ 会话用 **secrets.token_hex** 生成，不用 uuid4（uuid4 可预测性虽低但非密码学级）

★ 已知局限（诚实记录）
    · 只在内存里，进程退出即失效 —— 生产要落 SQLite/Redis
    · 没有登录失败限流 —— 生产要加计数 + 锁定
    · 没有密码强度校验 —— 生产要加（但这里不装大而全）
    · 会话没有过期 —— 生产要加 TTL
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone

#: PBKDF2 迭代次数。够慢（挡离线爆破），又不至于让登录明显卡顿。
PBKDF2_ITERATIONS = 100_000

#: 盐长度（字节）
SALT_BYTES = 16

#: 会话 token 长度（字节 → 32 位十六进制字符串）
TOKEN_BYTES = 24

#: 合法角色
ROLES = ("sales", "manager", "admin")


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash_password(password: str, salt: bytes) -> str:
    """PBKDF2-HMAC-SHA256 → 十六进制字符串。"""
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return dk.hex()


@dataclass
class User:
    """一个账户。

    ★ 注意：`password_hash` 和 `salt` **永远不该出现在日志或 API 响应里** ——
      `public_dict()` 就是为了这个。
    """

    user_id: str
    username: str
    password_hash: str
    salt: str            # 十六进制
    role: str = "sales"
    display_name: str = ""
    created_at: str = ""
    active: bool = True

    def public_dict(self) -> dict:
        """可安全外发的字段（不含密码哈希和盐）。"""
        return {
            "user_id": self.user_id,
            "username": self.username,
            "role": self.role,
            "display_name": self.display_name or self.username,
            "created_at": self.created_at,
            "active": self.active,
        }


@dataclass
class Session:
    """登录后拿到的会话凭证。

    ★ `user_id` 是关键 —— 它决定了"能看到谁的数据"。
      所有会话层的数据（对话历史、客户档案）都按它隔离。
    """

    token: str
    user_id: str
    username: str
    role: str = "sales"
    created_at: str = ""
    meta: dict = field(default_factory=dict)

    def public_dict(self) -> dict:
        return {
            "token": self.token,
            "user_id": self.user_id,
            "username": self.username,
            "role": self.role,
            "created_at": self.created_at,
        }


class AuthError(Exception):
    """认证失败。★ 对外只说"用户名或密码错误"，不区分是哪一项错。"""


class UserStore:
    """内存里的用户表 + 会话表。

    ★ 为什么错误信息统一（不区分"用户不存在"和"密码错"）：
      如果区分，攻击者可以用它来枚举哪些用户名存在。
      这叫**用户枚举攻击**，是很常见的踩坑点。
    """

    def __init__(self) -> None:
        self._users: dict[str, User] = {}          # user_id → User
        self._by_name: dict[str, str] = {}          # username → user_id
        self._sessions: dict[str, Session] = {}     # token → Session
        self._next_uid = 1

    # ---------- 注册 ----------
    def register(
        self,
        username: str,
        password: str,
        *,
        role: str = "sales",
        display_name: str = "",
        now: str | None = None,
    ) -> User:
        """注册一个账户。用户名必须唯一。"""
        name = (username or "").strip()
        if not name:
            raise AuthError("用户名不能为空")
        if len(name) > 64:
            raise AuthError("用户名太长（最多 64 字符）")
        if not password or len(password) < 6:
            raise AuthError("密码至少 6 位")
        if role not in ROLES:
            raise AuthError(f"未知角色：{role}（可选 {', '.join(ROLES)}）")
        if name.lower() in {u.username.lower() for u in self._users.values()}:
            raise AuthError(f"用户名已被占用：{name}")

        salt = secrets.token_bytes(SALT_BYTES)
        uid = f"u-{self._next_uid:04d}"
        self._next_uid += 1

        user = User(
            user_id=uid,
            username=name,
            password_hash=_hash_password(password, salt),
            salt=salt.hex(),
            role=role,
            display_name=(display_name or name).strip(),
            created_at=now or _now_iso(),
        )
        self._users[uid] = user
        self._by_name[name.lower()] = uid
        return user

    # ---------- 登录 ----------
    def login(self, username: str, password: str, *, now: str | None = None) -> Session:
        """验证用户名 + 密码，返回会话。失败抛 AuthError。"""
        name = (username or "").strip().lower()
        uid = self._by_name.get(name)

        # ★ 即使用户不存在，也走一遍哈希计算 —— 避免"响应时间"泄露用户是否存在
        if uid is None:
            _hash_password(password or "", b"\x00" * SALT_BYTES)
            raise AuthError("用户名或密码错误")

        user = self._users[uid]
        if not user.active:
            raise AuthError("用户名或密码错误")

        expected = _hash_password(password or "", bytes.fromhex(user.salt))
        # ★ 用 compare_digest 做常量时间比较（防时序攻击）
        if not hmac.compare_digest(expected, user.password_hash):
            raise AuthError("用户名或密码错误")

        token = secrets.token_hex(TOKEN_BYTES)
        sess = Session(
            token=token,
            user_id=user.user_id,
            username=user.username,
            role=user.role,
            created_at=now or _now_iso(),
        )
        self._sessions[token] = sess
        return sess

    # ---------- 会话 ----------
    def verify(self, token: str) -> Session | None:
        """校验 token，返回会话（不存在或用户已禁用则 None）。"""
        sess = self._sessions.get(token or "")
        if sess is None:
            return None
        user = self._users.get(sess.user_id)
        if user is None or not user.active:
            return None
        return sess

    def logout(self, token: str) -> bool:
        return self._sessions.pop(token or "", None) is not None

    # ---------- 查询 ----------
    def get_user(self, user_id: str) -> User | None:
        return self._users.get(user_id)

    def get_by_name(self, username: str) -> User | None:
        uid = self._by_name.get((username or "").strip().lower())
        return self._users.get(uid) if uid else None

    def all_users(self) -> list[User]:
        return list(self._users.values())

    def deactivate(self, user_id: str) -> bool:
        """禁用账户。★ 同时让他现有的所有会话失效。"""
        u = self._users.get(user_id)
        if u is None:
            return False
        u.active = False
        for tok in [t for t, s in self._sessions.items() if s.user_id == user_id]:
            self._sessions.pop(tok, None)
        return True

    def __len__(self) -> int:
        return len(self._users)

    def session_count(self) -> int:
        return len(self._sessions)

    def stats(self) -> dict:
        by_role: dict[str, int] = {}
        for u in self._users.values():
            by_role[u.role] = by_role.get(u.role, 0) + 1
        return {
            "users": len(self._users),
            "active_users": sum(1 for u in self._users.values() if u.active),
            "sessions": len(self._sessions),
            "by_role": by_role,
        }


# ══════════════════════ 按用户隔离的存储 ══════════════════════

class PerUserStore:
    """按 `user_id` 隔离的键值存储。

    ★ 用途：对话历史、客户档案这类**私有数据**。
      和它相对的，是 `CaseStore` 那种**全局共享**的数据。

    ★ 关键设计：所有读写都必须带 `user_id`，且**不能跨用户访问**。
      这不是"约定"，是接口强制的 —— 没有 user_id 就调不了。
    """

    def __init__(self) -> None:
        self._data: dict[str, dict] = {}

    def get(self, user_id: str, key: str, default=None):
        return self._data.get(user_id, {}).get(key, default)

    def set(self, user_id: str, key: str, value) -> None:
        if not user_id:
            raise ValueError("user_id 不能为空 —— 数据必须归属到某个用户")
        self._data.setdefault(user_id, {})[key] = value

    def delete(self, user_id: str, key: str) -> bool:
        bucket = self._data.get(user_id)
        if bucket and key in bucket:
            del bucket[key]
            return True
        return False

    def keys(self, user_id: str) -> list[str]:
        return list(self._data.get(user_id, {}).keys())

    def clear_user(self, user_id: str) -> None:
        self._data.pop(user_id, None)

    def user_count(self) -> int:
        return len(self._data)
