"""公共函数：数据关联。按一个或多个**同名字段**关联左右两个 JSON 记录集（inner / left / right）。

口径：
- null 语义同 SQL：关联字段为 null 或缺失的记录不参与匹配（两侧都是 null 也不算相等）；
- 多对多按乘积展开，输出条数 = 匹配对数；
- 关联字段两侧等值，输出只保留一列；其余同名字段冲突时右表字段改名 `字段_right`，仍冲突再追加 `_2`、`_3`…；
- 不做类型转换（1 与 "1" 不匹配），记录内容原样输出。

注意：import 与 helper 必须定义在 run() 内部——core 端 exec 执行时 globals/locals 分离，
模块级 import 的符号对函数体不可见。
"""


def run(params: dict) -> dict:
    """按 on 指定的一个或多个字段关联 left / right，返回 {items, count}"""

    def fail(code: str, message: str) -> dict:
        return {"success": False, "data": None, "error": {"code": code, "message": message}}

    def columns(records: list) -> list:
        """字段并集（按首次出现顺序），用于未匹配侧补 null 的列集合"""
        seen, cols = set(), []
        for record in records:
            for key in record:
                if key not in seen:
                    seen.add(key)
                    cols.append(key)
        return cols

    def key_of(record: dict):
        """关联键：任一字段为 null/缺失 → None（不参与匹配）。

        带类型标记：受限 globals 里没有 hash()，且类型必须参与比较（1 与 "1"、1 与 1.0 均不等）。
        """
        values = []
        for field in on:
            value = record.get(field)
            if value is None:
                return None
            if not isinstance(value, (str, int, float, bool)):
                value = str(value)
            values.append((type(value).__name__, value))
        return tuple(values)

    def merged(left_record: dict, right_record: dict) -> dict:
        """左表字段在前；关联字段只保留一列；其余同名冲突时右表字段改名，保证不丢值"""
        out = dict(left_record)
        for key, value in right_record.items():
            if key in on:
                # 关联字段两侧等值，只保留一列（右侧未匹配补 null 时取右表值）
                if out.get(key) is None:
                    out[key] = value
                continue
            if key not in out:
                out[key] = value
                continue
            new_key = key + "_right"
            seq = 2
            while new_key in out:
                new_key = "%s_right_%d" % (key, seq)
                seq += 1
            out[new_key] = value
        return out

    try:
        left = params.get("left")
        right = params.get("right")
        on = params.get("on")
        join_type = params.get("join_type") or "inner"

        if not isinstance(join_type, str):
            return fail("INVALID_ARGUMENT", "join_type 必须是 inner / left / right")
        join_type = join_type.strip().lower()
        if join_type not in ("inner", "left", "right"):
            return fail("UNSUPPORTED_JOIN_TYPE",
                        "不支持的关联方式: %s（可选 inner / left / right）" % join_type)

        if isinstance(on, str):
            on = [on]
        if not isinstance(on, list) or not on or any(
                not isinstance(field, str) or not field for field in on):
            return fail("KEY_REQUIRED", "缺少关联字段 on（一个或多个字段名）")

        if not isinstance(left, list) or not isinstance(right, list):
            return fail("INVALID_ARGUMENT", "left / right 必须是 JSON 记录数组（对象列表）")
        for side, records in (("左", left), ("右", right)):
            for index, record in enumerate(records):
                if not isinstance(record, dict):
                    return fail("INVALID_RECORD",
                                "%s数据集第 %d 条不是对象" % (side, index + 1))

        left_cols, right_cols = columns(left), columns(right)
        for field in on:
            if left and field not in left_cols:
                return fail("FIELD_NOT_FOUND", "左数据集缺少关联字段 '%s'" % field)
            if right and field not in right_cols:
                return fail("FIELD_NOT_FOUND", "右数据集缺少关联字段 '%s'" % field)

        left_index, right_index = {}, {}
        for index, record in enumerate(left):
            key = key_of(record)
            if key is not None:
                left_index.setdefault(key, []).append(index)
        for index, record in enumerate(right):
            key = key_of(record)
            if key is not None:
                right_index.setdefault(key, []).append(index)

        items = []
        if join_type in ("inner", "left"):
            for left_record in left:
                key = key_of(left_record)
                hits = right_index.get(key, []) if key is not None else []
                if hits:
                    for index in hits:
                        items.append(merged(left_record, right[index]))
                elif join_type == "left":
                    items.append(merged(left_record, {c: None for c in right_cols}))
        else:
            for right_record in right:
                key = key_of(right_record)
                hits = left_index.get(key, []) if key is not None else []
                if hits:
                    for index in hits:
                        items.append(merged(left[index], right_record))
                else:
                    items.append(merged({c: None for c in left_cols}, right_record))

        return {"success": True, "data": {"items": items, "count": len(items)}, "error": None}

    except Exception:
        raise  # 未预期异常上抛 → MCP 层置 isError（报错预算/重试通道），不吞成业务失败
