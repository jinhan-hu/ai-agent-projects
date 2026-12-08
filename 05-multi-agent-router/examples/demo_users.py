"""多用户演示：账户登录 + 会话隔离 + 共享知识库。

    python examples/demo_users.py

★ 这个 demo 讲的是**三层数据的边界**：
    之前 Memory 是全局单例 —— 所有"销售"共用一份会话历史。
    但真实场景必须区分：

        用户层（隔离）：账户、密码、会话
        会话层（隔离）：对话历史、客户档案
        ★ 全局层（共享）：知识库、成功案例

★ 演示什么
    ① 两个销售各自注册、登录
    ② 各自的会话数据**互不可见**
    ③ 但成功案例进的是**同一个共享库**（且带 user_id 可追溯）
    ④ 禁用账户 → 他现有的会话立即失效
"""
from __future__ import annotations

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from router_agent import AuthError, CaseStore, PerUserStore, UserStore  # noqa: E402


def hr(title: str) -> None:
    print(f"\n{'─' * 74}\n{title}\n{'─' * 74}")


def main() -> int:
    print("=" * 74)
    print("多用户演示：账户隔离 + 会话隔离 + 知识库共享")
    print("=" * 74)

    users = UserStore()
    sessions_data = PerUserStore()
    cases = CaseStore()

    # ───────── ① 注册 ─────────
    hr("【1】两个销售注册（密码用 PBKDF2 加盐哈希，绝不明文存）")
    zhang = users.register("zhang", "zhang-pass-2026", display_name="张销售")
    li = users.register("li", "li-pass-2026", display_name="李销售")
    for u in (zhang, li):
        print(f"  {u.user_id}  {u.username:<8} 角色={u.role}  显示名={u.display_name}")
    print(f"\n  ★ 存的哈希（前 24 位）：{zhang.password_hash[:24]}…")
    print(f"  ★ 盐：{zhang.salt}")
    print(f"  ★ 明文密码不在对象里（public_dict 也不含）：{zhang.public_dict()}")

    # ───────── ② 登录 ─────────
    hr("【2】各自登录，拿到会话 token")
    sa = users.login("zhang", "zhang-pass-2026")
    sb = users.login("li", "li-pass-2026")
    print(f"  张 → token {sa.token[:16]}…  user_id={sa.user_id}")
    print(f"  李 → token {sb.token[:16]}…  user_id={sb.user_id}")
    print(f"\n  ★ 两次登录的 token 不同（同一人再登录也会换新 token）")

    # ───────── ③ 会话隔离 ─────────
    hr("【3】★ 会话层隔离：各自的客户档案互不可见")
    sessions_data.set(sa.user_id, "current_customer", "华东制造 · 张总")
    sessions_data.set(sa.user_id, "history", ["问：报价能不能降 20%", "答：拆三期交付"])
    sessions_data.set(sb.user_id, "current_customer", "连锁零售 · 李店长")
    sessions_data.set(sb.user_id, "history", ["问：会员系统怎么对接"])

    print(f"  张看到自己的客户：{sessions_data.get(sa.user_id, 'current_customer')}")
    print(f"  李看到自己的客户：{sessions_data.get(sb.user_id, 'current_customer')}")
    print(f"  ★ 张的 history 长度：{len(sessions_data.get(sa.user_id, 'history'))}")
    print(f"  ★ 李的 history 长度：{len(sessions_data.get(sb.user_id, 'history'))}")
    print(f"\n  ⚠ 诚实说明：PerUserStore 本身**不验证权限** —— 它只是 key-value。")
    print(f"    如果调用方直接传别人的 user_id，是能读到的：")
    print(f"    sessions_data.get('{sb.user_id}') → {sessions_data.get('current_customer', sb.user_id) or sessions_data.get(sb.user_id, 'current_customer')}")
    print(f"    ★ 所以隔离的真正保证是：**服务端必须先 verify(token) → 拿到 user_id**，")
    print(f"    ★ 而不是把客户端传来的 user_id 直接用。")

    # ───────── ④ 知识库共享 ─────────
    hr("【4】★★ 全局层共享：成功案例进同一个库，但带 user_id 可追溯")
    r1 = cases.submit(
        sa.user_id, "sess-001",
        scene="制造业客户，年采购 500 万，卡在价格谈判",
        problem="客户要求降价 20%，否则换供应商",
        solution="拆三期交付，首期只上核心模块，首年投入压到 180 万",
        result="签约，首期 180 万，后续按里程碑付款",
        confirmed=True,
    )
    print(f"  张提交 → {'入库' if r1.accepted else '被拒'}：{r1.reason}")
    if r1.case:
        print(f"    user_id={r1.case.user_id}  session_id={r1.case.session_id}")

    r2 = cases.submit(
        sb.user_id, "sess-002",
        scene="零售连锁 30 家门店，想做会员复购",
        problem="担心上线影响门店收银，店员抵触",
        solution="先两店试点两周，只跑会员模块，平稳后铺开",
        result="试点通过，30 家店分三批上线，三个月完成",
        confirmed=True,
    )
    print(f"  李提交 → {'入库' if r2.accepted else '被拒'}：{r2.reason}")

    print(f"\n  ★ 共享库里现在有 {len(cases)} 条（两个人的都在）")
    for c in cases.all_cases():
        who = users.get_user(c.user_id)
        print(f"    {c.case_id}  由 {who.display_name if who else c.user_id} 提交  "
              f"「{c.scene[:18]}…」")
    print(f"\n  ★ 但每条都能追溯到人：这就是「共享 + 可追溯」")

    # ───────── ⑤ 检索（共享）─────────
    hr("【5】李能搜到张写的案例（因为知识库共享）")
    q = "客户嫌价格高，怎么谈"
    hits = cases.search(q, k=2)
    for i, (c, s) in enumerate(hits, 1):
        who = users.get_user(c.user_id)
        print(f"  {i}. 分={s:.3f}  来自 {who.display_name if who else '?'}  "
              f"「{c.scene[:20]}…」")

    # ───────── ⑥ 禁用账户 ─────────
    hr("【6】★ 禁用李的账户 → 他现有会话立即失效")
    print(f"  禁用前：李的 token 有效？{users.verify(sb.token) is not None}")
    users.deactivate(li.user_id)
    print(f"  禁用后：李的 token 有效？{users.verify(sb.token) is not None}")
    print(f"  禁用后：李还能登录吗？", end=" ")
    try:
        users.login("li", "li-pass-2026")
        print("能（❌ 不该能）")
    except AuthError as e:
        print(f"不能 ✅（{e}）")
    print(f"\n  ★ 张不受影响：他的 token 仍有效？{users.verify(sa.token) is not None}")

    # ───────── ⑦ 汇总 ─────────
    hr("【7】汇总")
    st = users.stats()
    print(f"  用户数      {st['users']}（活跃 {st['active_users']}）")
    print(f"  角色分布    {st['by_role']}")
    print(f"  当前会话    {st['sessions']}")
    print(f"  共享案例    {len(cases)} 条，来自 {cases.stats()['users']} 个用户")
    print(f"  有会话数据的用户  {sessions_data.user_count()}")

    print(f"\n{'=' * 74}")
    print("三个可带走的结论：")
    print("  ① ★ 三层边界：账户/会话**隔离**，知识库**共享** —— 但共享的每条都可追溯到人")
    print("  ② ★★ 禁用账户必须同时让旧会话失效，否则等于没禁")
    print("  ③ ★ 登录失败不区分「用户不存在」和「密码错」—— 防用户枚举")
    print("=" * 74)
    return 0


if __name__ == "__main__":
    sys.exit(main())
