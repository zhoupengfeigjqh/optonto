"""数据库接口业务层：接口定义的生成、落盘、级联与对外投影。

落盘 ``.data/business_interfaces/interfaces.yaml``：core 写（设计面，schema 唯一权威），
business-mcp 只读挂载消费（运行面，唯一 SQL 落点）。

口径（spec 013 / 章程 II、VI）：
- **分层**：文件 I/O 只经 ``fs_store``（原子替换）；表结构只经 ``services.database_connections``；
  本层不执行用户 SQL，只有探测走 ``LIMIT 0``（plan D19）；
- **容错**：文件缺失/为空 = 空清单；内容损坏 = ``InternalError``（500），不得静默降级——
  静默成空清单会让下次写入抹掉人工编辑的内容（FR-018/FR-020）；
- **并发**：「读 → 改 → 写」整段在模块级锁内完成（单进程假设，与 012 一致）；
- **重启**：落盘成功后重启 business-mcp；重启失败不回滚文件，结果如实放进响应。
"""

import logging
import threading
from datetime import datetime, timezone

from config import DATA_DIR
from errors import DomainError, InternalError, InvalidInputError, NotFoundError, ResourceConflictError
from repositories import fs_store
from services import database_connections, mcp_lifecycle, sql_guard
from services.interface_schema import (
    OP_TITLES,
    build_tools,
    columns_output_schema,
    custom_require_any,
    json_schema_of_type_code,
    normalize_output_columns,
    normalize_params,
    params_input_schema,
    require_tool_name,
    source_tables,
)

logger = logging.getLogger("core-backend")

BUSINESS_INTERFACES_DIR = DATA_DIR / "business_interfaces"
INTERFACES_FILE = BUSINESS_INTERFACES_DIR / "interfaces.yaml"

_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ─── 文件读写 ────────────────────────────────────────────────────────────────


def read_all() -> list[dict]:
    """读取全部接口定义；缺失/空文件 → ``[]``，损坏/结构非法 → ``InternalError``（500）。

    只读：本函数不写文件（FR-020），人工编辑与注释在重启前原样保留。
    """
    try:
        raw = fs_store.read_yaml_strict(INTERFACES_FILE)
    except FileNotFoundError:
        return []
    except fs_store.CorruptedFileError as exc:
        logger.warning("接口清单无法解析：%s（%s）", INTERFACES_FILE, exc.reason)
        raise InternalError(f"接口清单无法解析：{INTERFACES_FILE.name}（{exc.reason}）") from exc

    if raw is None:
        return []
    if not isinstance(raw, dict):
        raise InternalError("接口清单格式错误：顶层应为对象且含 tools 数组")

    tools = raw.get("tools")
    if tools is None:
        return []
    if not isinstance(tools, list):
        raise InternalError("接口清单格式错误：tools 应为数组")
    for index, entry in enumerate(tools):
        if not isinstance(entry, dict):
            raise InternalError(f"接口清单格式错误：tools[{index}] 应为对象")
    return tools


def _write_all(tools: list[dict]) -> None:
    """整段原子替换（``fs_store`` 临时文件 + ``os.replace``）。调用方持 ``_LOCK``。"""
    fs_store.write_yaml(INTERFACES_FILE, {"tools": tools})


def _sql_of(tool: dict) -> dict:
    sql = tool.get("sql")
    return sql if isinstance(sql, dict) else {}


def _tools_of(connection_name: str) -> list[dict]:
    return [tool for tool in read_all() if _sql_of(tool).get("connection") == connection_name]


# ─── 自定义 SQL 的探测 ────────────────────────────────────────────────────────


async def _probe_columns(conn, statement: str, params: list[dict], sample_values) -> tuple[list[dict], list[str]]:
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


def _custom_description(connection_name: str, tables: list[str], require_any) -> str:
    """自定义 SQL 接口的描述：连接 + 涉及表 + 必填组提示（生成与重新生成共用同一口径）。"""
    note = f"参数 {'、'.join(require_any)} 至少需传一个。" if require_any else ""
    return f"自定义 SQL 查询（连接 {connection_name}）；涉及表：{'、'.join(tables)}。{note}"


async def _build_custom_tool(conn, item: dict) -> tuple[dict, list[str]]:
    """自定义 SQL 接口（FR-022~FR-028）：校验 → 参数 → 输出列（探测或手工）→ 声明。"""
    if not conn.allow_custom_sql:
        raise InvalidInputError("该连接未开启「允许自定义 SQL」，无法创建自定义 SQL 接口")

    checked = sql_guard.validate(item.get("statement"), item.get("tables"))
    params = normalize_params(item.get("sql_params"))
    sql_guard.check_declared(checked["params"], params)
    require_any = custom_require_any(item.get("require"), params)
    warnings = list(checked["warnings"])

    statement = str(checked.get("statement") or "").strip()
    manual = normalize_output_columns(item.get("output_columns"))
    if manual:
        output_columns = manual
        warnings.append("输出列取自手工声明")
    else:
        output_columns, probe_warnings = await _probe_columns(conn, statement, params, item.get("sample_values"))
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

    tool = {
        "name": require_tool_name(item.get("tool_name"), "query_custom"),
        "title": str(item.get("title") or "").strip() or "自定义 SQL 查询",
        "description": _custom_description(conn.name, list(checked["tables"]), require_any),
        "sql": sql,
        "inputSchema": params_input_schema(params, require_any),
        "outputSchema": columns_output_schema(output_columns),
    }
    return tool, warnings


async def _assemble(conn, schema: dict | None, ops) -> tuple[list[dict], list[str]]:
    """把请求里的操作数组编成工具声明（单表 + 自定义两条分支，操作不得重复）。

    ``schema`` 只有表模式用得上；纯自定义 SQL 传 ``None``（见 ``_load_table_schema``）。
    """
    ops = list(ops or [])
    if not ops:
        raise InvalidInputError("请至少选择一个操作")

    table_ops: list[dict] = []
    custom_ops: list[dict] = []
    seen: set[str] = set()
    for item in ops:
        if not isinstance(item, dict):
            raise InvalidInputError("操作声明必须是对象")
        op = str(item.get("op") or "").strip().lower()
        if op not in OP_TITLES:
            raise InvalidInputError(f"不支持的操作：{op or '（空）'}")
        if op in seen:
            raise InvalidInputError(f"重复的操作：{op}")
        seen.add(op)
        if _is_custom_op(item):
            if op != "query":
                raise InvalidInputError("自定义 SQL 仅支持查询操作")
            custom_ops.append(item)
        else:
            table_ops.append(item)

    if table_ops and schema is None:
        # 防御：调用方漏了 _load_table_schema（正常路径不会到这里）
        raise InvalidInputError("请先选择数据表")
    tools, warnings = build_tools(conn.name, schema, table_ops) if table_ops else ([], [])
    for item in custom_ops:
        tool, custom_warnings = await _build_custom_tool(conn, item)
        tools.append(tool)
        warnings.extend(custom_warnings)
    return tools, warnings


def _require_table(payload: dict) -> str:
    table = str(payload.get("table") or "").strip()
    if not table:
        raise InvalidInputError("请先选择数据表")
    return table


def _is_custom_op(item: dict) -> bool:
    return str(item.get("mode") or "table").strip().lower() == "custom"


def _needs_table_schema(ops) -> bool:
    """是否需要单表结构：存在任一**表模式**操作才需要。

    纯自定义 SQL 的表清单在 ``op.tables``（白名单）里，生成声明只用到 ``statement`` 与输出列，
    不需要 ``table``——若在这里要求选表，自定义分支就永远进不了 ``_assemble``。
    """
    return any(not _is_custom_op(item) for item in (ops or []) if isinstance(item, dict))


async def _load_table_schema(conn, payload: dict) -> dict | None:
    """按操作类型决定是否读单表结构（表模式必读；纯自定义 SQL 返回 ``None``）。"""
    if not _needs_table_schema(payload.get("ops")):
        return None
    return await database_connections.get_table_schema(conn.name, _require_table(payload))


# ─── 生成 / 预览 ─────────────────────────────────────────────────────────────


async def preview_interfaces(connection_name: str, payload: dict) -> dict:
    """预览（只读）：生成的工具 + 同名冲突 + 非阻断提示；不落盘、不重启。"""
    conn = database_connections.find_connection(connection_name)
    schema = await _load_table_schema(conn, payload)
    tools, warnings = await _assemble(conn, schema, payload.get("ops"))
    existing = {str(tool.get("name")) for tool in read_all()}
    conflicts = [tool["name"] for tool in tools if tool["name"] in existing]
    return {"tools": tools, "conflicts": conflicts, "warnings": warnings}


async def create_interfaces(connection_name: str, payload: dict) -> dict:
    """生成并落盘（先落盘、后重启）：冲突需 ``overwrite=true``；返回 created/updated/total/restart。"""
    conn = database_connections.find_connection(connection_name)
    schema = await _load_table_schema(conn, payload)
    tools, _warnings = await _assemble(conn, schema, payload.get("ops"))
    overwrite = bool(payload.get("overwrite"))
    stamp = _now()

    with _LOCK:
        current = read_all()
        index = {str(tool.get("name")): i for i, tool in enumerate(current)}
        conflicts = [tool["name"] for tool in tools if tool["name"] in index]
        if conflicts and not overwrite:
            raise ResourceConflictError(f"冲突的工具名：{'、'.join(conflicts)}（确认覆盖请传 overwrite=true）")

        created: list[str] = []
        updated: list[str] = []
        for tool in tools:
            name = tool["name"]
            if name in index:
                entry = current[index[name]]
                current[index[name]] = {
                    **tool,
                    "created_at": entry.get("created_at") or stamp,
                    "updated_at": stamp,
                }
                updated.append(name)
            else:
                index[name] = len(current)
                current.append({**tool, "created_at": stamp, "updated_at": stamp})
                created.append(name)
        _write_all(current)
        total = len(current)

    restart = await mcp_lifecycle.restart_business()
    return {"created": created, "updated": updated, "total": total, "restart": restart}


# ─── 列表 / 汇总 ────────────────────────────────────────────────────────────


def _project(tool: dict, existing: set[str] | None) -> dict:
    sql = _sql_of(tool)
    input_props = ((tool.get("inputSchema") or {}).get("properties") or {})
    output_props = ((tool.get("outputSchema") or {}).get("properties") or {})
    if "result" in output_props:
        output_count = len((((output_props["result"] or {}).get("items") or {}).get("properties") or {}))
    else:
        output_count = len(output_props)

    tables = source_tables(sql)
    item = {
        "name": str(tool.get("name") or ""),
        "title": str(tool.get("title") or ""),
        "description": str(tool.get("description") or ""),
        "op": str(sql.get("op") or ""),
        "tables": tables,
        "connection": str(sql.get("connection") or ""),
        # limit/offset 是生成器追加的寻呼参数，不计入业务入参个数
        "param_count": len([key for key in input_props if key not in ("limit", "offset")]),
        "output_count": output_count,
        "created_at": str(tool.get("created_at") or ""),
        "updated_at": str(tool.get("updated_at") or ""),
        "inputSchema": tool.get("inputSchema") or {},
        "outputSchema": tool.get("outputSchema") or {},
    }
    # 缺省 = 未知（表检查失败或没有涉及表），不得写成"已删除"
    missing = [name for name in tables if existing is not None and name not in existing]
    if missing:
        item["missing_tables"] = missing
    return item


async def list_interfaces(connection_name: str) -> dict:
    """该连接下的接口列表（只读，不重启）：带计数、schema 与 ``missing_tables`` 标注。"""
    conn = database_connections.find_connection(connection_name)
    tools = _tools_of(conn.name)

    existing: set[str] | None = None
    tables = sorted({name for tool in tools for name in source_tables(_sql_of(tool))})
    if tables:
        try:
            existing = await database_connections.existing_tables(conn.name, tables)
        except DomainError as exc:  # 表检查失败不阻断列表，只是不给 missing_tables
            logger.warning("表存在性检查失败（列表照常返回）：%s", exc)

    items = [_project(tool, existing) for tool in tools]
    items.sort(key=lambda item: item["created_at"])
    return {"connection": conn.name, "database": conn.database, "interfaces": items}


def summary_interfaces() -> dict:
    """全部连接的接口计数（一次汇总，供卡片展示；FR-009 不得逐连接请求）。"""
    buckets: dict[str, dict] = {}
    for tool in read_all():
        sql = _sql_of(tool)
        connection = str(sql.get("connection") or "").strip()
        if not connection:
            continue
        bucket = buckets.setdefault(connection, {
            "connection": connection,
            "total": 0,
            "by_op": {op: 0 for op in OP_TITLES},
        })
        bucket["total"] += 1
        op = str(sql.get("op") or "")
        if op in bucket["by_op"]:
            bucket["by_op"][op] += 1
    return {"connections": [buckets[key] for key in sorted(buckets)]}


# ─── 删除 / 重新生成 ────────────────────────────────────────────────────────


async def delete_interface(connection_name: str, tool_name: str) -> dict:
    """删除接口并重启（重启失败不回滚：文件已是删除后状态，可重试）。"""
    conn = database_connections.find_connection(connection_name)
    with _LOCK:
        current = read_all()
        index = next(
            (i for i, tool in enumerate(current)
             if str(tool.get("name")) == tool_name and _sql_of(tool).get("connection") == conn.name),
            None,
        )
        if index is None:
            raise NotFoundError(f"接口不存在：{tool_name}")
        current.pop(index)
        _write_all(current)
        total = len(current)

    restart = await mcp_lifecycle.restart_business()
    return {"removed": tool_name, "total": total, "restart": restart}


def _op_input_from_sql(sql: dict) -> dict:
    """把已落盘的 ``sql`` 还原成 ``build_tools`` 的入参（保留用户当初的列选择）。

    ``tool_name`` / ``title`` 不在这里回带：``regenerate_interface`` 用落盘值覆盖生成结果，
    在入参里再传一份只会被覆盖（同一事实两处表达）。
    """
    op = str(sql.get("op") or "")
    item: dict = {"op": op}
    if op == "query":
        item["params"] = list(sql.get("where") or [])
        item["output_fields"] = list(sql.get("select") or [])
        # 必填方式必须回带，否则「重新生成」会把用户配的 any/all 静默抹掉
        if sql.get("require_any"):
            item["require"] = {"mode": "any", "fields": list(sql["require_any"])}
        elif sql.get("require_all"):
            item["require"] = {"mode": "all", "fields": list(sql["require_all"])}
    elif op == "create":
        item["params"] = list(sql.get("write") or [])
        item["output_fields"] = list(sql.get("select") or [])
    elif op == "update":
        item["params"] = list(sql.get("write") or [])
    return item


async def regenerate_interface(connection_name: str, tool_name: str) -> dict:
    """按当前表结构重算 schema（保留 name/title/created_at），随后重启（FR-021、plan D16）。"""
    conn = database_connections.find_connection(connection_name)
    entry = next(
        (tool for tool in read_all()
         if str(tool.get("name")) == tool_name and _sql_of(tool).get("connection") == conn.name),
        None,
    )
    if entry is None:
        raise NotFoundError(f"接口不存在：{tool_name}")

    sql = _sql_of(entry)
    stamp = _now()
    if str(sql.get("mode") or "table").lower() == "custom":
        # 同步表结构时一并刷新「涉及表」：语句可能改了、库里的表也可能增删，
        # 表清单与描述文案必须跟着解析结果走，否则列表里显示的是旧表。
        tables = list(sql_guard.validate(sql.get("statement"), sql.get("tables"))["tables"])
        updated_sql = {**sql, "tables": tables}
        updated = {
            **entry,
            "sql": updated_sql,
            "description": _custom_description(conn.name, tables, updated_sql.get("require_any") or []),
            "updated_at": stamp,
        }
    else:
        schema = await database_connections.get_table_schema(conn.name, str(sql.get("table") or ""))
        tools, _warnings = build_tools(conn.name, schema, [_op_input_from_sql(sql)])
        tool = tools[0]
        updated = {
            **tool,
            "name": str(entry.get("name")),
            "title": str(entry.get("title") or tool["title"]),
            "created_at": entry.get("created_at") or stamp,
            "updated_at": stamp,
        }

    with _LOCK:
        current = read_all()
        index = next((i for i, tool in enumerate(current) if str(tool.get("name")) == tool_name), None)
        if index is None:
            raise NotFoundError(f"接口不存在：{tool_name}")
        current[index] = updated
        _write_all(current)

    restart = await mcp_lifecycle.restart_business()
    return {
        "interface": {"name": updated["name"], "updated_at": updated["updated_at"]},
        "restart": restart,
    }


# ─── 级联（连接改名 / 删除）──────────────────────────────────────────────────


def rename_connection(old_name: str, new_name: str) -> int:
    """连接改名 → 级联更新 ``sql.connection``；不重启（工具名与 schema 不变，data-model §7）。"""
    with _LOCK:
        current = read_all()
        changed = 0
        for tool in current:
            sql = tool.get("sql")
            if isinstance(sql, dict) and sql.get("connection") == old_name:
                sql["connection"] = new_name
                changed += 1
        if changed:
            _write_all(current)
    if changed:
        logger.info("连接改名级联更新接口：%s → %s（%s 个）", old_name, new_name, changed)
    return changed


def delete_by_connection(connection_name: str) -> int:
    """连接删除 → 级联删除其全部接口；重启由调用方在你确认后执行。"""
    with _LOCK:
        current = read_all()
        kept = [tool for tool in current if _sql_of(tool).get("connection") != connection_name]
        removed = len(current) - len(kept)
        if removed:
            _write_all(kept)
    if removed:
        logger.info("连接删除级联移除接口：%s（%s 个）", connection_name, removed)
    return removed


# ─── 自定义 SQL 辅助端点（不落盘、不重启）────────────────────────────────────


async def validate_sql(connection_name: str, payload: dict) -> dict:
    """校验自定义 SQL：解析 / 白名单 / 只读 / 参数提取（契约 §8.1）。"""
    conn = database_connections.find_connection(connection_name)
    if not conn.allow_custom_sql:
        raise InvalidInputError("该连接未开启「允许自定义 SQL」，无法使用自定义 SQL")
    return sql_guard.validate(payload.get("statement"), payload.get("tables"))


async def probe_sql(connection_name: str, payload: dict) -> dict:
    """零行探测输出列（契约 §8.2）：手工声明优先，二者不得同时为空。"""
    conn = database_connections.find_connection(connection_name)
    if not conn.allow_custom_sql:
        raise InvalidInputError("该连接未开启「允许自定义 SQL」，无法探测输出")

    checked = sql_guard.validate(payload.get("statement"), payload.get("tables"))
    params = normalize_params(payload.get("params"))
    sql_guard.check_declared(checked["params"], params)

    manual = normalize_output_columns(payload.get("output_columns"))
    if manual:
        return {
            "columns": manual,
            "outputSchema": columns_output_schema(manual),
            "warnings": ["输出列取自手工声明"],
        }

    columns, warnings = await _probe_columns(
        conn, str(checked.get("statement") or "").strip(), params, payload.get("sample_values"))
    if not columns:
        raise InvalidInputError("未获取到输出列：请提供示例值重试，或手工声明输出列")
    return {
        "columns": [{"name": column["name"], "type": column["type"]} for column in columns],
        "outputSchema": columns_output_schema(columns),
        "warnings": list(checked["warnings"]) + warnings,
    }
