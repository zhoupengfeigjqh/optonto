# -*- coding: utf-8 -*-
"""事务执行器单测（tx_exec）。

锁定 spec 016 的核心语义：
1. 成功：全部步骤通过才 ``commit`` 一次，返回每步摘要与输出步骤结果；
2. 断言：``expect_affected`` / ``expect_rows`` 不符 → ``assert_failed`` + 已回滚 + 后续步骤不执行；
3. 归类：冲突 409、锁等待 503（可重试）、连接中断 503、提交阶段断连「结果不确定」；
4. 参数：开事务前校验，缺参/未声明参数零语句执行（``rolled_back=false``）；
5. 边界：事务开始前连不上 → ``RuntimeError``（MCP isError）。

驱动全部打桩，不连真实 MySQL。
"""
import sys
from pathlib import Path

import mysql.connector
import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT))
sys.path.insert(0, str(_REPO_ROOT.parent / "mcp-shared"))

import tx_exec  # noqa: E402

ARG = {"qty": 1}


class FakeCursor:
    """按脚本逐条返回：``{"rows": [...], "rowcount": n, "error": exc}``；``SET SESSION`` 不消耗脚本。"""

    def __init__(self, script):
        self.script = list(script or [])
        self.log = []
        self.rowcount = 0
        self._rows = []
        self.closed = False

    def execute(self, statement, params=()):
        self.log.append((statement, list(params)))
        if statement.upper().startswith("SET SESSION"):
            return
        item = self.script.pop(0) if self.script else {}
        if item.get("error") is not None:
            raise item["error"]
        self.rowcount = item.get("rowcount", 0)
        self._rows = item.get("rows", [])

    def fetchall(self):
        return self._rows

    def close(self):
        self.closed = True


class FakeConn:
    def __init__(self, cursor, commit_error=None):
        self.cursor_obj = cursor
        self.commit_error = commit_error
        self.commits = 0
        self.rollbacks = 0
        self.closed = False

    def cursor(self, dictionary=True):
        return self.cursor_obj

    def commit(self):
        self.commits += 1
        if self.commit_error is not None:
            raise self.commit_error

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed = True


def stub(monkeypatch, script=(), commit_error=None, connect_error=None):
    cursor = FakeCursor(script)
    conn = FakeConn(cursor, commit_error=commit_error)
    calls = {"connect": 0}

    def fake_connect(info, *, autocommit=True):
        calls["connect"] += 1
        assert autocommit is False, "事务必须显式提交"
        if connect_error is not None:
            raise connect_error
        return conn

    monkeypatch.setattr(tx_exec, "connect", fake_connect)
    monkeypatch.setattr(tx_exec, "resolve_connection", lambda name, cfg: {"name": name})
    return cursor, conn, calls


def _decl(steps, **sql_over):
    sql = {
        "connection": "c", "op": "query", "mode": "script", "tables": ["t"],
        "params": [{"name": "qty", "type": "number", "required": True}],
        "steps": steps,
        "output_step": len(steps),
        "output_columns": [{"name": "affected_rows", "type": "integer"}],
    }
    sql.update(sql_over)
    return {"name": "tx_a", "sql": sql}


UPDATE = {"op": "update", "statement": "UPDATE t SET n = n - :qty WHERE n >= :qty", "expect_affected": 1}
GUARD = {"op": "query", "statement": "SELECT n FROM t WHERE n >= :qty FOR UPDATE", "expect_rows": 1}


# ─── 成功路径 ───────────────────────────────────────────────────────────────


def test_success_commits_once_and_reports_steps(monkeypatch):
    cursor, conn, _ = stub(monkeypatch, script=[{"rowcount": 1}, {"rowcount": 1}])
    payload = tx_exec.execute(_decl([UPDATE, UPDATE]), ARG, "/cfg")

    assert payload["success"] is True
    assert [step["index"] for step in payload["data"]["steps"]] == [1, 2]
    assert [step["affected_rows"] for step in payload["data"]["steps"]] == [1, 1]
    assert payload["data"]["steps"][0]["op"] == "update"
    assert payload["data"]["result"] == [{"affected_rows": 1}]
    assert conn.commits == 1 and conn.rollbacks == 0

    statements = [statement for statement, _ in cursor.log]
    assert statements[0] == f"SET SESSION innodb_lock_wait_timeout = {tx_exec.LOCK_WAIT_S}"
    assert statements[1] == f"SET SESSION max_execution_time = {tx_exec.STATEMENT_TIMEOUT_MS}"


def test_query_output_step_projects_declared_columns_and_strips_nulls(monkeypatch):
    stub(monkeypatch, script=[{"rowcount": 1}, {"rows": [{"n": 3, "extra": None}]}])
    decl = _decl([UPDATE, GUARD], output_step=2,
                 output_columns=[{"name": "n", "type": "integer"}])
    payload = tx_exec.execute(decl, ARG, "/cfg")

    assert payload["data"]["result"] == [{"n": 3}]
    assert payload["data"]["steps"][1] == {
        "index": 2, "op": "query", "rows": 1, "elapsed_ms": payload["data"]["steps"][1]["elapsed_ms"],
    }


def test_params_are_bound_positionally(monkeypatch):
    cursor, _conn, _ = stub(monkeypatch, script=[{"rowcount": 1}])
    tx_exec.execute(_decl([UPDATE]), {"qty": 7}, "/cfg")

    statement, params = cursor.log[-1]
    assert statement == "UPDATE t SET n = n - %s WHERE n >= %s"
    assert params == [7, 7]


# ─── 断言失败 ───────────────────────────────────────────────────────────────


def test_assert_affected_mismatch_rolls_back_and_stops(monkeypatch):
    cursor, conn, _ = stub(monkeypatch, script=[{"rowcount": 1}, {"rowcount": 0}])
    payload = tx_exec.execute(_decl([UPDATE, UPDATE]), ARG, "/cfg")

    error = payload["error"]
    assert payload["success"] is False
    assert error["reason"] == "assert_failed"
    assert error["code"] == "400"
    assert error["step"] == 2
    assert error["rolled_back"] is True
    assert error["retryable"] is False
    assert conn.commits == 0 and conn.rollbacks == 1
    # 第 2 步失败后不得继续执行第 3 步
    assert len([item for item in cursor.log if not item[0].upper().startswith("SET")]) == 2


def test_guard_rows_mismatch_aborts_before_writes(monkeypatch):
    stub(monkeypatch, script=[{"rows": []}])
    payload = tx_exec.execute(_decl([GUARD, UPDATE]), ARG, "/cfg")

    assert payload["error"]["reason"] == "assert_failed"
    assert payload["error"]["step"] == 1
    assert "守卫查询期望返回 1 行" in payload["error"]["message"]


def test_missing_expect_declaration_is_upstream_error(monkeypatch):
    stub(monkeypatch, script=[{"rowcount": 1}])
    broken = {"op": "update", "statement": "UPDATE t SET n = :qty"}
    payload = tx_exec.execute(_decl([broken]), ARG, "/cfg")

    assert payload["error"]["reason"] == "upstream_error"
    assert payload["error"]["step"] == 1
    assert "expect_affected" in payload["error"]["message"]


# ─── 错误归类 ───────────────────────────────────────────────────────────────


def test_integrity_error_is_conflict(monkeypatch):
    stub(monkeypatch, script=[{"error": mysql.connector.IntegrityError("dup", errno=1062)}])
    payload = tx_exec.execute(_decl([UPDATE]), ARG, "/cfg")

    assert payload["error"]["reason"] == "conflict"
    assert payload["error"]["code"] == "409"
    assert payload["error"]["rolled_back"] is True
    assert payload["error"]["retryable"] is False


def test_lock_wait_is_retryable(monkeypatch):
    stub(monkeypatch, script=[{"error": mysql.connector.OperationalError("lock", errno=1205)}])
    payload = tx_exec.execute(_decl([UPDATE]), ARG, "/cfg")

    assert payload["error"]["reason"] == "lock_timeout"
    assert payload["error"]["code"] == "503"
    assert payload["error"]["retryable"] is True


def test_connection_lost_mid_transaction(monkeypatch):
    stub(monkeypatch, script=[{"error": mysql.connector.InterfaceError("gone", errno=2013)}])
    payload = tx_exec.execute(_decl([UPDATE]), ARG, "/cfg")

    assert payload["error"]["reason"] == "connection_lost"
    assert payload["error"]["code"] == "503"
    assert payload["error"]["retryable"] is True


def test_commit_connection_lost_is_unknown_result(monkeypatch):
    stub(monkeypatch, script=[{"rowcount": 1}],
         commit_error=mysql.connector.InterfaceError("gone", errno=2013))
    payload = tx_exec.execute(_decl([UPDATE]), ARG, "/cfg")

    error = payload["error"]
    assert payload["success"] is False
    assert error["reason"] == "upstream_error"
    assert error["code"] == "500"
    assert error["retryable"] is False
    assert "rolled_back" not in error, "提交阶段断连不得声称已回滚"
    assert "不确定" in error["message"]


def test_commit_business_failure_is_rolled_back(monkeypatch):
    stub(monkeypatch, script=[{"rowcount": 1}],
         commit_error=mysql.connector.IntegrityError("dup on commit", errno=1062))
    payload = tx_exec.execute(_decl([UPDATE]), ARG, "/cfg")

    assert payload["error"]["reason"] == "conflict"
    assert payload["error"]["rolled_back"] is True


# ─── 参数校验与不可达 ───────────────────────────────────────────────────────


def test_missing_required_param_executes_nothing(monkeypatch):
    _cursor, _conn, calls = stub(monkeypatch)
    payload = tx_exec.execute(_decl([UPDATE]), {}, "/cfg")

    assert payload["error"]["reason"] == "param_invalid"
    assert payload["error"]["rolled_back"] is False
    assert "step" not in payload["error"]
    assert calls["connect"] == 0, "参数问题不得开事务"


def test_undeclared_param_is_rejected(monkeypatch):
    _cursor, _conn, calls = stub(monkeypatch)
    payload = tx_exec.execute(_decl([UPDATE]), {"qty": 1, "ghost": 2}, "/cfg")

    assert payload["error"]["reason"] == "param_invalid"
    assert "未声明的参数：ghost" in payload["error"]["message"]
    assert calls["connect"] == 0


def test_binding_failure_names_the_step(monkeypatch):
    _cursor, _conn, calls = stub(monkeypatch)
    step = {"op": "update", "statement": "UPDATE t SET n = :missing", "expect_affected": 1}
    payload = tx_exec.execute(_decl([step]), {"qty": 1}, "/cfg")

    assert "第 1 步" in payload["error"]["message"]
    assert "missing" in payload["error"]["message"]
    assert calls["connect"] == 0


def test_unreachable_before_transaction_raises(monkeypatch):
    stub(monkeypatch, connect_error=mysql.connector.InterfaceError("down", errno=2003))
    with pytest.raises(RuntimeError):
        tx_exec.execute(_decl([UPDATE]), ARG, "/cfg")


# ─── 断言：任意一步失败都立即停止（T041）────────────────────────────────────


@pytest.mark.parametrize("fail_index", [1, 2, 3])
def test_assert_failure_at_each_step_stops_immediately(monkeypatch, fail_index):
    script = [{"rowcount": 0 if position + 1 == fail_index else 1} for position in range(3)]
    cursor, conn, _ = stub(monkeypatch, script=script)

    payload = tx_exec.execute(_decl([UPDATE, UPDATE, UPDATE]), ARG, "/cfg")

    assert payload["success"] is False
    assert payload["error"]["reason"] == "assert_failed"
    assert payload["error"]["step"] == fail_index
    assert payload["error"]["rolled_back"] is True
    assert conn.commits == 0 and conn.rollbacks == 1

    # 失败之后的步骤一条都不执行（脚本里剩下的条目不会被消费）
    executed = [statement for statement, _ in cursor.log
                if not statement.upper().startswith("SET SESSION")]
    assert len(executed) == fail_index
    assert len(cursor.script) == 3 - fail_index


def test_expect_zero_affected_is_legal(monkeypatch):
    """``expect_affected: 0`` 表达「必须改不到行」（幂等/去重语义），不是错误配置。"""
    stub(monkeypatch, script=[{"rowcount": 0}])
    payload = tx_exec.execute(_decl([{**UPDATE, "expect_affected": 0}]), ARG, "/cfg")

    assert payload["success"] is True


def test_expect_zero_rows_means_must_not_exist(monkeypatch):
    guard = {"op": "query", "statement": "SELECT 1 FROM t WHERE n = :qty", "expect_rows": 0}
    stub(monkeypatch, script=[{"rows": []}])
    payload = tx_exec.execute(_decl([guard], output_step=1,
                                    output_columns=[{"name": "n", "type": "integer"}]), ARG, "/cfg")

    assert payload["success"] is True
    assert payload["data"]["result"] == []


# ─── 并发语义：不引入锁服务，靠条件写/守卫（T043）──────────────────────────


def test_concurrency_conditional_write_at_most_one_success(monkeypatch):
    """两条连接对同一行做「带条件的写 + expect_affected」：只有先到的那条命中。

    第一次执行模拟 A 抢到（rowcount 1），第二次模拟 B 条件已不满足（rowcount 0）——
    B 得到 assert_failed 且回滚，不会出现「两个都成功」。
    """
    stub(monkeypatch, script=[{"rowcount": 1}])
    winner = tx_exec.execute(_decl([UPDATE]), ARG, "/cfg")

    stub(monkeypatch, script=[{"rowcount": 0}])
    loser = tx_exec.execute(_decl([UPDATE]), ARG, "/cfg")

    assert winner["success"] is True
    assert loser["success"] is False
    assert loser["error"]["reason"] == "assert_failed"
    assert loser["error"]["rolled_back"] is True


@pytest.mark.parametrize("during_commit", [False, True])
def test_call_deadline_covers_worker_and_commit(monkeypatch, during_commit):
    import asyncio
    import threading
    import server

    cursor, conn, _ = stub(monkeypatch, script=[{"rowcount": 1}])
    release = threading.Event()
    entered = threading.Event()
    target, method = (conn, "commit") if during_commit else (cursor, "execute")
    original = getattr(target, method)

    def block(*args):
        entered.set()
        assert release.wait(3)
        return original(*args)

    monkeypatch.setattr(target, method, block)
    monkeypatch.setattr(server, "SQL_TIMEOUT", 0.15)

    async def run():
        try:
            with pytest.raises(RuntimeError, match="结果不确定" if during_commit else "超时"):
                await server._call_sql(_decl([UPDATE]), ARG)
            assert entered.is_set()
        finally:
            release.set()

    asyncio.run(run())  # 等待工作线程退出后再检查最终结果
    assert conn.commits == int(during_commit)
    assert conn.rollbacks == int(not during_commit)
    assert conn.closed


def test_expired_before_commit_even_when_event_loop_is_delayed(monkeypatch):
    from types import SimpleNamespace
    import time

    now = [0.0]
    monkeypatch.setattr(tx_exec, "time", SimpleNamespace(monotonic=lambda: now[0], perf_counter=time.perf_counter))
    cursor, conn, _ = stub(monkeypatch, script=[{"rowcount": 1}] * 2)
    original = cursor.execute

    def slow(statement, params=()):
        original(statement, params)
        if not statement.startswith("SET SESSION"):
            now[0] += 31

    monkeypatch.setattr(cursor, "execute", slow)
    with pytest.raises(TimeoutError):
        tx_exec.execute(_decl([UPDATE, UPDATE]), ARG, "/cfg", deadline=tx_exec.TransactionDeadline(60))
    assert conn.commits == 0 and conn.rollbacks == 1 and conn.closed


def test_failed_rollback_is_not_reported_as_completed(monkeypatch):
    _, conn, _ = stub(monkeypatch, script=[{"rowcount": 0}])
    def disconnected():
        raise mysql.connector.InterfaceError("connection lost")
    monkeypatch.setattr(conn, "rollback", disconnected)
    result = tx_exec.execute(_decl([UPDATE]), ARG, "/cfg")
    assert result["success"] is False and conn.closed
    error = result["error"]
    assert "rolled_back" not in error and not error["retryable"]
    assert "回滚结果不确定" in error["message"] and error["step"] == 1
