"""成功案例入库演示（四道闸）。

    python examples/demo_cases.py

★ 这个 demo 讲的不是"功能能用"，是**一道具体的设计取舍**：
    知识库共享给所有销售 → 一个人写假的会污染所有人
    但**不搞人工事前审批**（成本高、把用户当贼、阻碍分享）
    改用「信任用户 + 事后追责」的四道自动闸：

        ① 结构校验 + 去重      挡敷衍、挡重复
        ② 可追溯               谁 / 何时 / 基于哪次对话
        ③ 使用反馈降权          从没被命中 → 自动降权
        ④ 提交前警告            ★ 在动作前提醒后果（利益语言）

★ 本 demo 会演完整流程：
    首次提交（弹警告）→ 确认入库 → 另一个人提交相似案例（合并）
    → 命中 → 追问过多（降权）→ 老案例从没命中（降权）→ 检索排名变化
"""
from __future__ import annotations

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from router_agent import CaseStore  # noqa: E402


def hr(title: str) -> None:
    print(f"\n{'─' * 74}\n{title}\n{'─' * 74}")


def show(label: str, r) -> None:
    mark = "✅ 入库" if (r.accepted and r.case) else ("⚠ 需要确认" if r.should_warn else "❌ 拒绝")
    print(f"  {label:<26} {mark}")
    if r.reason:
        print(f"    理由：{r.reason}")
    if r.merged_into:
        print(f"    合并到：{r.merged_into}")


def main() -> int:
    print("=" * 74)
    print("成功案例入库 · 四道闸演示")
    print("=" * 74)
    store = CaseStore()

    # ───────── 第 ①/②/④ 道闸 ─────────
    hr("【1】首次提交：结构校验通过，但触发第 ④ 道闸（警告）")
    r = store.submit(
        user_id="u-zhang", session_id="sess-001",
        scene="制造业客户，年采购 500 万，采购负责人姓李",
        problem="客户嫌报价高，卡在价格谈判阶段，要求降价 20%",
        solution="拆成三期交付，首期只上核心模块，把首年投入压到 180 万",
        result="签约，首期 180 万，后续按里程碑付款",
    )
    show("首次提交（未确认）", r)
    print(f"\n  ★ 仓库里现在有 {len(store)} 条 —— 警告时**不写入**")
    print("\n  ── 弹给用户的文案 ──")
    for line in r.warning.split("\n"):
        print(f"  │ {line}")

    hr("【2】用户确认后，正式入库")
    r = store.submit(
        user_id="u-zhang", session_id="sess-001",
        scene="制造业客户，年采购 500 万，采购负责人姓李",
        problem="客户嫌报价高，卡在价格谈判阶段，要求降价 20%",
        solution="拆成三期交付，首期只上核心模块，把首年投入压到 180 万",
        result="签约，首期 180 万，后续按里程碑付款",
        confirmed=True,
    )
    show("确认提交", r)
    c1 = r.case
    print(f"\n  ★ 可追溯字段（第 ② 道闸）：")
    print(f"     谁写的      → {c1.user_id}")
    print(f"     基于哪次对话 → {c1.session_id}")
    print(f"     什么时候    → {c1.created_at}")

    hr("【3】缺少字段 → 被第 ① 道闸拒绝")
    r = store.submit("u-li", "sess-002", "有场景", "有问题", "", "有结果")
    show("缺 solution", r)

    hr("【4】另一个人提交高度相似的案例 → 合并，不新增")
    r = store.submit(
        user_id="u-wang", session_id="sess-777",
        scene="制造业客户，年采购 500 万，采购负责人姓李",
        problem="客户嫌报价高，卡在价格谈判阶段，要求降价 20%",
        solution="拆成三期交付，首期只上核心模块，把首年投入压到 180 万",
        result="签约，首期 180 万，后续按里程碑付款",
        confirmed=True,
    )
    show("u-wang 提交相似案例", r)
    print(f"\n  ★ 仓库里还是 {len(store)} 条 —— 重复内容不会撑大知识库")

    hr("【5】再提交一条完全不同的案例（应保留）")
    r = store.submit(
        user_id="u-li", session_id="sess-003",
        scene="零售客户，连锁 30 家门店，想做会员复购",
        problem="客户担心上线影响门店日常收银，怕店员抵触",
        solution="先在两门店试点两周，只跑会员模块，平稳后再铺开",
        result="试点通过，30 家门店分三批上线，三个月完成",
        confirmed=True,
    )
    show("u-li 提交新案例", r)
    print(f"\n  ★ 仓库里现在 {len(store)} 条")

    hr("【6】★ 第 ③ 道闸：使用反馈降权")
    s = store.stats()
    print(f"  当前：{s}")

    # 案例 A：被命中 4 次，但 3 次用户追问了 → 说明没解决问题
    store.record_hit(c1.case_id, followed_up=True)
    store.record_hit(c1.case_id, followed_up=True)
    store.record_hit(c1.case_id, followed_up=True)
    store.record_hit(c1.case_id, followed_up=False)
    # 案例 B：一次都没被命中
    c2 = [c for c in store.all_cases() if c.case_id != c1.case_id][0]

    print(f"\n  案例 A（制造业）：命中 4 次，其中 3 次追问 → 追问率 75%")
    print(f"  案例 B（零售）  ：命中 0 次")
    changed = store.recompute_weights()
    print(f"\n  重算权重后发生变化的有 {len(changed)} 条：")
    for c in store.all_cases():
        print(f"    {c.case_id}  命中{c.hit_count} 追问{c.followup_count}  权重 {c.weight}")

    hr("【7】★ 降权的意义：检索排名会变")
    q = "客户嫌报价高，价格谈判，怎么降价"
    print(f"  查询：{q}")
    for i, (c, score) in enumerate(store.search(q, k=3), 1):
        tag = "（权重被拉低）" if c.weight < 1.0 else ""
        print(f"    {i}. {c.scene[:18]}…  分={score:.3f}  权重={c.weight} {tag}")

    hr("【8】汇总")
    s = store.stats()
    print(f"  案例数        {s['cases']}")
    print(f"  提交过的用户  {s['users']}")
    print(f"  总命中次数    {s['total_hits']}")
    print(f"  从没被命中    {s['never_hit']}")
    print(f"  平均权重      {s['avg_weight']}")

    print(f"\n{'=' * 74}")
    print("三个可带走的结论：")
    print("  ① ★ 四道闸里**三道是代码**（结构/追溯/降权），只有警告需要用户看一眼")
    print("  ② ★★ 警告用「你会被自己写的假案例坑」而不是「污染知识库」—— 利益语言才有感")
    print("  ③ ★ 降权让「没人用的案例」自动沉底，不需要任何人去审核")
    print("=" * 74)
    return 0


if __name__ == "__main__":
    sys.exit(main())
