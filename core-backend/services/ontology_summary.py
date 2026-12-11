"""属性约束的文本化 —— 纯函数，无 I/O。

唯一消费者是 ``services/ontology_refs.py``（把约束压缩成一段可读文本）。
历史背景：本模块曾承担"本体 → 喂给生成类 LLM 的摘要"，随技能改为确定性渲染
（spec 014）后该职责已删除，只剩约束格式化。
"""


def format_constraint(constraint) -> str:
    """属性约束压缩为一段可读文本；无约束返回 `-`。"""
    if constraint is None:
        return "-"
    parts = []
    if constraint.unique:
        parts.append("唯一")
    if constraint.required:
        parts.append("必填")
    if constraint.enum:
        parts.append(f"枚举=[{', '.join(str(v) for v in constraint.enum)}]")
    if constraint.pattern:
        parts.append(f"模式={constraint.pattern}")
    if constraint.min is not None or constraint.max is not None:
        lo = str(constraint.min) if constraint.min is not None else "-∞"
        hi = str(constraint.max) if constraint.max is not None else "+∞"
        parts.append(f"范围={lo}~{hi}")
    return "；".join(parts) if parts else "-"
