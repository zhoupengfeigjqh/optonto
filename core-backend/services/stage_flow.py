"""阶段动作编排与生成期忙碌登记（业务层）。

- ``run_action``：在 ``thread_store.mutate_thread`` 写锁临界区内归一 → 状态机迁移 →
  （modify 时）移除后续阶段消息并清理其导出需求文档归属 → 原子落盘；
  落盘成功后删除失效阶段的需求文档（含同名 yaml 分片）；幂等重放不写盘。
- 忙碌登记：``/chat`` 流式生成期间线程处于忙碌，``/stage`` 与 ``/export`` 返回 409；
  仅进程内内存态（RLock + set），生成结束在 finally 中释放。
"""

from __future__ import annotations

import threading

from errors import ResourceConflictError
from prompts.stages import STAGE_IDS
from services import stage_state, thread_store

_BUSY_MESSAGE = "对话生成中，请稍候重试"

_busy_lock = threading.RLock()
_busy_threads: set[str] = set()


def assert_idle(thread_id: str) -> None:
    """线程正在生成对话 → 409。"""
    with _busy_lock:
        if thread_id in _busy_threads:
            raise ResourceConflictError(_BUSY_MESSAGE)


def begin_chat(thread_id: str) -> None:
    """登记线程开始生成对话；已忙碌 → 409。"""
    with _busy_lock:
        if thread_id in _busy_threads:
            raise ResourceConflictError(_BUSY_MESSAGE)
        _busy_threads.add(thread_id)


def end_chat(thread_id: str) -> None:
    """释放线程忙碌登记（幂等）。"""
    with _busy_lock:
        _busy_threads.discard(thread_id)


def run_action(thread_id: str, action: str, *, revision, stage=None, from_stage=None) -> dict:
    """执行阶段动作并返回 ``{stage_state, next_stage}``。"""
    assert_idle(thread_id)
    stale_files: list[str] = []

    def _mutator(thread: dict):
        new_state, changed = stage_state.apply_action(
            thread.get("stage_state"),
            action,
            revision=revision,
            stage=stage,
            from_stage=from_stage,
        )
        if changed:
            thread["stage_state"] = new_state
        if action != "modify":
            return new_state, changed

        idx = stage_state.stage_index(new_state["current_stage"])
        later = list(STAGE_IDS[idx + 1:])
        messages, removed = stage_state.remove_stage_messages(
            thread.get("messages") or [], later
        )
        if removed:
            thread["messages"] = messages

        exports = thread.get("stage_exports")
        exports_removed = False
        if isinstance(exports, dict):
            stale = [f for f, s in exports.items() if s in later]
            if stale:
                exports_removed = True
                stale_files.extend(stale)
                thread["stage_exports"] = {
                    f: s for f, s in exports.items() if s not in later
                }
        return new_state, changed or removed or exports_removed

    state = thread_store.mutate_thread(thread_id, _mutator)
    for filename in stale_files:
        thread_store.delete_stage_doc(thread_id, filename)
    return {
        "stage_state": state,
        "next_stage": stage_state.next_stage_of(state["current_stage"]),
    }
