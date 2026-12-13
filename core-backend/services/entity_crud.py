"""实体 CRUD 辅助 —— 9 个同构 router 的查重/定位样板收敛。

此前每个 router 各自写 `any(x.name==item.name)`（400 查重）与
`next((i for i,x in enumerate(...))...)`（404 定位），逻辑逐字重复约 24 处。
统一到这里，错误消息、状态码与行为与原先完全一致。

异常类型（章程 II）：抛领域异常（``errors``）而非 ``fastapi.HTTPException``，
业务层不再依赖传输层；HTTP 状态码由 ``main.py`` 全局处理器统一映射。
"""

from errors import ConflictError, NotFoundError


def ensure_unique(items, name: str, entity_label: str, exclude_name: str | None = None, field: str = "name", duplicate_msg: str | None = None) -> None:
    """创建/改名查重：重名抛 400「{entity_label}名称已存在」。

    exclude_name 为当前条目原名：改名为自身原名时不误判重名（与各 router 原逻辑一致）。
    field 为唯一性字段名：多数实体用 name，securities 用 action_name。
    duplicate_msg 覆盖默认消息（securities 用「该动作已存在安全审核设置」）。
    """
    for it in items:
        it_name = getattr(it, field, None)
        if it_name == name and it_name != exclude_name:
            raise ConflictError(duplicate_msg or f"{entity_label}名称已存在")


def find_index(items, name: str, entity_label: str, field: str = "name") -> int:
    """按唯一字段定位索引：不存在抛 404「{entity_label}不存在」。"""
    idx = next((i for i, it in enumerate(items) if getattr(it, field, None) == name), -1)
    if idx == -1:
        raise NotFoundError(f"{entity_label}不存在")
    return idx


# ─── 关系行（概念关系 / 对象关系）──────────────────────────────────────────────

def relation_key(item) -> tuple[str, str, str]:
    """关系行的结构标识：(源概念, 关系名, 目标概念)。

    2026-12-12 口径：关系名允许重复（对象关系名只含动词+目标概念），唯一性与定位
    一律以三元组为准；概念/函数/行为/规则仍以 ``name`` 为准。
    """
    return (
        str(getattr(item, "source", "") or ""),
        str(getattr(item, "name", "") or ""),
        str(getattr(item, "target", "") or ""),
    )


def ensure_unique_relation(items, source: str, name: str, target: str, entity_label: str,
                           exclude_key: tuple[str, str, str] | None = None) -> None:
    """关系查重：同一 (源概念, 关系名, 目标概念) 只允许一条，重名但端点不同视为不同关系。"""
    key = (source or "", name or "", target or "")
    if exclude_key is not None and key == exclude_key:
        return
    for it in items:
        if relation_key(it) == key:
            raise ConflictError(f"{entity_label}已存在（源概念 + 关系名 + 目标概念 完全相同）")


def find_index_relation(items, source: str, name: str, target: str, entity_label: str) -> int:
    """按 (源概念, 关系名, 目标概念) 定位；不存在抛 404。"""
    key = (source or "", name or "", target or "")
    idx = next((i for i, it in enumerate(items) if relation_key(it) == key), -1)
    if idx == -1:
        raise NotFoundError(f"{entity_label}不存在")
    return idx
