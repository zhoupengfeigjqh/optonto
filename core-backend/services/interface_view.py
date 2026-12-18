"""接口清单的只读视图投影：列表条目与按连接汇总（纯函数，无 I/O）。

从 ``services/database_interfaces.py`` 拆出（章程 II：单文件 ≤500 行）。这一层只做
「已落盘的 tool 声明 → 前端展示结构」的整形，不读文件、不连库、不重启，便于单测与复用。

口径（spec 016 FR-016/FR-020、契约 `contracts/rest-api.md` §7）：
- ``mode`` 恒返回三值之一；历史清单没有该键时按 ``table`` 处理，未知模式也归 ``table``，
  保证 ``total`` 与 ``by_mode`` 分项恒等；
- ``steps`` 只对 ``script`` 返回，且只带前端展示所需字段；
- ``by_op`` **只统计表模式**：事务接口落盘的 ``op`` 固定是 ``query``，混进来会让「查」虚高。
"""
from services.interface_schema import OP_TITLES, source_tables

INTERFACE_MODES = ("table", "custom", "script")


def _sql_of(tool: dict) -> dict:
    sql = tool.get("sql")
    return sql if isinstance(sql, dict) else {}


def _mode_of(sql: dict) -> str:
    mode = str(sql.get("mode") or "table").strip().lower()
    return mode if mode in INTERFACE_MODES else "table"


def public_steps(sql: dict) -> list[dict]:
    """事务步骤的列表投影：只回带前端展示所需字段（语句 + 期望行数）。"""
    steps: list[dict] = []
    for step in sql.get("steps") or []:
        if not isinstance(step, dict):
            continue
        entry: dict = {"op": str(step.get("op") or ""), "statement": str(step.get("statement") or "")}
        for key in ("expect_affected", "expect_rows"):
            if step.get(key) is not None:
                entry[key] = step[key]
        steps.append(entry)
    return steps


def project(tool: dict, existing: set[str] | None) -> dict:
    """单个接口的列表条目（`existing` 为库内存在的表；None = 未知，不打缺失标记）。"""
    sql = _sql_of(tool)
    input_props = ((tool.get("inputSchema") or {}).get("properties") or {})
    output_props = ((tool.get("outputSchema") or {}).get("properties") or {})
    if "result" in output_props:
        output_count = len((((output_props["result"] or {}).get("items") or {}).get("properties") or {}))
    else:
        output_count = len(output_props)

    mode = _mode_of(sql)
    tables = source_tables(sql)
    item = {
        "name": str(tool.get("name") or ""),
        "title": str(tool.get("title") or ""),
        "description": str(tool.get("description") or ""),
        # 三种模式同权：前端按 mode 选详情渲染分支与卡片分组（016 FR-016/FR-020）
        "mode": mode,
        "op": str(sql.get("op") or ""),
        "tables": tables,
        "connection": str(sql.get("connection") or ""),
        # 原始落盘配置：供编辑弹窗回显表/字段/必填组/语句/步骤（不参与列表展示）
        "sql": sql,
        # limit/offset 是生成器追加的寻呼参数，不计入业务入参个数
        "param_count": len([key for key in input_props if key not in ("limit", "offset")]),
        "output_count": output_count,
        "created_at": str(tool.get("created_at") or ""),
        "updated_at": str(tool.get("updated_at") or ""),
        "inputSchema": tool.get("inputSchema") or {},
        "outputSchema": tool.get("outputSchema") or {},
    }
    if mode == "script":
        item["steps"] = public_steps(sql)
    # 缺省 = 未知（表检查失败或没有涉及表），不得写成"已删除"
    missing = [name for name in tables if existing is not None and name not in existing]
    if missing:
        item["missing_tables"] = missing
    return item


def summarize(tools: list[dict]) -> dict:
    """全部连接的接口计数（一次汇总，供卡片展示；FR-009 不得逐连接请求）。"""
    buckets: dict[str, dict] = {}
    for tool in tools:
        sql = _sql_of(tool)
        connection = str(sql.get("connection") or "").strip()
        if not connection:
            continue
        bucket = buckets.setdefault(connection, {
            "connection": connection,
            "total": 0,
            "by_mode": {mode: 0 for mode in INTERFACE_MODES},
            "by_op": {op: 0 for op in OP_TITLES},
        })
        bucket["total"] += 1
        mode = _mode_of(sql)
        bucket["by_mode"][mode] += 1
        if mode == "table":
            op = str(sql.get("op") or "")
            if op in bucket["by_op"]:
                bucket["by_op"][op] += 1
    return {"connections": [buckets[key] for key in sorted(buckets)]}
