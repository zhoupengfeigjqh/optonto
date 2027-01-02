"""阶段状态机（纯函数，不依赖存储 / HTTP）。

阶段状态随线程持久化在 ``thread["stage_state"]``，消息带 ``stage`` 归属。
本模块只负责状态归一与迁移计算：不读写文件、不抛 HTTP 异常，业务失败统一抛
``errors.InvalidInputError``（400）或 ``errors.ResourceConflictError``（409）。

不变量（与 data-model.md §2 一致）：
1. ``current_stage`` 必为 11 个阶段之一；
2. ``done_stages`` 为当前之前的全部阶段，可额外含当前阶段（仅经 modify 回到已完成阶段）；
3. ``invalidated_stages`` 为空或恰为当前之后的连续后缀，且与 ``done_stages`` 无交集；
4. ``exported_current == True`` ⇒ ``intro_shown == True``；
5. ``revision`` 非负整数，每次成功迁移 +1，幂等重放不变更；
6. ``current_stage ∈ done_stages`` 用于区分 modify 回到的已完成阶段与 advance 进入的新阶段；
7. ``skipped_stages`` ⊆ 当前之前的阶段（skip 落盘、modify 重做或回退时移除），仅作展示标识，
   不影响 advance/modify 的门禁与迁移语义。
"""

from __future__ import annotations

from prompts.stages import STAGE_IDS

_CONFLICT_MESSAGE = "线程阶段状态已变化，请刷新后重试"


def initial_state() -> dict:
    """新建线程 / 存量线程归一后的初始阶段状态。"""
    return {
        "current_stage": STAGE_IDS[0],
        "done_stages": [],
        "invalidated_stages": [],
        "skipped_stages": [],
        "intro_shown": False,
        "exported_current": False,
        "revision": 0,
    }


def stage_index(stage_id: str) -> int:
    """阶段序号（非法阶段 id → 400）。"""
    try:
        return STAGE_IDS.index(stage_id)
    except ValueError:
        from errors import InvalidInputError

        raise InvalidInputError("目标阶段不存在")


def next_stage_of(stage_id: str) -> str | None:
    """紧邻下一阶段；最终阶段或非法 id 返回 ``None``。"""
    if stage_id not in STAGE_IDS:
        return None
    idx = STAGE_IDS.index(stage_id)
    return STAGE_IDS[idx + 1] if idx + 1 < len(STAGE_IDS) else None


def _prev_stage_of(stage_id: str) -> str | None:
    if stage_id not in STAGE_IDS:
        return None
    idx = STAGE_IDS.index(stage_id)
    return STAGE_IDS[idx - 1] if idx > 0 else None


def _as_list(value) -> list:
    return list(value) if isinstance(value, list) else []


def _normalize_stage_state(raw) -> dict:
    """把任意读入的 stage_state 修复为满足不变量的合法状态（不报错）。"""
    if not isinstance(raw, dict) or raw.get("current_stage") not in STAGE_IDS:
        return initial_state()

    current = raw["current_stage"]
    idx = STAGE_IDS.index(current)

    done_raw = _as_list(raw.get("done_stages"))
    done_set = {s for s in done_raw if isinstance(s, str) and s in STAGE_IDS}
    # 不变量 2：补齐当前之前的阶段，去除当前之后的阶段；仅保留当前自身（若曾在 done 中）
    done_stages = list(STAGE_IDS[:idx])
    if current in done_set:
        done_stages.append(current)

    invalidated_raw = _as_list(raw.get("invalidated_stages"))
    invalidated_set = {
        s for s in invalidated_raw
        if isinstance(s, str) and s in STAGE_IDS and STAGE_IDS.index(s) > idx
    }
    # 不变量 3：统一为当前之后的连续后缀或空
    invalidated_stages = list(STAGE_IDS[idx + 1:]) if invalidated_set else []

    # 不变量 7：skipped_stages 只保留当前之前的合法阶段（重做/回退后自动移除）
    skipped_raw = _as_list(raw.get("skipped_stages"))
    skipped_stages = [
        s for s in STAGE_IDS[:idx]
        if s in skipped_raw and isinstance(s, str)
    ]

    intro_shown = raw.get("intro_shown") if isinstance(raw.get("intro_shown"), bool) else False
    exported_raw = raw.get("exported_current")
    exported_current = exported_raw if isinstance(exported_raw, bool) else False
    if exported_current and not intro_shown:
        intro_shown = True

    rev = raw.get("revision")
    revision = rev if isinstance(rev, int) and not isinstance(rev, bool) and rev >= 0 else 0

    return {
        "current_stage": current,
        "done_stages": done_stages,
        "invalidated_stages": invalidated_stages,
        "skipped_stages": skipped_stages,
        "intro_shown": intro_shown,
        "exported_current": exported_current,
        "revision": revision,
    }


def normalize_thread(thread: dict) -> tuple[dict, bool]:
    """归一化线程的阶段状态与消息字段（原地修复），返回 ``(thread, changed)``。

    缺失 / 非法的 ``stage_state`` 归一为初始状态；消息缺 ``stage`` 或非法时归入归一时
    的 ``current_stage``；消息不再携带 ``invalidated``（历史残留已失效消息直接丢弃）。
    不报错。
    """
    changed = False
    raw_state = thread.get("stage_state")
    state = _normalize_stage_state(raw_state)
    if raw_state != state:
        thread["stage_state"] = state
        changed = True

    messages = thread.get("messages")
    if isinstance(messages, list):
        kept: list = []
        messages_changed = False
        for msg in messages:
            if not isinstance(msg, dict):
                kept.append(msg)
                continue
            if msg.get("invalidated") is True:
                messages_changed = True
                continue
            if "invalidated" in msg:
                msg.pop("invalidated")
                messages_changed = True
            stage = msg.get("stage")
            if not isinstance(stage, str) or stage not in STAGE_IDS:
                msg["stage"] = state["current_stage"]
                messages_changed = True
            kept.append(msg)
        if messages_changed:
            thread["messages"] = kept
            changed = True
    return thread, changed


def remove_stage_messages(messages: list, stages: list[str]) -> tuple[list, bool]:
    """移除归属指定阶段的消息，返回 ``(保留消息列表, 是否有变更)``。"""
    targets = set(stages)
    if not targets:
        return list(messages or []), False
    kept = [
        msg for msg in (messages or [])
        if not (isinstance(msg, dict) and msg.get("stage") in targets)
    ]
    return kept, len(kept) != len(messages or [])


def _copy_state(state: dict) -> dict:
    return {
        "current_stage": state["current_stage"],
        "done_stages": list(state["done_stages"]),
        "invalidated_stages": list(state["invalidated_stages"]),
        "skipped_stages": list(state["skipped_stages"]),
        "intro_shown": state["intro_shown"],
        "exported_current": state["exported_current"],
        "revision": state["revision"],
    }


def _check_revision(state: dict, revision) -> None:
    from errors import ResourceConflictError

    if revision != state["revision"]:
        raise ResourceConflictError(_CONFLICT_MESSAGE)


def _apply_start(state: dict, revision) -> tuple[dict, bool]:
    if state["intro_shown"]:
        return _copy_state(state), False
    _check_revision(state, revision)
    new_state = _copy_state(state)
    new_state["intro_shown"] = True
    new_state["revision"] += 1
    return new_state, True


def _is_advance_replay(state: dict, from_stage) -> bool:
    current = state["current_stage"]
    if from_stage != _prev_stage_of(current):
        return False
    return (
        from_stage in state["done_stages"]
        and current not in state["done_stages"]
        and state["intro_shown"] is False
        and state["exported_current"] is False
        and current not in state["invalidated_stages"]
    )


def _apply_advance(state: dict, revision, from_stage) -> tuple[dict, bool]:
    from errors import InvalidInputError, ResourceConflictError

    current = state["current_stage"]
    if from_stage == current:
        _check_revision(state, revision)
        if not state["intro_shown"]:
            raise InvalidInputError("请先开始本阶段对话")
        if not state["exported_current"]:
            raise InvalidInputError("当前阶段尚未导出结束，请先完成导出")
        nxt = next_stage_of(current)
        if nxt is None:
            raise InvalidInputError("已是最终阶段，无下一阶段")
        new_state = _copy_state(state)
        done_set = set(state["done_stages"]) | {current}
        new_state["done_stages"] = [s for s in STAGE_IDS if s in done_set]
        new_state["invalidated_stages"] = [s for s in state["invalidated_stages"] if s != nxt]
        new_state["current_stage"] = nxt
        new_state["intro_shown"] = False
        new_state["exported_current"] = False
        new_state["revision"] += 1
        return new_state, True

    if _is_advance_replay(state, from_stage):
        return _copy_state(state), False

    if revision != state["revision"]:
        raise ResourceConflictError(_CONFLICT_MESSAGE)
    raise InvalidInputError("只能按顺序逐阶段推进，不能跳跃或回退")


def _apply_skip(state: dict, revision, from_stage) -> tuple[dict, bool]:
    """跳过当前阶段：不要求已导出，对话消息保留（不删），仅不生成需求文档。

    幂等重放与 advance 共用同一判据（跳过后状态形态一致）。
    """
    from errors import InvalidInputError, ResourceConflictError

    current = state["current_stage"]
    if from_stage == current:
        _check_revision(state, revision)
        nxt = next_stage_of(current)
        if nxt is None:
            raise InvalidInputError("已是最终阶段，无下一阶段")
        new_state = _copy_state(state)
        done_set = set(state["done_stages"]) | {current}
        new_state["done_stages"] = [s for s in STAGE_IDS if s in done_set]
        skipped_set = set(state["skipped_stages"]) | {current}
        new_state["skipped_stages"] = [s for s in STAGE_IDS if s in skipped_set]
        new_state["invalidated_stages"] = [s for s in state["invalidated_stages"] if s != nxt]
        new_state["current_stage"] = nxt
        new_state["intro_shown"] = False
        new_state["exported_current"] = False
        new_state["revision"] += 1
        return new_state, True

    if _is_advance_replay(state, from_stage):
        return _copy_state(state), False

    if revision != state["revision"]:
        raise ResourceConflictError(_CONFLICT_MESSAGE)
    raise InvalidInputError("只能跳过当前阶段")


def _is_modify_replay(state: dict, stage: str) -> bool:
    current = state["current_stage"]
    if stage != current or stage not in state["done_stages"]:
        return False
    idx = STAGE_IDS.index(stage)
    return (
        state["intro_shown"] is False
        and state["exported_current"] is False
        and state["invalidated_stages"] == list(STAGE_IDS[idx + 1:])
    )


def _apply_modify(state: dict, revision, stage) -> tuple[dict, bool]:
    from errors import InvalidInputError

    if not isinstance(stage, str) or stage not in STAGE_IDS:
        raise InvalidInputError("目标阶段不存在")

    if _is_modify_replay(state, stage):
        return _copy_state(state), False

    _check_revision(state, revision)
    if stage in state["invalidated_stages"]:
        raise InvalidInputError("已失效阶段需按顺序重做")
    if stage not in state["done_stages"]:
        raise InvalidInputError("只能修改已完成阶段")

    idx = STAGE_IDS.index(stage)
    new_state = _copy_state(state)
    new_state["invalidated_stages"] = list(STAGE_IDS[idx + 1:])
    new_state["done_stages"] = list(STAGE_IDS[:idx + 1])
    # 被重做（或其后的失效）阶段不再是"已跳过"（不变量 7）
    new_state["skipped_stages"] = [
        s for s in state["skipped_stages"] if STAGE_IDS.index(s) < idx
    ]
    new_state["current_stage"] = stage
    new_state["intro_shown"] = False
    new_state["exported_current"] = False
    new_state["revision"] += 1
    return new_state, True


def apply_action(state: dict, action: str, *, revision, stage=None, from_stage=None) -> tuple[dict, bool]:
    """执行阶段动作，返回 ``(new_state, changed)``；不修改入参、幂等重放 ``changed=False``。

    ``revision`` 为客户端观察到的阶段状态版本号；幂等重放分支不校验 revision。
    """
    from errors import InvalidInputError

    normalized = _normalize_stage_state(state)
    if action == "start":
        new_state, changed = _apply_start(normalized, revision)
    elif action == "advance":
        new_state, changed = _apply_advance(normalized, revision, from_stage)
    elif action == "skip":
        new_state, changed = _apply_skip(normalized, revision, from_stage)
    elif action == "modify":
        new_state, changed = _apply_modify(normalized, revision, stage)
    else:
        raise InvalidInputError("不支持的阶段动作")
    return new_state, changed
