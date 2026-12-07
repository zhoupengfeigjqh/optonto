"""MySQL 外部集成层（数据访问层）。

章程 II 的唯一落点：**本模块是全仓唯一 `import mysql.connector` 的地方**，
业务层只经本模块的函数与领域异常交互，接口层不直接调用。

驱动是同步阻塞的：调用方（``services.database_connections``）必须用
``asyncio.to_thread`` 包一层，再用 ``asyncio.wait_for`` 兜住总耗时（spec FR-022，10 秒）。

元数据只走 ``information_schema`` 与 ``SHOW CREATE TABLE``：不执行任何用户 SQL，
表名必须先在本库表清单里命中（``research.md`` D9），再按反引号转义拼进 DDL 语句。
"""

import logging
from typing import NoReturn

import mysql.connector

from errors import (
    InvalidInputError,
    NotFoundError,
    ServiceUnavailableError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)

logger = logging.getLogger("core-backend")

MYSQL_TYPE = "mysql"

# 系统库不进入可选列表（spec Assumptions）
SYSTEM_DATABASES = frozenset({"information_schema", "performance_schema", "mysql", "sys"})

# 单点超时口径：建连与整段操作都是 10 秒（spec FR-022 / research D4）
MYSQL_CONNECT_TIMEOUT_S = 10
MYSQL_OPERATION_TIMEOUT_S = 10

# errno 分类（spec FR-021：失败原因必须可区分）
_AUTH_ERRNOS = frozenset({1044, 1045})
_UNKNOWN_DATABASE_ERRNO = 1049
_UNREACHABLE_ERRNOS = frozenset({2002, 2003, 2005})
_CONNECTION_LOST_ERRNOS = frozenset({2013, 2055})


def _connect(*, host: str, port: int, username: str, password: str, database: str | None = None):
    """建立连接；用完必须显式 close（调用方用 finally 保证）。"""
    return mysql.connector.connect(
        host=host,
        port=int(port),
        user=username,
        password=password,
        database=database or None,
        connection_timeout=MYSQL_CONNECT_TIMEOUT_S,
        charset="utf8mb4",
        autocommit=True,
    )


def _short_reason(exc: Exception) -> str:
    """异常文本截断：过长会污染错误体，也不应带出连接参数。"""
    text = str(exc).strip().splitlines()
    return (text[0] if text else exc.__class__.__name__)[:200]


def translate_error(exc: Exception, *, host: str = "", port: int | None = None, database: str = "") -> NoReturn:
    """把驱动异常映射为领域异常（错误文案见 ``contracts/rest-api.md`` 的分类表）。

    说明：API 失败必须以错误表达，不得以 2xx + 失败体掩盖（章程 VI）；因此本函数恒抛。
    """
    errno = getattr(exc, "errno", None)
    text = str(exc).lower()

    if errno in _AUTH_ERRNOS:
        raise InvalidInputError("数据库认证失败：用户名或密码错误，或该用户无权访问该库") from exc
    if errno == _UNKNOWN_DATABASE_ERRNO:
        raise InvalidInputError(f"目标数据库不存在：{database}") from exc
    if "timed out" in text or "timeout" in text:
        raise UpstreamTimeoutError("数据库") from exc
    if errno in _UNREACHABLE_ERRNOS or errno in _CONNECTION_LOST_ERRNOS:
        raise UpstreamUnavailableError("数据库", f"{host}:{port}") from exc
    if isinstance(exc, mysql.connector.InterfaceError):
        raise UpstreamUnavailableError("数据库", f"{host}:{port}") from exc
    logger.warning("数据库操作失败（errno=%s）：%s", errno, _short_reason(exc))
    raise ServiceUnavailableError(f"数据库操作失败：{_short_reason(exc)}") from exc


def _run(work, *, host: str, port: int, database: str = ""):
    """执行一次驱动操作，异常统一翻译后抛出。"""
    try:
        return work()
    except Exception as exc:  # noqa: BLE001 —— 驱动异常种类多，统一按 errno 分类
        translate_error(exc, host=host, port=port, database=database)


def _query(*, host: str, port: int, username: str, password: str, sql: str, params: tuple = (),
           database: str = "", fetch: str = "all"):
    """跑一条只读查询；``fetch="one"`` 取单行。"""
    conn = None

    def work():
        nonlocal conn
        conn = _connect(host=host, port=port, username=username, password=password, database=database or None)
        cursor = conn.cursor()
        try:
            cursor.execute(sql, params)
            return cursor.fetchone() if fetch == "one" else cursor.fetchall()
        finally:
            cursor.close()

    try:
        return _run(work, host=host, port=port, database=database)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 —— 关闭失败不影响已取得的结果
                logger.debug("关闭 MySQL 连接失败", exc_info=True)


def list_databases(*, host: str, port: int, username: str, password: str) -> list[str]:
    """列出该实例下的业务库（剔除系统库，升序）。"""
    rows = _query(host=host, port=port, username=username, password=password, sql="SHOW DATABASES")
    names = [row[0] for row in rows or []]
    return sorted(name for name in names if name not in SYSTEM_DATABASES)


def verify_database(*, host: str, port: int, username: str, password: str, database: str) -> None:
    """连通性 + 目标库存在性验证：连上去即通过（``database=`` 不存在会报 1049）。"""
    conn = None

    def work():
        nonlocal conn
        conn = _connect(host=host, port=port, username=username, password=password, database=database)

    try:
        _run(work, host=host, port=port, database=database)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                logger.debug("关闭 MySQL 连接失败", exc_info=True)


def list_tables(*, host: str, port: int, username: str, password: str, database: str) -> list[dict]:
    """该库全部表与视图（按名升序）。"""
    rows = _query(
        host=host, port=port, username=username, password=password,
        sql=(
            "SELECT TABLE_NAME, TABLE_TYPE, TABLE_COMMENT FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA = %s ORDER BY TABLE_NAME"
        ),
        params=(database,),
        database=database,
    )
    tables = []
    for name, table_type, comment in rows or []:
        tables.append({
            "name": name,
            "type": "VIEW" if str(table_type).upper() == "VIEW" else "BASE TABLE",
            "comment": comment or "",
        })
    return tables


def _quote_identifier(name: str) -> str:
    """反引号转义：标识符无法参数化，只能白名单（调用方已校验存在）+ 转义。"""
    return "`" + str(name).replace("`", "``") + "`"


def tables_exist(*, host: str, port: int, username: str, password: str,
                 database: str, tables: list[str]) -> set[str]:
    """批量判断表/视图是否仍存在（存在性检查一次查询，避免按接口逐个 N+1）。"""
    names = [str(name) for name in tables if name]
    if not names:
        return set()
    placeholders = ", ".join(["%s"] * len(names))
    rows = _query(
        host=host, port=port, username=username, password=password,
        sql=(
            "SELECT TABLE_NAME FROM information_schema.TABLES "
            f"WHERE TABLE_SCHEMA = %s AND TABLE_NAME IN ({placeholders})"
        ),
        params=(database, *names),
        database=database,
    )
    return {row[0] for row in rows or []}


def probe_columns(*, host: str, port: int, username: str, password: str,
                  database: str, statement: str, params: tuple = ()) -> list[dict]:
    """零行探测输出列：``SELECT * FROM (<statement>) AS _probe LIMIT 0``。

    只解析不取数（``LIMIT 0``），返回 ``[{name, type_code}]``（``type_code`` 为驱动类型码，
    由业务层映射成 JSON Schema——本层不产出协议字段）。
    """
    wrapped = f"SELECT * FROM ({statement}) AS _probe LIMIT 0"
    conn = None

    def work():
        nonlocal conn
        conn = _connect(host=host, port=port, username=username, password=password, database=database)
        # buffered：只读 description、不 fetch，非缓冲游标会在关闭时报 Unread result found
        cursor = conn.cursor(buffered=True)
        try:
            cursor.execute(wrapped, params)
            return [
                {"name": str(column[0]), "type_code": int(column[1])}
                for column in (cursor.description or ())
            ]
        finally:
            cursor.close()

    try:
        return _run(work, host=host, port=port, database=database)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                logger.debug("关闭 MySQL 连接失败", exc_info=True)


def table_schema(*, host: str, port: int, username: str, password: str, database: str, table: str) -> dict:
    """单表结构：字段 + 索引聚合 + 建表语句。表名必须在本次清单白名单内。"""
    found = _query(
        host=host, port=port, username=username, password=password,
        sql=(
            "SELECT TABLE_NAME, TABLE_TYPE, TABLE_COMMENT FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s"
        ),
        params=(database, table),
        database=database,
        fetch="one",
    )
    if not found:
        raise NotFoundError(f"数据表不存在：{table}")

    table_name, table_type, table_comment = found
    kind = "VIEW" if str(table_type).upper() == "VIEW" else "BASE TABLE"

    column_rows = _query(
        host=host, port=port, username=username, password=password,
        sql=(
            "SELECT COLUMN_NAME, DATA_TYPE, COLUMN_TYPE, IS_NULLABLE, COLUMN_DEFAULT, "
            "COLUMN_KEY, EXTRA, COLUMN_COMMENT, ORDINAL_POSITION FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s ORDER BY ORDINAL_POSITION"
        ),
        params=(database, table_name),
        database=database,
    )
    columns = [
        {
            "name": name,
            "data_type": data_type,
            "column_type": column_type,
            "nullable": str(nullable).upper() == "YES",
            "column_default": default,
            "column_key": key or "",
            "auto_increment": "auto_increment" in str(extra or "").lower(),
            "comment": comment or "",
            "position": int(position),
        }
        for name, data_type, column_type, nullable, default, key, extra, comment, position in column_rows or []
    ]

    index_rows = _query(
        host=host, port=port, username=username, password=password,
        sql=(
            "SELECT INDEX_NAME, NON_UNIQUE, SEQ_IN_INDEX, COLUMN_NAME FROM information_schema.STATISTICS "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s ORDER BY INDEX_NAME, SEQ_IN_INDEX"
        ),
        params=(database, table_name),
        database=database,
    )
    indexes: list[dict] = []
    by_name: dict[str, dict] = {}
    for index_name, non_unique, _seq, column_name in index_rows or []:
        entry = by_name.get(index_name)
        if entry is None:
            entry = {"name": index_name, "unique": int(non_unique) == 0, "columns": []}
            by_name[index_name] = entry
            indexes.append(entry)
        if column_name:
            entry["columns"].append(column_name)

    ddl_rows = _query(
        host=host, port=port, username=username, password=password,
        sql=f"SHOW CREATE TABLE {_quote_identifier(database)}.{_quote_identifier(table_name)}",
        database=database,
    )
    ddl = ddl_rows[0][1] if ddl_rows and len(ddl_rows[0]) > 1 else ""

    return {
        "database": database,
        "table": table_name,
        "type": kind,
        "comment": table_comment or "",
        "columns": columns,
        "indexes": indexes,
        "ddl": ddl,
    }
