"""阶段状态机纯函数契约测试（T016）。

覆盖初始状态、start/advance/modify 正常与非法分支、幂等重放、revision 冲突、
归一化与不变量修复、消息批量失效标记。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest  # noqa: E402

from errors import InvalidInputError, ResourceConflictError  # noqa: E402
from prompts.stages import STAGE_IDS  # noqa: E402
from services import stage_state as ss  # noqa: E402


def state_at(stage_id: str, **over) -> dict:
    """构造一个合法的阶段状态（位于 stage_id，且之前阶段均已完成）。"""
    idx = STAGE_IDS.index(stage_id)
    base = {
        "current_stage": stage_id,
        "done_stages": list(STAGE_IDS[:idx]) if over.get("current_in_done", False) else [],
        "invalidated_stages": [],
        "skipped_stages": [],
        "intro_shown": False,
        "exported_current": False,
        "revision": 5,
    }
    if over.get("current_in_done"):
        base["done_stages"] = list(STAGE_IDS[:idx + 1])
    base.update({k: v for k, v in over.items() if k != "current_in_done"})
    return base


def test_initial_state_shape():
    s = ss.initial_state()
    assert s == {
        "current_stage": "阶段0",
        "done_stages": [],
        "invalidated_stages": [],
        "skipped_stages": [],
        "intro_shown": False,
        "exported_current": False,
        "revision": 0,
    }
    s["done_stages"].append("x")
    assert ss.initial_state()["done_stages"] == []


def test_stage_navigation_helpers():
    assert ss.stage_index("阶段0") == 0
    assert ss.stage_index("阶段6") == 10
    assert ss.next_stage_of("阶段0") == "阶段1A"
    assert ss.next_stage_of("阶段5B") == "阶段6"
    assert ss.next_stage_of("阶段6") is None
    assert ss.next_stage_of("不存在") is None
    with pytest.raises(InvalidInputError):
        ss.stage_index("不存在")


def test_start_normal_and_idempotent():
    st = state_at("阶段0")
    new, changed = ss.apply_action(st, "start", revision=5)
    assert changed and new["intro_shown"] is True and new["revision"] == 6
    assert st["intro_shown"] is False  # 不修改入参
    # 幂等重放不校验 revision、不变更
    again, changed2 = ss.apply_action(new, "start", revision=999)
    assert changed2 is False and again == new


def test_start_revision_conflict():
    st = state_at("阶段0")
    with pytest.raises(ResourceConflictError):
        ss.apply_action(st, "start", revision=4)


def test_advance_requires_intro_and_export_and_next():
    st = state_at("阶段1B")
    with pytest.raises(InvalidInputError) as e1:
        ss.apply_action(st, "advance", revision=5, from_stage="阶段1B")
    assert "开始本阶段对话" in str(e1.value.detail)
    st2 = state_at("阶段1B", intro_shown=True)
    with pytest.raises(InvalidInputError) as e2:
        ss.apply_action(st2, "advance", revision=5, from_stage="阶段1B")
    assert "尚未导出结束" in str(e2.value.detail)
    st6 = state_at("阶段6", intro_shown=True, exported_current=True)
    with pytest.raises(InvalidInputError) as e3:
        ss.apply_action(st6, "advance", revision=5, from_stage="阶段6")
    assert "最终阶段" in str(e3.value.detail)


def test_advance_normal_clears_invalidated_next_and_keeps_suffix():
    st = state_at(
        "阶段1B",
        done_stages=["阶段0", "阶段1A"],
        invalidated_stages=list(STAGE_IDS[3:]),
        intro_shown=True,
        exported_current=True,
    )
    new, changed = ss.apply_action(st, "advance", revision=5, from_stage="阶段1B")
    assert changed is True
    assert new["current_stage"] == "阶段2A"
    assert new["done_stages"] == ["阶段0", "阶段1A", "阶段1B"]
    assert new["invalidated_stages"] == list(STAGE_IDS[4:])
    assert new["intro_shown"] is False and new["exported_current"] is False
    assert new["revision"] == 6
    # 幂等重放：旧 from_stage 再次提交，不校验 revision、不变更
    replay, changed2 = ss.apply_action(new, "advance", revision=999, from_stage="阶段1B")
    assert changed2 is False and replay == new


def test_advance_replay_not_matching_modify_shape():
    # current ∈ done_stages（经 modify 回到已完成阶段）不满足 advance 重放形态判别
    st = state_at("阶段1B", done_stages=["阶段0", "阶段1A", "阶段1B"], intro_shown=False)
    with pytest.raises(InvalidInputError):
        ss.apply_action(st, "advance", revision=5, from_stage="阶段1A")


def test_advance_replay_works_when_later_stages_invalidated():
    st = state_at(
        "阶段2A",
        done_stages=["阶段0", "阶段1A", "阶段1B"],
        invalidated_stages=list(STAGE_IDS[4:]),
        intro_shown=False,
    )
    replay, changed = ss.apply_action(st, "advance", revision=999, from_stage="阶段1B")
    assert changed is False and replay == st


def test_advance_rejects_jump_rollback_and_stale_revision():
    st = state_at("阶段2A", done_stages=["阶段0", "阶段1A", "阶段1B"])
    with pytest.raises(InvalidInputError) as e:
        ss.apply_action(st, "advance", revision=5, from_stage="阶段0")
    assert "按顺序" in str(e.value.detail)
    with pytest.raises(InvalidInputError):
        ss.apply_action(st, "advance", revision=5, from_stage="阶段3")
    with pytest.raises(ResourceConflictError):
        ss.apply_action(st, "advance", revision=4, from_stage="阶段0")
    with pytest.raises(ResourceConflictError):
        ss.apply_action(st, "advance", revision=4, from_stage="阶段2A")


def test_modify_normal_truncates_done_and_invalidates_later():
    st = state_at(
        "阶段3",
        done_stages=["阶段0", "阶段1A", "阶段1B", "阶段2A", "阶段2B"],
        intro_shown=True,
        exported_current=True,
    )
    new, changed = ss.apply_action(st, "modify", revision=5, stage="阶段1B")
    assert changed is True
    assert new["current_stage"] == "阶段1B"
    assert new["done_stages"] == ["阶段0", "阶段1A", "阶段1B"]
    assert new["invalidated_stages"] == list(STAGE_IDS[3:])
    assert new["intro_shown"] is False and new["exported_current"] is False
    assert new["revision"] == 6


def test_modify_stage6_has_no_later_stages():
    st = state_at("阶段6", done_stages=list(STAGE_IDS), intro_shown=True, exported_current=True)
    new, changed = ss.apply_action(st, "modify", revision=5, stage="阶段6")
    assert changed is True
    assert new["current_stage"] == "阶段6"
    assert new["invalidated_stages"] == []
    assert new["done_stages"] == list(STAGE_IDS)
    assert new["revision"] == 6


def test_modify_replay_does_not_require_revision():
    st = state_at(
        "阶段1B",
        done_stages=["阶段0", "阶段1A", "阶段1B"],
        invalidated_stages=list(STAGE_IDS[3:]),
    )
    replay, changed = ss.apply_action(st, "modify", revision=999, stage="阶段1B")
    assert changed is False and replay == st


def test_modify_replay_requires_full_suffix_and_flags():
    # invalidated 为空时不满足重放，走正常路径（重置说明/导出并产生后续失效）
    st = state_at(
        "阶段1B",
        done_stages=["阶段0", "阶段1A", "阶段1B"],
        invalidated_stages=[],
    )
    new, changed = ss.apply_action(st, "modify", revision=5, stage="阶段1B")
    assert changed is True
    assert new["invalidated_stages"] == list(STAGE_IDS[3:])
    assert new["revision"] == 6

    # intro_shown 已为 true 时不满足重放，需校验 revision
    st2 = state_at(
        "阶段1B",
        done_stages=["阶段0", "阶段1A", "阶段1B"],
        invalidated_stages=list(STAGE_IDS[3:]),
        intro_shown=True,
    )
    with pytest.raises(ResourceConflictError):
        ss.apply_action(st2, "modify", revision=4, stage="阶段1B")


def test_modify_rejects_unknown_invalidated_unfinished_and_stale():
    st = state_at(
        "阶段2A",
        done_stages=["阶段0", "阶段1A", "阶段1B", "阶段2A"],
        invalidated_stages=list(STAGE_IDS[4:]),
    )
    with pytest.raises(InvalidInputError) as e1:
        ss.apply_action(st, "modify", revision=5, stage="不存在")
    assert "目标阶段不存在" in str(e1.value.detail)
    with pytest.raises(InvalidInputError) as e2:
        ss.apply_action(st, "modify", revision=5, stage="阶段3")
    assert "失效" in str(e2.value.detail)
    st2 = state_at("阶段2A", done_stages=["阶段0", "阶段1A", "阶段1B"])
    with pytest.raises(InvalidInputError) as e3:
        ss.apply_action(st2, "modify", revision=5, stage="阶段2A")
    assert "已完成" in str(e3.value.detail)
    with pytest.raises(ResourceConflictError):
        ss.apply_action(st, "modify", revision=4, stage="阶段0")


def test_unknown_action_rejected():
    with pytest.raises(InvalidInputError):
        ss.apply_action(ss.initial_state(), "drop", revision=0)


@pytest.mark.parametrize("raw", [None, "bad", 123, {"current_stage": "不存在"}])
def test_normalize_invalid_state_resets_to_initial(raw):
    thread = {"messages": [], "stage_state": raw} if raw is not None else {"messages": []}
    _, changed = ss.normalize_thread(thread)
    assert changed is True
    assert thread["stage_state"] == ss.initial_state()


def test_skip_does_not_require_export_and_keeps_flag():
    st = state_at("阶段1B", done_stages=["阶段0", "阶段1A"], intro_shown=True)
    new, changed = ss.apply_action(st, "skip", revision=5, from_stage="阶段1B")
    assert changed is True
    assert new["current_stage"] == "阶段2A"
    assert new["done_stages"] == ["阶段0", "阶段1A", "阶段1B"]
    assert new["skipped_stages"] == ["阶段1B"]
    assert new["intro_shown"] is False and new["exported_current"] is False
    assert new["revision"] == 6
    # 未开始本阶段也可跳过（跳过 = 放弃本阶段确认）
    st2 = state_at("阶段1B", done_stages=["阶段0", "阶段1A"])
    new2, changed2 = ss.apply_action(st2, "skip", revision=5, from_stage="阶段1B")
    assert changed2 is True and new2["current_stage"] == "阶段2A"


def test_skip_replay_rejections_and_final_stage():
    st = state_at("阶段2A", done_stages=["阶段0", "阶段1A", "阶段1B"])
    replay, changed = ss.apply_action(st, "skip", revision=999, from_stage="阶段1B")
    assert changed is False and replay == st
    with pytest.raises(InvalidInputError) as e:
        ss.apply_action(st, "skip", revision=5, from_stage="阶段0")
    assert "只能跳过当前阶段" in str(e.value.detail)
    with pytest.raises(ResourceConflictError):
        ss.apply_action(st, "skip", revision=4, from_stage="阶段0")
    st6 = state_at("阶段6", done_stages=list(STAGE_IDS))
    with pytest.raises(InvalidInputError) as e2:
        ss.apply_action(st6, "skip", revision=5, from_stage="阶段6")
    assert "最终阶段" in str(e2.value.detail)


def test_modify_back_to_skipped_stage_clears_skip_mark():
    st = state_at(
        "阶段2A",
        done_stages=["阶段0", "阶段1A", "阶段1B", "阶段2A"],
        skipped_stages=["阶段1B"],
    )
    new, changed = ss.apply_action(st, "modify", revision=5, stage="阶段1B")
    assert changed is True
    assert new["skipped_stages"] == []


def test_normalize_repairs_fields_and_invariants():
    raw = {
        "current_stage": "阶段1B",
        "done_stages": ["阶段1A", "阶段3", "阶段1A", 123],
        "invalidated_stages": ["阶段2B", "阶段0", "阶段2B"],
        "intro_shown": "yes",
        "exported_current": True,
        "revision": -3,
    }
    thread = {"stage_state": raw, "messages": []}
    _, changed = ss.normalize_thread(thread)
    assert changed is True
    st = thread["stage_state"]
    assert st["current_stage"] == "阶段1B"
    assert st["done_stages"] == ["阶段0", "阶段1A"]
    assert st["invalidated_stages"] == list(STAGE_IDS[3:])
    assert st["intro_shown"] is True  # exported_current ⇒ intro_shown
    assert st["exported_current"] is True
    assert st["revision"] == 0


def test_normalize_keeps_valid_state_unchanged_and_fixes_messages():
    st = state_at("阶段1B", done_stages=["阶段0", "阶段1A"], revision=2)
    thread = {
        "stage_state": st,
        "messages": [
            {"role": "user", "content": "a", "stage": "阶段0"},
            {"role": "assistant", "content": "b"},
            {"role": "assistant", "content": "c", "stage": "不存在"},
            {"role": "assistant", "content": "失效残留", "stage": "阶段2A", "invalidated": True},
        ],
    }
    unchanged, changed = ss.normalize_thread(thread)
    assert changed is True
    assert len(unchanged["messages"]) == 3
    assert unchanged["messages"][0]["stage"] == "阶段0"
    assert unchanged["messages"][1]["stage"] == "阶段1B"
    assert unchanged["messages"][2]["stage"] == "阶段1B"
    assert all("invalidated" not in m for m in unchanged["messages"])
    _, changed2 = ss.normalize_thread(thread)
    assert changed2 is False


def test_remove_stage_messages_drops_target_stages_only():
    messages = [
        {"role": "assistant", "content": "a", "stage": "阶段0"},
        {"role": "assistant", "content": "b", "stage": "阶段2A"},
        {"role": "assistant", "content": "c", "stage": "阶段2B"},
    ]
    kept, removed = ss.remove_stage_messages(messages, ["阶段2A", "阶段2B"])
    assert removed is True
    assert [m["content"] for m in kept] == ["a"]
    assert ss.remove_stage_messages(kept, ["阶段2A", "阶段2B"]) == (kept, False)
    assert ss.remove_stage_messages(messages, []) == (messages, False)
