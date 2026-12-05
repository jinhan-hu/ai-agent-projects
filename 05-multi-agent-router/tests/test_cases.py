"""成功案例入库（四道闸）的测试。

    python tests/test_cases.py
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from router_agent.cases import (  # noqa: E402
    DAILY_SOFT_LIMIT,
    MIN_CONTENT_CHARS,
    STALE_DAYS,
    WARNING_TEXT,
    CaseStore,
    similarity,
)


def _good_case(store: CaseStore, user: str = "u-a", sid: str = "s-1", **kw):
    base = dict(
        user_id=user,
        session_id=sid,
        scene="制造业客户，年采购 500 万，采购负责人姓李",
        problem="客户嫌报价高，卡在价格谈判阶段，要求降价 20%",
        solution="拆成三期交付，首期只上核心模块，把首年投入压低到 180 万",
        result="签约，首期 180 万，后续两期按里程碑付款",
    )
    base.update(kw)
    return store.submit(**base)


# ══════════════════════ ① 结构校验 ══════════════════════

def test_reject_missing_field():
    s = CaseStore()
    r = s.submit("u-a", "s-1", scene="有场景", problem="有问题", solution="", result="有结果")
    assert not r.accepted and "solution" in r.reason, r.reason
    assert len(s) == 0


def test_reject_all_empty():
    s = CaseStore()
    r = s.submit("u-a", "s-1", "", "", "", "")
    assert not r.accepted and len(s) == 0


# ══════════════════════ ④ 提交前警告 ══════════════════════

def test_warn_on_first_submission():
    """★ 首次提交必须弹警告（教育一次）。"""
    s = CaseStore()
    r = _good_case(s)                       # confirmed 默认 False
    assert r.should_warn and not r.accepted, r.to_dict()
    assert "首次提交" in r.reason
    assert WARNING_TEXT.split("\n")[0][:10] in r.warning
    assert len(s) == 0, "警告时不该写入"


def test_no_warn_after_confirm():
    """确认后能写入，且不再弹。"""
    s = CaseStore()
    r = _good_case(s, confirmed=True)
    assert r.accepted and r.case is not None
    assert len(s) == 1


def test_warn_on_short_content():
    """★ 描述过短 → 弹警告。"""
    s = CaseStore()
    _good_case(s, confirmed=True)            # 先让用户不是"首次"
    r = s.submit("u-a", "s-2", "短", "短", "短", "短")
    assert r.should_warn and "过短" in r.reason, r.to_dict()


def test_warn_on_daily_limit():
    """★ 当天提交超过阈值 → 弹警告。"""
    s = CaseStore()
    base = "场景描述足够长" + "x" * MIN_CONTENT_CHARS
    for i in range(DAILY_SOFT_LIMIT):
        r = s.submit("u-a", f"s-{i}", base, f"问题{i}", f"解法{i}", f"结果{i}", confirmed=True)
        assert r.accepted, r.reason
    assert s.today_count("u-a") == DAILY_SOFT_LIMIT

    r = s.submit("u-a", "s-99", base, "新问题", "新解法", "新结果", confirmed=True)
    assert r.accepted, "confirmed=True 时仍应写入"
    # 但 check_warn 应该报告"今日已提交"
    warn, why = s.check_warn("u-a", base, "x", "y", "z")
    assert warn and "今日已提交" in why, why


def test_no_warn_for_other_user():
    """★ 警告是**按用户**判断的 —— A 提交过不代表 B 不用提醒。"""
    s = CaseStore()
    _good_case(s, user="u-a", confirmed=True)
    warn, why = s.check_warn("u-a", "场景" * 30, "问题" * 10, "解法" * 10, "结果" * 10)
    assert not warn, why
    warn_b, why_b = s.check_warn("u-b", "场景" * 30, "问题" * 10, "解法" * 10, "结果" * 10)
    assert warn_b and "首次提交" in why_b, why_b


# ══════════════════════ ① 去重 ══════════════════════

def test_dedup_merges_instead_of_duplicating():
    """★ 高度相似的案例不新增，只合并。"""
    s = CaseStore()
    r1 = _good_case(s, confirmed=True)
    assert r1.accepted and len(s) == 1

    # 同一内容换个人提交
    r2 = _good_case(s, user="u-b", sid="s-2", confirmed=True)
    assert r2.accepted
    assert len(s) == 1, "相似案例不该新增"
    assert r2.merged_into == r1.case.case_id
    assert "相似" in r2.reason


def test_dedup_keeps_distinct_cases():
    """★ 不同案例必须都留下。"""
    s = CaseStore()
    _good_case(s, confirmed=True)
    r2 = s.submit(
        "u-b", "s-2",
        "零售客户，连锁门店 30 家，想做会员复购",
        "客户担心系统上线影响门店日常收银",
        "先在两门店试点两周，只跑会员模块，确认平稳后再铺开",
        "试点通过，30 家门店分三批上线，三个月完成",
        confirmed=True,
    )
    assert r2.accepted and r2.case is not None
    assert len(s) == 2


def test_similarity_bounds():
    assert similarity("同一段文字内容", "同一段文字内容") == 1.0
    assert similarity("完全不相关的两个说法", "abcdefg hijklmn") < 0.2


# ══════════════════════ ② 可追溯 ══════════════════════

def test_traceability_fields():
    """★ 每条案例必须能回答：谁写的、什么时候、基于哪次对话。"""
    s = CaseStore()
    r = _good_case(s, user="u-zhang", sid="sess-abc", confirmed=True)
    c = r.case
    assert c.user_id == "u-zhang"
    assert c.session_id == "sess-abc"
    assert c.created_at.endswith("Z") and "T" in c.created_at
    d = c.to_dict()
    for k in ("user_id", "session_id", "created_at"):
        assert k in d and d[k]
    assert s.by_user("u-zhang") and len(s.by_user("u-zhang")) == 1


# ══════════════════════ ③ 使用反馈降权 ══════════════════════

def test_record_hit():
    s = CaseStore()
    r = _good_case(s, confirmed=True)
    cid = r.case.case_id
    s.record_hit(cid)
    s.record_hit(cid, followed_up=True)
    c = next(c for c in s.all_cases() if c.case_id == cid)
    assert c.hit_count == 2 and c.followup_count == 1


def test_stale_case_weight_drops():
    """★ 从没被命中过的老案例 → 降权。"""
    s = CaseStore()
    r = _good_case(s, confirmed=True, now="2026-01-01T00:00:00Z")
    assert r.accepted
    # 90 天后重算
    s.recompute_weights("2026-04-01T00:00:00Z")
    c = next(iter(s.all_cases()))
    assert c.weight < 1.0, c.weight
    assert c.hit_count == 0


def test_hit_case_keeps_weight():
    """★ 被命中过的案例不因年龄降权。"""
    s = CaseStore()
    r = _good_case(s, confirmed=True, now="2026-01-01T00:00:00Z")
    s.record_hit(r.case.case_id)
    s.recompute_weights("2026-04-01T00:00:00Z")
    c = next(iter(s.all_cases()))
    assert c.weight == 1.0, c.weight


def test_high_followup_case_drops():
    """★ 命中了但用户总追问 → 说明这条案例没用 → 降权。"""
    s = CaseStore()
    r = _good_case(s, confirmed=True)
    cid = r.case.case_id
    for _ in range(4):
        s.record_hit(cid, followed_up=True)
    s.recompute_weights()
    c = next(iter(s.all_cases()))
    assert c.weight < 1.0, c.weight


def test_low_weight_ranks_lower():
    """★ 降权后检索排名要下降（这是降权的意义）。"""
    s = CaseStore()
    r = _good_case(s, confirmed=True, now="2026-01-01T00:00:00Z")
    cid = r.case.case_id
    s.recompute_weights("2026-06-01T00:00:00Z")   # 老案例降权
    assert s.all_cases()[0].weight < 1.0

    hits = s.search("客户嫌报价高，卡在价格谈判", k=3)
    assert hits and hits[0][0].case_id == cid
    assert hits[0][1] < 1.0, "分应被权重拉低"


# ══════════════════════ 综合 ══════════════════════

def test_stats():
    s = CaseStore()
    _good_case(s, confirmed=True)
    st = s.stats()
    assert st["cases"] == 1 and st["users"] == 1 and st["never_hit"] == 1


def test_full_flow():
    """★ 完整流程：首次提交 → 警告 → 确认 → 入库 → 命中 → 降权。"""
    s = CaseStore()

    # 1) 首次 → 警告，不写入
    r1 = _good_case(s, user="u-li", sid="sess-42")
    assert r1.should_warn and not r1.accepted and len(s) == 0

    # 2) 确认 → 写入
    r2 = _good_case(s, user="u-li", sid="sess-42", confirmed=True)
    assert r2.accepted and len(s) == 1
    assert r2.case.user_id == "u-li" and r2.case.session_id == "sess-42"

    # 3) 另一个人提交相似案例 → 合并，不新增
    r3 = _good_case(s, user="u-wang", sid="sess-77", confirmed=True)
    assert r3.merged_into == r2.case.case_id and len(s) == 1

    # 4) 命中一次
    s.record_hit(r2.case.case_id)
    assert s.all_cases()[0].hit_count == 1

    # 5) 检索能命中
    hits = s.search("报价高 价格谈判", k=3)
    assert hits and hits[0][0].case_id == r2.case.case_id

    # 6) 统计
    st = s.stats()
    assert st["cases"] == 1 and st["users"] == 1 and st["total_hits"] == 1


if __name__ == "__main__":
    import traceback

    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    ok = 0
    print("=" * 60)
    print(f"成功案例入库（四道闸）· {len(tests)} 个测试")
    print("=" * 60)
    for name, fn in tests:
        try:
            fn()
            ok += 1
            print(f"  ✅ {name}")
        except AssertionError as e:
            print(f"  ❌ {name}: {e}")
        except Exception as e:  # noqa: BLE001
            print(f"  💥 {name}: {type(e).__name__}: {e}")
            traceback.print_exc()
    print("=" * 60)
    print(f"通过 {ok} / {len(tests)}")
    sys.exit(0 if ok == len(tests) else 1)
