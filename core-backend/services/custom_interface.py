"""自定义 SQL 接口的生成：探测输出列 + 组装工具声明（013 FR-022~FR-028）。

从 ``services/database_interfaces.py`` 拆出（章程 II：单文件 ≤500 行）。只依赖
``database_connections`` / ``sql_guard`` / ``interface_schema`` 的公开函数：
本模块不读清单文件、不落盘、不重启，供「创建」与「重新生成」两条路径共用同一口径。
"""
from errors import InvalidInputError
from services import database_connections, sql_guard
from services.interface_schema import (
    columns_output_schema,
    custom_require_any,
    json_schema_of_type_code,
    normalize_fuzzy,
    normalize_output_columns,
    normalize_params,
    params_input_schema,
    require_tool_name,
)


async def probe_columns(conn, statement: str, params: list[dict], sample_values) -> tuple[list[dict], list[str]]:
    """零行探测输出列（``SELECT * FROM (...) LIMIT 0``）。

    示例值只为**必填**参数强制：探测要真正绑定并执行一次，没值就无法通过驱动。
    非必填参数没给示例值时按 NULL 绑定——与运行期口径一致（business-mcp 对未传的
    optional 参数同样绑 ``None``），这样 ``(:p IS NULL OR col = :p)`` 这类条件式过滤
    也能探测，而不是抛「缺少参数值」这种指向不明的话。
    """
    values: dict = {}
    for param in params:
        name = param["name"]
        if name in (sample_values or {}):
            values[name] = sample_values[name]
        elif param.get("required"):
            raise InvalidInputError(f"参数 {name} 缺少示例值（sample_values），无法探测输出")
        else:
            values[name] = None
    # 裁掉末尾分号：下面会被包成 ``SELECT * FROM (<statement>) AS _probe LIMIT 0``（见 mysql_client）
    bound_sql, bound_params = sql_guard.bind(sql_guard.normalize(statement), values)
    rows = await database_connections.probe_columns(conn.name, bound_sql, bound_params)
    mapped = [{"name": row["name"], **json_schema_of_type_code(row["type_code"])} for row in rows]
    warnings = [] if mapped else ["探测未返回列，请改用「手工声明输出列」"]
    return mapped, warnings


def custom_description(connection_name: str, tables: list[str], require_any,
                       fuzzy: bool = False) -> str:
    """自定义 SQL 接口的描述：连接 + 涉及表 + 必填组/模糊查询提示（生成与重新生成共用同一口径）。"""
    note = f"参数 {'、'.join(require_any)} 至少需传一个。" if require_any else ""
    fuzzy_note = "模糊查询已开启：字符串参数按包含匹配（空串视为未传）。" if fuzzy else ""
    return f"自定义 SQL 查询（连接 {connection_name}）；涉及表：{'、'.join(tables)}。{note}{fuzzy_note}"


async def build_custom_tool(conn, item: dict) -> tuple[dict, list[str]]:
    """自定义 SQL 接口：校验 → 参数 → 输出列（探测或手工）→ 声明。"""
    if not conn.allow_custom_sql:
        raise InvalidInputError("该连接未开启「允许自定义 SQL」，无法创建自定义 SQL 接口")

    checked = sql_guard.validate(item.get("statement"), item.get("tables"))
    params = normalize_params(item.get("sql_params"))
    sql_guard.check_declared(checked["params"], params)
    require_any = custom_require_any(item.get("require"), params)
    fuzzy = normalize_fuzzy(item.get("fuzzy"))
    warnings = list(checked["warnings"])

    statement = str(checked.get("statement") or "").strip()
    manual = normalize_output_columns(item.get("output_columns"))
    if manual:
        output_columns = manual
        warnings.append("输出列取自手工声明")
    else:
        output_columns, probe_warnings = await probe_columns(
            conn, statement, params, item.get("sample_values"))
        warnings.extend(probe_warnings)
    if not output_columns:
        raise InvalidInputError("未获取到输出列：请先探测输出或手工声明输出列")

    sql: dict = {
        "connection": conn.name,
        "op": "query",
        "mode": "custom",
        "tables": checked["tables"],
        "statement": statement,
        "params": params,
    }
    if require_any:
        sql["require_any"] = list(require_any)
    if fuzzy:
        sql["fuzzy"] = True

    tool = {
        "name": require_tool_name(item.get("tool_name"), "query_custom"),
        "title": str(item.get("title") or "").strip() or "自定义 SQL 查询",
        "description": custom_description(conn.name, list(checked["tables"]), require_any, fuzzy=fuzzy),
        "sql": sql,
        "inputSchema": params_input_schema(params, require_any, fuzzy=fuzzy),
        "outputSchema": columns_output_schema(output_columns),
    }
    return tool, warnings
