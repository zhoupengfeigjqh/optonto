"""SQL 执行（运行面：全仓唯一执行用户 SQL 的地方）。

分工：core 生成声明（设计面），本模块按声明执行（运行面）。因此这里**不做**语句合法性判断
（白名单/只读/参数声明已在 core 校验并写进声明），只做三件事：
1. 按声明拼装语句——标识符只来自声明并反引号转义，值一律参数化（spec FR-016）；
2. 按失败三分返回（spec FR-017）：不可达/超时/认证 → ``RuntimeError``（MCP isError，可重试）；
   业务拒绝（唯一键冲突、NOT NULL 违反） → ``fail(code, message)``（不重试）；
   成功 → ``ok({result|affected_rows})``；
3. 行数上限 500、自定义 SQL 外层强制包裹（spec FR-015/FR-028）。

连接参数从 ``BUSINESS_CONFIG_DIR/database/connections.json`` 按连接名读取（与 core 同一份清单，
接口只存连接名、不复制密码，plan D8）。
"""

import json
import logging
from pathlib import Path

import mysql.connector

from envelope import fail, ok

logger = logging.getLogger("business-mcp")

# 与 core ``services/interface_schema.py`` 同一口径（spec FR-015/FR-028：上限 500、默认 100）
MAX_ROWS = 500
DEFAULT_LIMIT = 100
CONNECT_TIMEOUT_S = 10

# 可重试（isError）的错误码：连不上、认证、锁等待、连接中断
RETRYABLE_ERRNOS = frozenset({1040, 1045, 1205, 1213, 2002, 2003, 2005, 2013, 2055})

# 业务拒绝（不可重试）的参数类错误码：缺失必填列、NOT NULL、值超长、类型不符
# （spec FR-017 把「参数缺失」明确归入业务拒绝；重试同一入参永远不会成功）
ARGUMENT_ERRNOS = frozenset({1048, 1264, 1364, 1366, 1406})


class Reject(Exception):
    """业务拒绝（参数缺失、约束冲突）：返回 ``success=false``，不重试。"""

    def __init__(self, code, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


def _quote(name: str) -> str:
    """反引号转义：标识符不能参数化，只能白名单（core 已校验）+ 转义。"""
    return "`" + str(name).replace("`", "``") + "`"


def _clamp_int(value, *, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def resolve_connection(name: str, config_dir) -> dict:
    """按连接名读取连接参数；找不到（或清单损坏）即 ``RuntimeError``（isError）。"""
    path = Path(config_dir) / "database" / "connections.json"
    if not path.exists():
        raise RuntimeError(f"业务连接清单不存在：{path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"业务连接清单无法解析：{path}（{exc}）") from exc
    if not isinstance(raw, list):
        raise RuntimeError(f"业务连接清单格式错误（应为数组）：{path}")
    for entry in raw:
        if isinstance(entry, dict) and str(entry.get("name")) == name:
            return entry
    raise RuntimeError(f"业务连接不存在：{name}")


def _connect(conn: dict):
    return mysql.connector.connect(
        host=conn.get("host"),
        port=int(conn.get("port") or 3306),
        user=conn.get("username"),
        password=conn.get("password") or "",
        database=conn.get("database") or None,
        connection_timeout=CONNECT_TIMEOUT_S,
        charset="utf8mb4",
        autocommit=True,
    )


def _required(arguments: dict, names: list[str], label: str) -> list:
    missing = [name for name in names if arguments.get(name) is None]
    if missing:
        raise Reject(400, f"缺少{label}：{'、'.join(missing)}")
    return [arguments[name] for name in names]


def _check_require_groups(sql: dict, arguments: dict) -> None:
    """入参必填组合（设计面声明的 ``require_all`` / ``require_any``）的运行期硬校验。

    光把 ``anyOf`` 写进 inputSchema 拦不住调用方（LLM 常只读 ``required``），
    所以这里按同一份声明真拒：缺 ``require_all`` 任一 → 400；``require_any`` 一个都没给 → 400。
    声明缺失即按「全可选」处理（存量接口零改动）。
    """
    required_all = sql.get("require_all") or []
    missing = [name for name in required_all if arguments.get(name) is None]
    if missing:
        raise Reject(400, f"缺少必填过滤参数：{'、'.join(missing)}")

    require_any = sql.get("require_any") or []
    if require_any and all(arguments.get(name) is None for name in require_any):
        raise Reject(400, f"过滤参数至少需提供以下之一：{'、'.join(require_any)}")


def _readback_sql(sql: dict, arguments: dict, last_id) -> tuple[str, list] | None:
    """新增后的回读（data-model §2.1：select 非空时返回 data.result）。"""
    select = sql.get("select") or []
    if not select:
        return None
    table = _quote(sql.get("table"))
    pk = sql.get("pk") or []
    columns = ", ".join(_quote(column) for column in select)
    if len(pk) == 1:
        key = pk[0]
        value = last_id if last_id else arguments.get(key)
        if value is not None:
            return f"SELECT {columns} FROM {table} WHERE {_quote(key)} = %s", [value]
    conditions = [f"{_quote(key)} = %s" for key in pk]
    values = _required(arguments, pk, "主键参数")
    return f"SELECT {columns} FROM {table} WHERE {' AND '.join(conditions)}", values


def _strip_trailing_semicolon(statement: str) -> str:
    """裁掉语句末尾的分号：自定义 SQL 会被包成 ``SELECT * FROM (<statement>) AS _q``。

    内层多一个分号就是 MySQL 1064（``near ') AS _q LIMIT 500'``）。core 落盘时已规范化，
    这里再兜一层是为了**存量接口**（2026-12-10 之前落盘、末尾带分号的）也能直接跑。
    只裁末尾：中间的分号属多语句，core ``sql_guard`` 已拒绝，本层不重复判定。
    """
    text = (statement or "").strip()
    while text.endswith(";"):
        text = text[:-1].rstrip()
    return text


def _bind_custom(statement: str, arguments: dict, optional: set[str] | None = None) -> tuple[str, list]:
    """``:name`` → 驱动占位符 ``%s``（同名重复按位置重复绑定；值不进入 SQL 文本）。

    ``optional`` 是声明里未标 ``required`` 的参数：未传时绑定 ``None``（SQL NULL），
    让语句可以写 ``(:p IS NULL OR x = :p)`` 这类条件式过滤——「至少传一个」组要靠它才成立。
    已标 ``required`` 的缺参仍然 400，口径与 ``inputSchema.required`` 一致。

    注释（``--`` / ``/* */``）整体跳过：core 校验阶段就不把注释里的 ``:x`` 当参数，
    这里若照扫，用户写「-- 备注 :x」会变成运行期 400「缺少参数值：x」。
    """
    optional = optional or set()
    params: list = []
    out: list[str] = []
    index, length = 0, len(statement)
    quote = ""
    while index < length:
        char = statement[index]
        if quote:
            out.append(char)
            if char == "\\" and index + 1 < length:
                out.append(statement[index + 1])
                index += 2
                continue
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in ("'", '"', "`"):
            quote = char
            out.append(char)
            index += 1
            continue
        if statement.startswith("--", index):
            end = statement.find("\n", index)
            end = length if end < 0 else end
            out.append(statement[index:end])
            index = end
            continue
        if statement.startswith("/*", index):
            end = statement.find("*/", index + 2)
            end = length if end < 0 else end + 2
            out.append(statement[index:end])
            index = end
            continue
        if char == ":" and index + 1 < length and (statement[index + 1].isalpha() or statement[index + 1] == "_"):
            end = index + 1
            while end < length and (statement[end].isalnum() or statement[end] == "_"):
                end += 1
            name = statement[index + 1:end]
            if name not in arguments and name not in optional:
                raise Reject(400, f"缺少参数值：{name}")
            out.append("%s")
            params.append(arguments.get(name))
            index = end
            continue
        out.append(char)
        index += 1
    return "".join(out), params


def build(decl: dict, arguments: dict) -> tuple[str, list, str, tuple | None]:
    """按声明拼装语句：返回 ``(sql, params, kind, readback)``。

    ``kind``：``rows``（查询）/ ``affected``（写操作，create 可能带 readback）。
    """
    sql = decl.get("sql") or {}
    op = str(sql.get("op") or "").strip().lower()

    if str(sql.get("mode") or "table").lower() == "custom":
        _check_require_groups(sql, arguments)
        optional = {str(param.get("name")) for param in sql.get("params") or [] if not param.get("required")}
        statement, params = _bind_custom(
            _strip_trailing_semicolon(str(sql.get("statement") or "")), arguments, optional)
        return f"SELECT * FROM ({statement}) AS _q LIMIT {MAX_ROWS}", params, "rows", None

    table = _quote(sql.get("table"))
    if op == "query":
        select = sql.get("select") or []
        if not select:
            raise Reject(400, "接口声明缺少返回列")
        _check_require_groups(sql, arguments)
        statement = f"SELECT {', '.join(_quote(column) for column in select)} FROM {table}"
        params: list = []
        conditions = []
        for column in sql.get("where") or []:
            if arguments.get(column) is not None:
                conditions.append(f"{_quote(column)} = %s")
                params.append(arguments[column])
        if conditions:
            statement += " WHERE " + " AND ".join(conditions)
        limit = _clamp_int(arguments.get("limit"), default=DEFAULT_LIMIT, low=1, high=MAX_ROWS)
        offset = _clamp_int(arguments.get("offset"), default=0, low=0, high=10 ** 9)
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
        columns = ", ".join(_quote(column) for column in supplied)
        placeholders = ", ".join(["%s"] * len(supplied))
        statement = f"INSERT INTO {table} ({columns}) VALUES ({placeholders})"
        return statement, values, "affected", ("readback",)

    if op in ("update", "delete"):
        pk = sql.get("pk") or []
        if not pk:
            raise Reject(400, "接口声明缺少主键，拒绝执行")
        conditions = " AND ".join(f"{_quote(column)} = %s" for column in pk)
        key_values = _required(arguments, pk, "主键参数")
        if op == "update":
            write = sql.get("write") or []
            if not write:
                raise Reject(400, "修改接口至少需要一个可修改列")
            # 同 create：只有主键必填，未传的列不 SET（部分更新）
            supplied = [column for column in write if arguments.get(column) is not None]
            if not supplied:
                raise Reject(400, "缺少修改参数")
            assignments = ", ".join(f"{_quote(column)} = %s" for column in supplied)
            values = [arguments[column] for column in supplied]
            return f"UPDATE {table} SET {assignments} WHERE {conditions}", [*values, *key_values], "affected", None
        return f"DELETE FROM {table} WHERE {conditions}", key_values, "affected", None

    raise Reject(400, f"不支持的操作：{op}")


def _strip_nulls(value):
    """递归剔除 null（可选字段缺省=不存在，与既有 business-mcp 口径一致）。"""
    if isinstance(value, dict):
        return {key: _strip_nulls(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [_strip_nulls(item) for item in value]
    return value


def _short(exc: Exception) -> str:
    text = str(exc).strip().splitlines()
    return (text[0] if text else exc.__class__.__name__)[:200]


def _classify(exc: mysql.connector.Error) -> tuple[int | None, str]:
    """驱动异常 → (业务拒绝码, 文案)；返回 ``None`` 表示可重试（isError）。"""
    errno = getattr(exc, "errno", None)
    short = _short(exc)
    if isinstance(exc, mysql.connector.IntegrityError):
        return 409, f"业务约束冲突：{short}"
    if isinstance(exc, mysql.connector.DataError):
        return 400, f"参数与列类型不匹配：{short}"
    if errno in ARGUMENT_ERRNOS:
        return 400, f"参数缺失或不合法：{short}"
    if isinstance(exc, mysql.connector.InterfaceError) or errno in RETRYABLE_ERRNOS:
        return None, f"业务数据库不可达或超时（errno={errno}）：{short}"
    return None, f"业务数据库执行失败（errno={errno}）：{short}"


def _run(conn_info: dict, statement: str, params: list, kind: str,
         readback: tuple | None, decl: dict, arguments: dict) -> dict:
    conn = _connect(conn_info)
    cursor = None
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(statement, params)
        if kind == "rows":
            rows = cursor.fetchall() or []
            if len(rows) >= MAX_ROWS:
                logger.warning("查询命中行数达上限 %s，可能被截断（接口 %s）", MAX_ROWS, decl.get("name"))
            return {"result": _strip_nulls(rows)}
        affected = cursor.rowcount or 0
        if not readback:
            return {"affected_rows": affected}
        sql = decl.get("sql") or {}
        request = _readback_sql(sql, arguments, cursor.lastrowid)
        if request is None:
            return {"affected_rows": affected}
        cursor.execute(*request)
        return {"result": _strip_nulls(cursor.fetchall() or [])}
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
        code, message = _classify(exc)
        if code is None:
            raise RuntimeError(message) from exc
        return fail(code, message)
    return ok(payload)
