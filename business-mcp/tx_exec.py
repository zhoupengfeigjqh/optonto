"""事务接口执行器（``sql.mode = script``）：单连接 + 显式事务 + 逐步断言。

对外仍是一个工具、一次调用、一个信封（FR-012）。内部分三步：

1. **开事务前**完成全部语句的 ``:name`` 绑定与入参校验——参数问题绝不产生任何写入
   （``param_invalid``、``rolled_back=false``）；
2. **事务内**按声明顺序执行步骤，每步比对 ``expect_affected`` / ``expect_rows``，
   不符即 ``assert_failed`` 并立即停止；
3. 全部通过才 ``commit``；任何异常先 ``rollback`` 再返回带 ``step`` / ``reason`` 的失败信封。

失败语义（契约 `contracts/tool-contract.md` §3）：
``assert_failed`` / ``conflict`` / ``lock_timeout`` / ``connection_lost`` / ``upstream_error`` /
``param_invalid``。**事务开始前**连不上仍然抛 ``RuntimeError``（MCP isError，可重试）；
**提交阶段**断连无法判定结果，返回 ``upstream_error`` 且省略 ``rolled_back``，文案要求核对
——不得声称成功或已回滚。

并发（FR-014）：不引入锁服务，靠语句本身——``SELECT ... FOR UPDATE`` 加 ``expect_rows``，
或「带条件的写 + ``expect_affected``」做 CAS。
"""

import logging
import time
from threading import Lock

import mysql.connector

from envelope import fail, ok
from sql_common import (
    ARGUMENT_ERRNOS,
    CONNECTION_LOST_ERRNOS,
    MAX_ROWS,
    RETRYABLE_ERRNOS,
    Reject,
    bind_named_params,
    connect,
    resolve_connection,
    short_error,
    strip_nulls,
)

logger = logging.getLogger("business-mcp")

# 会话级上限：锁等待 5s（默认 50s 会吃掉小半个 60s 总预算）；单条只读语句 30s
LOCK_WAIT_S = 5
STATEMENT_TIMEOUT_MS = 30_000

# reason → (业务码, 是否可重试)。``rolled_back`` 由调用点决定（提交阶段断连时无法确定）
REASON_META = {
    "assert_failed": ("400", False),
    "conflict": ("409", False),
    "lock_timeout": ("503", True),
    "connection_lost": ("503", True),
    "upstream_error": ("500", False),
    "param_invalid": ("400", False),
}

# ``rolled_back`` 的三态：已回滚 / 未执行 / 未知（提交阶段断连）
ROLLED_BACK = True
NOT_STARTED = False


class ScriptAbort(Exception):
    """步骤级失败，由 ``execute`` 统一转成信封。"""

    def __init__(self, reason: str, message: str, step: int | None = None):
        self.reason = reason
        self.message = message
        self.step = step
        super().__init__(message)


def _failure(reason: str, message: str, step: int | None,
             rolled_back: bool | None) -> dict:
    """失败信封：``code`` + ``message`` 走既有口径，再追加可定位/可重试的扩展字段。"""
    code, retryable = REASON_META[reason]
    payload = fail(code, message)
    error = payload["error"]
    error["reason"] = reason
    if step is not None:
        error["step"] = step
    if rolled_back is not None:
        error["rolled_back"] = rolled_back
    error["retryable"] = retryable
    return payload


def _elapsed_ms(started: float) -> int:
    return max(0, round((time.perf_counter() - started) * 1000))


def _expected(step: dict, field: str, index: int) -> int:
    """声明里的期望行数：必须是 >=0 的整数（加载期已校验，这里兜底人工改坏的文件）。"""
    value = step.get(field)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ScriptAbort("upstream_error", f"声明缺少合法的 {field}，请重新生成接口", index)
    return value


def _classify(exc: mysql.connector.Error) -> tuple[str, str]:
    """驱动异常 → (reason, 文案)。顺序即优先级：约束 → 参数 → 断链 → 锁 → 其他。"""
    errno = getattr(exc, "errno", None)
    short = short_error(exc)
    if isinstance(exc, mysql.connector.IntegrityError):
        return "conflict", f"业务约束冲突：{short}"
    if isinstance(exc, mysql.connector.DataError):
        return "param_invalid", f"参数与列类型不匹配：{short}"
    if errno in ARGUMENT_ERRNOS:
        return "param_invalid", f"参数缺失或不合法：{short}"
    if errno in CONNECTION_LOST_ERRNOS or isinstance(exc, mysql.connector.InterfaceError):
        return "connection_lost", f"业务数据库连接中断（errno={errno}）：{short}"
    if errno in RETRYABLE_ERRNOS:
        return "lock_timeout", f"锁等待超时或死锁（errno={errno}）：{short}"
    return "upstream_error", f"业务数据库执行失败（errno={errno}）：{short}"


def _bind_steps(sql: dict, steps: list[dict], arguments: dict) -> list[tuple[dict, str, list]]:
    """开事务前绑定全部语句：未声明参数/缺必填 → ``Reject``，保证零语句执行。"""
    declared = [param for param in (sql.get("params") or []) if isinstance(param, dict)]
    known = [str(param.get("name")) for param in declared if param.get("name")]
    unknown = sorted(set(arguments) - set(known))
    if unknown:
        raise Reject(400, f"未声明的参数：{'、'.join(unknown)}")
    missing = [name for name in known if arguments.get(name) is None
               and any(param.get("name") == name and param.get("required") for param in declared)]
    if missing:
        raise Reject(400, f"缺少必填参数：{'、'.join(missing)}")
    optional = {name for name in known if arguments.get(name) is None}

    bound: list[tuple[dict, str, list]] = []
    for index, step in enumerate(steps, 1):
        try:
            statement, params = bind_named_params(
                str(step.get("statement") or ""), arguments, optional)
        except Reject as exc:
            raise Reject(400, f"第 {index} 步：{exc.message}") from exc
        bound.append((step, statement, params))
    return bound


def _prepare_session(cursor) -> None:
    """会话级上限：锁等待与只读语句超时（常量拼接，无外部输入）。"""
    cursor.execute(f"SET SESSION innodb_lock_wait_timeout = {LOCK_WAIT_S}")
    cursor.execute(f"SET SESSION max_execution_time = {STATEMENT_TIMEOUT_MS}")


def _run_step(cursor, step: dict, statement: str, params: list,
              index: int, outputs: dict) -> dict:
    """执行一步并断言；返回该步摘要。断言失败抛 ``ScriptAbort``（已含步骤序号）。"""
    op = str(step.get("op") or "").strip().lower()
    started = time.perf_counter()
    try:
        cursor.execute(statement, params)
        if op == "query":
            rows = cursor.fetchall() or []
            expected = _expected(step, "expect_rows", index)
            if len(rows) != expected:
                raise ScriptAbort(
                    "assert_failed",
                    f"守卫查询期望返回 {expected} 行，实际 {len(rows)} 行（条件不满足）", index)
            outputs[index] = rows
            return {"index": index, "op": op, "rows": len(rows), "elapsed_ms": _elapsed_ms(started)}

        affected = cursor.rowcount or 0
        expected = _expected(step, "expect_affected", index)
        if affected != expected:
            raise ScriptAbort(
                "assert_failed", f"期望影响 {expected} 行，实际 {affected} 行（条件不满足）", index)
        outputs[index] = affected
        return {"index": index, "op": op, "affected_rows": affected, "elapsed_ms": _elapsed_ms(started)}
    except mysql.connector.Error as exc:
        reason, message = _classify(exc)
        raise ScriptAbort(reason, message, index) from exc


def _project_result(step: dict, value, columns: list[dict], name: str):
    """输出步骤的结果：写步骤 ``[{affected_rows}]``；查询步骤按声明列投影并截断到 500 行。"""
    if str(step.get("op") or "").strip().lower() != "query":
        return [{"affected_rows": int(value or 0)}]

    rows = list(value or [])
    if len(rows) > MAX_ROWS:
        logger.warning("事务接口 %s 输出行数超过 %s，已截断", name, MAX_ROWS)
        rows = rows[:MAX_ROWS]
    picked = [str(column.get("name")) for column in columns if column.get("name")]
    if picked:
        rows = [{key: row.get(key) for key in picked} for row in rows]
    return strip_nulls(rows)


def _safe_rollback(conn) -> bool:
    try:
        conn.rollback()
        return True
    except Exception:  # noqa: BLE001
        logger.warning("事务回滚未确认", exc_info=True)
        return False


def _abort_transaction(conn, reason: str, message: str, step: int | None) -> dict:
    if not _safe_rollback(conn):
        return _failure("upstream_error", f"{message}；回滚结果不确定，请核对数据", step, None)
    return _failure(reason, message, step, ROLLED_BACK)


def _close(cursor, conn) -> None:
    if cursor is not None:
        try:
            cursor.close()
        except Exception:  # noqa: BLE001
            logger.debug("关闭游标失败", exc_info=True)
    try:
        conn.close()
    except Exception:  # noqa: BLE001
        logger.debug("关闭连接失败", exc_info=True)


class TransactionDeadline:
    """每次调用独享。取消和提交资格互斥，锁不跨越数据库 I/O。"""

    def __init__(self, seconds: float):
        self._expires = time.monotonic() + seconds
        self._lock = Lock()
        self._cancelled = False
        self._committing = False

    def cancel(self) -> bool:
        """返回是否已进入无法安全取消的提交阶段。"""
        with self._lock:
            self._cancelled = True
            return self._committing

    def check(self, *, committing: bool = False) -> None:
        with self._lock:
            if self._cancelled or time.monotonic() >= self._expires:
                raise TimeoutError("事务执行超时")
            if committing:
                self._committing = True


def execute(decl: dict, arguments: dict, config_dir, *, deadline: TransactionDeadline | None = None) -> dict:
    """执行一次事务调用，返回统一信封；事务开始前的不可达抛 ``RuntimeError``（isError）。"""
    if deadline:
        deadline.check()
    sql = decl.get("sql") or {}
    steps = [step for step in (sql.get("steps") or []) if isinstance(step, dict)]
    name = str(decl.get("name") or "")

    # 连接清单缺失/连接名不存在属于运维故障：抛错（可重试），没有步骤可指
    conn_info = resolve_connection(str(sql.get("connection") or ""), config_dir)

    try:
        bound = _bind_steps(sql, steps, dict(arguments or {}))
    except Reject as exc:
        return _failure("param_invalid", exc.message, None, NOT_STARTED)

    try:
        conn = connect(conn_info, autocommit=False)
    except mysql.connector.Error as exc:
        raise RuntimeError(f"业务数据库不可达：{short_error(exc)}") from exc

    cursor = None
    try:
        if deadline:
            deadline.check()
        cursor = conn.cursor(dictionary=True)
        _prepare_session(cursor)

        summaries: list[dict] = []
        outputs: dict[int, object] = {}
        for index, (step, statement, params) in enumerate(bound, 1):
            if deadline:
                deadline.check()
            summaries.append(_run_step(cursor, step, statement, params, index, outputs))

        output_index = int(sql.get("output_step") or len(steps))
        output_step = steps[output_index - 1]
        result = _project_result(output_step, outputs.get(output_index),
                                 list(sql.get("output_columns") or []), name)

        if deadline:
            deadline.check(committing=True)
        try:
            conn.commit()
        except mysql.connector.Error as exc:
            if isinstance(exc, mysql.connector.InterfaceError) or getattr(exc, "errno", None) in CONNECTION_LOST_ERRNOS:
                _safe_rollback(conn)
                # 提交是否落库无法判定：不得声称成功或已回滚
                return _failure(
                    "upstream_error",
                    f"提交阶段连接中断，提交结果不确定，请核对数据：{short_error(exc)}",
                    len(steps), None)
            reason, message = _classify(exc)
            raise ScriptAbort(reason, f"提交失败：{message}", len(steps)) from exc

        return ok({"steps": summaries, "result": result})

    except TimeoutError:
        _safe_rollback(conn)
        raise
    except ScriptAbort as abort:
        return _abort_transaction(conn, abort.reason, abort.message, abort.step)
    except mysql.connector.Error as exc:
        reason, message = _classify(exc)
        return _abort_transaction(conn, reason, message, None)
    finally:
        _close(cursor, conn)
