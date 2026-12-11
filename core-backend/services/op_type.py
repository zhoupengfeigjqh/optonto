"""行为操作类型（op_type）的唯一定义口径 —— 纯函数，无 I/O。

``behavior.op_type`` 的值域只允许 ``command`` / ``query``（schema 已把其它值归一为空串）。
空串语义固定为"查询"：数据引擎唯一形态是 MCP（SQL/HTTP 已删除），没有 method 语义可推导，
写行为必须显式声明 ``op_type=command``（2026-10-31 口径）。

单独成模块的原因（章程 II「跨模块不得引用下划线私有符号」）：运行期改花名册在
``services/__init__`` 内部调用私有实现，而技能渲染层也需要同一口径，故把实现提为公开函数，
原私有函数改为一行委托，既有调用点与行为都不变。
"""


def resolve_op_type(behavior) -> str:
    """推导行为操作类型：``op_type`` 显式值为准；空 → ``query``。"""
    if behavior.op_type in ("command", "query"):
        return behavior.op_type
    return "query"
