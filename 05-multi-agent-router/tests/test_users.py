"""用户层（账户 + 密码 + 会话）的测试。

    python tests/test_users.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from router_agent.users import (  # noqa: E402
    PBKDF2_ITERATIONS,
    AuthError,
    PerUserStore,
    UserStore,
)


# ══════════════════════ 注册 ══════════════════════

def test_register_basic():
    s = UserStore()
    u = s.register("zhang", "s3cret-pass")
    assert u.user_id == "u-0001"
    assert u.username == "zhang"
    assert u.role == "sales"
    assert u.active is True
    assert len(s) == 1


def test_register_duplicate_name():
    s = UserStore()
    s.register("zhang", "s3cret-pass")
    try:
        s.register("zhang", "other-pass")
        assert False, "应该拒绝重名"
    except AuthError as e:
        assert "已被占用" in str(e)


def test_register_duplicate_case_insensitive():
    """★ 大小写不同也算重名（防止 Zhang / zhang 冒充）。"""
    s = UserStore()
    s.register("Zhang", "s3cret-pass")
    try:
        s.register("zhang", "other-pass")
        assert False
    except AuthError as e:
        assert "已被占用" in str(e)


def test_register_empty_username():
    s = UserStore()
    try:
        s.register("", "s3cret-pass")
        assert False
    except AuthError as e:
        assert "不能为空" in str(e)


def test_register_short_password():
    s = UserStore()
    try:
        s.register("li", "12345")
        assert False
    except AuthError as e:
        assert "至少 6 位" in str(e)


def test_register_bad_role():
    s = UserStore()
    try:
        s.register("wang", "s3cret-pass", role="god")
        assert False
    except AuthError as e:
        assert "未知角色" in str(e)


def test_register_valid_roles():
    s = UserStore()
    for i, r in enumerate(("sales", "manager", "admin")):
        u = s.register(f"user{i}", "s3cret-pass", role=r)
        assert u.role == r


# ══════════════════════ 密码安全 ══════════════════════

def test_password_never_stored_plaintext():
    """★★ 最关键的断言：明文密码不能出现在用户对象里的任何字段。"""
    s = UserStore()
    pw = "s3cret-pass-xyz"
    u = s.register("zhang", pw)
    assert pw not in u.password_hash
    assert pw not in u.salt
    assert pw not in str(u.public_dict())
    assert u.password_hash != pw


def test_salt_is_random_per_user():
    """★ 两个用同样密码的用户，哈希必须不同（因为盐不同）。"""
    s = UserStore()
    a = s.register("a", "same-password")
    b = s.register("b", "same-password")
    assert a.salt != b.salt
    assert a.password_hash != b.password_hash


def test_public_dict_excludes_secrets():
    s = UserStore()
    u = s.register("zhang", "s3cret-pass")
    d = u.public_dict()
    for k in ("password_hash", "salt"):
        assert k not in d
    for k in ("user_id", "username", "role"):
        assert k in d


def test_pbkdf2_iterations_is_reasonable():
    """★ 迭代次数不能太低（挡不住爆破）也不能太高（登录卡）。"""
    assert 50_000 <= PBKDF2_ITERATIONS <= 500_000


# ══════════════════════ 登录 ══════════════════════

def test_login_success():
    s = UserStore()
    s.register("zhang", "s3cret-pass")
    sess = s.login("zhang", "s3cret-pass")
    assert sess.user_id == "u-0001"
    assert sess.username == "zhang"
    assert len(sess.token) == 48        # 24 字节 → 48 个十六进制字符
    assert s.session_count() == 1


def test_login_wrong_password():
    s = UserStore()
    s.register("zhang", "s3cret-pass")
    try:
        s.login("zhang", "wrong-pass")
        assert False
    except AuthError as e:
        assert "用户名或密码错误" in str(e)


def test_login_unknown_user_same_message():
    """★★ 用户不存在和密码错误，**错误信息必须一样** —— 防用户枚举。"""
    s = UserStore()
    s.register("zhang", "s3cret-pass")
    msg1 = msg2 = ""
    try:
        s.login("zhang", "wrong")
    except AuthError as e:
        msg1 = str(e)
    try:
        s.login("nobody", "anything")
    except AuthError as e:
        msg2 = str(e)
    assert msg1 == msg2, f"信息不一致会泄露用户是否存在：{msg1!r} vs {msg2!r}"


def test_login_case_insensitive_username():
    s = UserStore()
    s.register("Zhang", "s3cret-pass")
    sess = s.login("zhang", "s3cret-pass")
    assert sess.username == "Zhang"


def test_login_token_unique_per_login():
    s = UserStore()
    s.register("zhang", "s3cret-pass")
    t1 = s.login("zhang", "s3cret-pass").token
    t2 = s.login("zhang", "s3cret-pass").token
    assert t1 != t2
    assert s.session_count() == 2


# ══════════════════════ 会话 ══════════════════════

def test_verify_session():
    s = UserStore()
    s.register("zhang", "s3cret-pass")
    sess = s.login("zhang", "s3cret-pass")
    got = s.verify(sess.token)
    assert got is not None and got.user_id == sess.user_id


def test_verify_bad_token():
    s = UserStore()
    assert s.verify("not-a-real-token") is None
    assert s.verify("") is None


def test_logout():
    s = UserStore()
    s.register("zhang", "s3cret-pass")
    sess = s.login("zhang", "s3cret-pass")
    assert s.logout(sess.token) is True
    assert s.verify(sess.token) is None
    assert s.logout(sess.token) is False    # 重复登出返回 False


# ══════════════════════ 禁用账户 ══════════════════════

def test_deactivate_invalidates_sessions():
    """★★ 禁用账户时，**他现有的所有会话必须同时失效** —— 否则等于没禁。"""
    s = UserStore()
    u = s.register("zhang", "s3cret-pass")
    sess = s.login("zhang", "s3cret-pass")
    assert s.verify(sess.token) is not None

    assert s.deactivate(u.user_id) is True
    assert s.verify(sess.token) is None, "禁用后旧会话仍然有效"
    assert s.session_count() == 0


def test_deactivated_user_cannot_login():
    s = UserStore()
    u = s.register("zhang", "s3cret-pass")
    s.deactivate(u.user_id)
    try:
        s.login("zhang", "s3cret-pass")
        assert False
    except AuthError:
        pass


# ══════════════════════ PerUserStore（隔离） ══════════════════════

def test_per_user_isolation():
    """★★ 核心断言：A 写的数据，B 读不到。"""
    st = PerUserStore()
    st.set("u-0001", "history", ["A 的第一句话"])
    st.set("u-0002", "history", ["B 的第一句话"])

    assert st.get("u-0001", "history") == ["A 的第一句话"]
    assert st.get("u-0002", "history") == ["B 的第一句话"]
    assert st.get("u-0003", "history") is None


def test_per_user_requires_user_id():
    st = PerUserStore()
    try:
        st.set("", "k", "v")
        assert False
    except ValueError as e:
        assert "user_id" in str(e)


def test_per_user_keys_and_clear():
    st = PerUserStore()
    st.set("u-0001", "a", 1)
    st.set("u-0001", "b", 2)
    st.set("u-0002", "c", 3)
    assert sorted(st.keys("u-0001")) == ["a", "b"]
    st.clear_user("u-0001")
    assert st.keys("u-0001") == []
    assert st.keys("u-0002") == ["c"]
    assert st.user_count() == 1


def test_per_user_delete():
    st = PerUserStore()
    st.set("u-0001", "k", "v")
    assert st.delete("u-0001", "k") is True
    assert st.delete("u-0001", "k") is False
    assert st.get("u-0001", "k") is None


# ══════════════════════ 端到端 ══════════════════════

def test_full_flow():
    """注册 → 登录 → 用 token 取用户 → 会话数据隔离 → 登出。"""
    s = UserStore()
    isolated = PerUserStore()

    # 1) 两个销售注册
    a = s.register("zhang", "pass-zhang", display_name="张销售")
    b = s.register("li", "pass-li", display_name="李销售")
    assert a.user_id != b.user_id

    # 2) 各自登录
    sa = s.login("zhang", "pass-zhang")
    sb = s.login("li", "pass-li")

    # 3) token → 会话 → user
    assert s.verify(sa.token).user_id == a.user_id
    assert s.verify(sb.token).user_id == b.user_id

    # 4) 会话数据隔离
    isolated.set(sa.user_id, "current_ticket", "工单-A")
    isolated.set(sb.user_id, "current_ticket", "工单-B")
    assert isolated.get(sa.user_id, "current_ticket") == "工单-A"
    assert isolated.get(sb.user_id, "current_ticket") == "工单-B"

    # 5) 登出 A，B 不受影响
    s.logout(sa.token)
    assert s.verify(sa.token) is None
    assert s.verify(sb.token) is not None

    # 6) 统计
    st = s.stats()
    assert st["users"] == 2 and st["active_users"] == 2 and st["sessions"] == 1


if __name__ == "__main__":
    import traceback

    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    ok = 0
    print("=" * 60)
    print(f"用户层（账户 / 密码 / 会话）· {len(tests)} 个测试")
    print("=" * 60)
    for name, fn in tests:
        try:
            fn()
            ok += 1
            print(f"  OK {name}")
        except AssertionError as e:
            print(f"  FAIL {name}: {e}")
        except Exception as e:  # noqa: BLE001
            print(f"  ERROR {name}: {type(e).__name__}: {e}")
            traceback.print_exc()
    print("=" * 60)
    print(f"通过 {ok} / {len(tests)}")
    sys.exit(0 if ok == len(tests) else 1)
