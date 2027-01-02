"""对话消息轮次切分（纯函数，供上下文压缩与轮次删除共用同一口径）。

- 软删除消息保留数组占位，但不参与轮次切分、prompt 视图与压缩；
- 轮次按可用 user 消息计数：从该 user 起，至下一条可用 user 之前；
- 历史报错占位（assistant 内容以「[调用出错」开头）不进入 prompt / 归档原文。
"""

from __future__ import annotations

_ERROR_PREFIX = "[调用出错"


def is_deleted_message(msg) -> bool:
    """软删除标记：被删轮次保留数组占位，但不参与 prompt / 压缩 / 轮次计数。"""
    return bool(isinstance(msg, dict) and msg.get("deleted_at"))


def is_error_message(msg: dict) -> bool:
    return msg.get("role") == "assistant" and str(msg.get("content") or "").lstrip().startswith(_ERROR_PREFIX)


def is_usable_message(msg: dict) -> bool:
    """可进入 prompt / 归档原文的消息：未软删、非空、且不是历史遗留的报错占位。"""
    if is_deleted_message(msg):
        return False
    if not str(msg.get("content") or "").strip():
        return False
    return not is_error_message(msg)


def round_spans(messages: list[dict], start: int = 0) -> list[tuple[int, int]]:
    """按 user 消息切轮，返回 [(起, 止)) 的绝对下标区间。

    轮次按 user 消息计数（不按 user/assistant 成对）：历史数据里存在空 assistant 与
    报错占位，成对计数会错位。止于下一条 user，因此末尾轮次自然包含尾部消息。
    """
    spans: list[tuple[int, int]] = []
    cur: int | None = None
    for i in range(start, len(messages)):
        msg = messages[i]
        if msg.get("role") == "user" and is_usable_message(msg):
            if cur is not None:
                spans.append((cur, i))
            cur = i
    if cur is not None:
        spans.append((cur, len(messages)))
    return spans


def round_count(messages: list[dict], start: int = 0) -> int:
    return len(round_spans(messages, start))
