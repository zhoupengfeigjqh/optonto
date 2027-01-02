"""领域共享文本工具（引用类与草稿名同口径，单点实现）。"""

from __future__ import annotations

from datetime import datetime, timezone


def clean_ref_text(value) -> str:
    """控制字符折叠为单个空格；其余可见字符原样保留（不转义、不改写）。"""
    text = "" if value is None else str(value)
    out: list[str] = []
    prev_space = False
    for ch in text:
        if ch in "\r\n\t":
            if not prev_space:
                out.append(" ")
                prev_space = True
            continue
        out.append(ch)
        prev_space = ch == " "
    return "".join(out).strip()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
