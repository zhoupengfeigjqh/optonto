"""SQL 执行共用原语（表 / 自定义 / 事务三种模式共用一份实现）。

为什么单独成模块：``sql_exec``（单语句执行）与 ``tx_exec``（多步事务执行）都需要连接解析、
异常分类、``:name`` 参数绑定与 NULL 剔除。复制两份必然漂移；让 ``tx_exec`` 去 import
``sql_exec._classify`` 这类下划线名字则违反章程 II（模块间不得引用对方私有符号）。
因此把「与语句拼装无关」的公共能力收在这里，两个执行器只依赖本模块。

本模块不含业务语义：不判断白名单/只读/声明完整性（那些在 core 创建期与 ``decls`` 加载期完成）。
"""

import json
import logging
from pathlib import Path

import mysql.connector

logger = logging.getLogger("business-mcp")

# 与 core ``services/interface_schema.py`` 同一口径（spec FR-015/FR-028：上限 500、默认 100）
MAX_ROWS = 500
DEFAULT_LIMIT = 100
CONNECT_TIMEOUT_S = 10

# 可重试的错误码：连不上、认证、锁等待、连接中断
RETRYABLE_ERRNOS = frozenset({1040, 1045, 1205, 1213, 2002, 2003, 2005, 2013, 2055})

# 业务拒绝（不可重试）的参数类错误码：缺失必填列、NOT NULL、值超长、类型不符
# （spec FR-017 把「参数缺失」明确归入业务拒绝；重试同一入参永远不会成功）
ARGUMENT_ERRNOS = frozenset({1048, 1264, 1364, 1366, 1406})

# 连接已建立后仍表示「链路断了」的错误码：事务已开启时按 connection_lost 处理
CONNECTION_LOST_ERRNOS = frozenset({2006, 2013, 2055})


class Reject(Exception):
    """业务拒绝（参数缺失、约束冲突）：返回 ``success=false``，不重试。"""

    def __init__(self, code, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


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


def connect(conn_info: dict, *, autocommit: bool = True):
    """建连接。事务模式传 ``autocommit=False``，由调用方显式 commit / rollback。"""
    return mysql.connector.connect(
        host=conn_info.get("host"),
        port=int(conn_info.get("port") or 3306),
        user=conn_info.get("username"),
        password=conn_info.get("password") or "",
        database=conn_info.get("database") or None,
        connection_timeout=CONNECT_TIMEOUT_S,
        charset="utf8mb4",
        autocommit=autocommit,
    )


def quote(name: str) -> str:
    """反引号转义：标识符不能参数化，只能白名单（core 已校验）+ 转义。"""
    return "`" + str(name).replace("`", "``") + "`"


def clamp_int(value, *, default: int, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def strip_trailing_semicolon(statement: str) -> str:
    """裁掉语句末尾的分号：自定义 SQL 会被包成 ``SELECT * FROM (<statement>) AS _q``。

    内层多一个分号就是 MySQL 1064（``near ') AS _q LIMIT 500'``）。core 落盘时已规范化，
    这里再兜一层是为了**存量接口**（2026-12-10 之前落盘、末尾带分号的）也能直接跑。
    只裁末尾：中间的分号属多语句，core ``sql_guard`` 已拒绝，本层不重复判定。
    """
    text = (statement or "").strip()
    while text.endswith(";"):
        text = text[:-1].rstrip()
    return text


def bind_named_params(statement: str, arguments: dict,
                      optional: set[str] | None = None) -> tuple[str, list]:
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
    quote_mark = ""
    while index < length:
        char = statement[index]
        if quote_mark:
            out.append(char)
            if char == "\\" and index + 1 < length:
                out.append(statement[index + 1])
                index += 2
                continue
            if char == quote_mark:
                quote_mark = ""
            index += 1
            continue
        if char in ("'", '"', "`"):
            quote_mark = char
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


def strip_nulls(value):
    """递归剔除 null（可选字段缺省=不存在，与既有 business-mcp 口径一致）。"""
    if isinstance(value, dict):
        return {key: strip_nulls(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [strip_nulls(item) for item in value]
    return value


def short_error(exc: Exception) -> str:
    """异常的首行文本（去掉驱动堆栈噪音，最长 200 字）。"""
    text = str(exc).strip().splitlines()
    return (text[0] if text else exc.__class__.__name__)[:200]


def classify_error(exc: mysql.connector.Error) -> tuple[int | None, str]:
    """驱动异常 → (业务拒绝码, 文案)；返回 ``None`` 表示可重试（isError）。"""
    errno = getattr(exc, "errno", None)
    short = short_error(exc)
    if isinstance(exc, mysql.connector.IntegrityError):
        return 409, f"业务约束冲突：{short}"
    if isinstance(exc, mysql.connector.DataError):
        return 400, f"参数与列类型不匹配：{short}"
    if errno in ARGUMENT_ERRNOS:
        return 400, f"参数缺失或不合法：{short}"
    if isinstance(exc, mysql.connector.InterfaceError) or errno in RETRYABLE_ERRNOS:
        return None, f"业务数据库不可达或超时（errno={errno}）：{short}"
    return None, f"业务数据库执行失败（errno={errno}）：{short}"
