"""SQL 执行（运行面：表模式与自定义 SQL 的唯一执行器）。

分工：core 生成声明（设计面），本模块按声明执行（运行面）。因此这里**不做**语句合法性判断
（白名单/只读/参数声明已在 core 校验并写进声明），只做三件事：
1. 按声明拼装语句——标识符只来自声明并反引号转义，值一律参数化（spec FR-016）；
2. 按失败三分返回（spec FR-017）：不可达/超时/认证 → ``RuntimeError``（MCP isError，可重试）；
   业务拒绝（唯一键冲突、NOT NULL 违反） → ``fail(code, message)``（不重试）；
   成功 → ``ok({result|affected_rows})``；
3. 行数上限 500、自定义 SQL 外层强制包裹（spec FR-015/FR-028）。

连接解析、异常分类、参数绑定等**与语句拼装无关**的公共能力在 ``sql_common``（事务执行器
``tx_exec`` 共用同一份，两个执行器互不引用私有符号）。
"""

import logging

import mysql.connector

from envelope import fail, ok
from sql_common import (
    DEFAULT_LIMIT,
    MAX_ROWS,
    Reject,
    bind_fuzzy_named_params,
    bind_named_params,
    clamp_int,
    classify_error,
    connect,
    like_pattern,
    quote,
    resolve_connection,
    strip_nulls,
    strip_trailing_semicolon,
)

logger = logging.getLogger("business-mcp")


def _required(arguments: dict, names: list[str], label: str) -> list:
    missing = [name for name in names if arguments.get(name) is None]
    if missing:
        raise Reject(400, f"缺少{label}：{'、'.join(missing)}")
    return [arguments[name] for name in names]


def _fuzzy_fields_of(sql: dict) -> set[str]:
    """当前声明中参与模糊查询的字段：表模式取设计的 ``fuzzy_fields``，自定义取 string 参数。"""
    if not sql.get("fuzzy"):
        return set()
    mode = str(sql.get("mode") or "table").strip().lower()
    if mode == "custom":
        return {
            str(param.get("name")) for param in sql.get("params") or []
            if str(param.get("type")) == "string"
        }
    return {str(name) for name in sql.get("fuzzy_fields") or []}


def _is_missing(arguments: dict, name: str, fuzzy_fields: set[str]) -> bool:
    """未传；模糊模式下字符串字段的空串也按未传处理（不能变成 LIKE '%%' 匹配所有）。"""
    value = arguments.get(name)
    return value is None or (name in fuzzy_fields and value == "")


def _check_require_groups(sql: dict, arguments: dict) -> None:
    """入参必填组合（设计面声明的 ``require_all`` / ``require_any``）的运行期硬校验。

    光把 ``anyOf`` 写进 inputSchema 拦不住调用方（LLM 常只读 ``required``），
    所以这里按同一份声明真拒：缺 ``require_all`` 任一 → 400；``require_any`` 一个都没给 → 400。
    声明缺失即按「全可选」处理（存量接口零改动）。
    """
    fuzzy_fields = _fuzzy_fields_of(sql)
    required_all = sql.get("require_all") or []
    missing = [name for name in required_all if _is_missing(arguments, name, fuzzy_fields)]
    if missing:
        raise Reject(400, f"缺少必填过滤参数：{'、'.join(missing)}")

    require_any = sql.get("require_any") or []
    if require_any and all(_is_missing(arguments, name, fuzzy_fields) for name in require_any):
        raise Reject(400, f"过滤参数至少需提供以下之一：{'、'.join(require_any)}")


def _readback_sql(sql: dict, arguments: dict, last_id) -> tuple[str, list] | None:
    """新增后的回读（data-model §2.1：select 非空时返回 data.result）。"""
    select = sql.get("select") or []
    if not select:
        return None
    table = quote(sql.get("table"))
    pk = sql.get("pk") or []
    columns = ", ".join(quote(column) for column in select)
    if len(pk) == 1:
        key = pk[0]
        value = last_id if last_id else arguments.get(key)
        if value is not None:
            return f"SELECT {columns} FROM {table} WHERE {quote(key)} = %s", [value]
    conditions = [f"{quote(key)} = %s" for key in pk]
    values = _required(arguments, pk, "主键参数")
    return f"SELECT {columns} FROM {table} WHERE {' AND '.join(conditions)}", values


def build(decl: dict, arguments: dict) -> tuple[str, list, str, tuple | None]:
    """按声明拼装语句：返回 ``(sql, params, kind, readback)``。

    ``kind``：``rows``（查询）/ ``affected``（写操作，create 可能带 readback）。
    """
    sql = decl.get("sql") or {}
    op = str(sql.get("op") or "").strip().lower()

    if str(sql.get("mode") or "table").lower() == "custom":
        _check_require_groups(sql, arguments)
        optional = {str(param.get("name")) for param in sql.get("params") or [] if not param.get("required")}
        raw_statement = strip_trailing_semicolon(str(sql.get("statement") or ""))
        if sql.get("fuzzy"):
            statement, params = bind_fuzzy_named_params(
                raw_statement, arguments, sql.get("params") or [], optional)
        else:
            statement, params = bind_named_params(raw_statement, arguments, optional)
        return f"SELECT * FROM ({statement}) AS _q LIMIT {MAX_ROWS}", params, "rows", None

    table = quote(sql.get("table"))
    if op == "query":
        select = sql.get("select") or []
        if not select:
            raise Reject(400, "接口声明缺少返回列")
        _check_require_groups(sql, arguments)
        statement = f"SELECT {', '.join(quote(column) for column in select)} FROM {table}"
        params: list = []
        conditions = []
        fuzzy_fields = _fuzzy_fields_of(sql)
        for column in sql.get("where") or []:
            value = arguments.get(column)
            if value is None:
                continue
            if column in fuzzy_fields:
                if value == "":
                    continue
                conditions.append(f"{quote(column)} LIKE %s")
                params.append(like_pattern(value))
            else:
                conditions.append(f"{quote(column)} = %s")
                params.append(value)
        if conditions:
            statement += " WHERE " + " AND ".join(conditions)
        limit = clamp_int(arguments.get("limit"), default=DEFAULT_LIMIT, low=1, high=MAX_ROWS)
        offset = clamp_int(arguments.get("offset"), default=0, low=0, high=10 ** 9)
        statement += " LIMIT %s"
        params.append(limit)
        if offset:
            statement += " OFFSET %s"
            params.append(offset)
        return statement, params, "rows", None

    if op == "create":
        write = sql.get("write") or []
        if not write:
            raise Reject(400, "接口声明缺少写入列")
        # 只写调用方实际提供的列：未传的列交给库表 DEFAULT
        # （inputSchema.required 只含「非空且无默认值」的列，其余 write 列是可选的，见 data-model §2.1）
        supplied = [column for column in write if arguments.get(column) is not None]
        if not supplied:
            raise Reject(400, "缺少写入参数")
        values = [arguments[column] for column in supplied]
        columns = ", ".join(quote(column) for column in supplied)
        placeholders = ", ".join(["%s"] * len(supplied))
        statement = f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"
        return statement, values, "affected", ("readback",)

    if op in ("update", "delete"):
        pk = sql.get("pk") or []
        if not pk:
            raise Reject(400, "接口声明缺少主键，拒绝执行")
        conditions = " AND ".join(f"{quote(column)} = %s" for column in pk)
        key_values = _required(arguments, pk, "主键参数")
        if op == "update":
            write = sql.get("write") or []
            if not write:
                raise Reject(400, "修改接口至少需要一个可修改列")
            # 同 create：只有主键必填，未传的列不 SET（部分更新）
            supplied = [column for column in write if arguments.get(column) is not None]
            if not supplied:
                raise Reject(400, "缺少修改参数")
            assignments = ", ".join(f"{quote(column)} = %s" for column in supplied)
            values = [arguments[column] for column in supplied]
            return f"UPDATE {table} SET {assignments} WHERE {conditions}", [*values, *key_values], "affected", None
        return f"DELETE FROM {table} WHERE {conditions}", key_values, "affected", None

    raise Reject(400, f"不支持的操作：{op}")


def _run(conn_info: dict, statement: str, params: list, kind: str,
         readback: tuple | None, decl: dict, arguments: dict) -> dict:
    conn = connect(conn_info)
    cursor = None
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(statement, params)
        if kind == "rows":
            rows = cursor.fetchall() or []
            if len(rows) >= MAX_ROWS:
                logger.warning("查询命中行数达上限 %s，可能被截断（接口 %s）", MAX_ROWS, decl.get("name"))
            return {"result": strip_nulls(rows)}
        affected = cursor.rowcount or 0
        if not readback:
            return {"affected_rows": affected}
        sql = decl.get("sql") or {}
        request = _readback_sql(sql, arguments, cursor.lastrowid)
        if request is None:
            return {"affected_rows": affected}
        cursor.execute(*request)
        return {"result": strip_nulls(cursor.fetchall() or [])}
    finally:
        if cursor is not None:
            try:
                cursor.close()
            except Exception:  # noqa: BLE001
                logger.debug("关闭游标失败", exc_info=True)
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            logger.debug("关闭连接失败", exc_info=True)


def execute(decl: dict, arguments: dict, config_dir) -> dict:
    """执行一次工具调用，返回统一信封（``ok`` / ``fail``）；可重试故障抛 ``RuntimeError``。"""
    arguments = dict(arguments or {})
    sql = decl.get("sql") or {}
    try:
        conn_info = resolve_connection(str(sql.get("connection") or ""), config_dir)
        statement, params, kind, readback = build(decl, arguments)
    except Reject as exc:
        return fail(exc.code, exc.message)

    try:
        payload = _run(conn_info, statement, params, kind, readback, decl, arguments)
    except mysql.connector.Error as exc:
        code, message = classify_error(exc)
        if code is None:
            raise RuntimeError(message) from exc
        return fail(code, message)
    return ok(payload)
