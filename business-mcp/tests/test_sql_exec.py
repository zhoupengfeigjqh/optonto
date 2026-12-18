# -*- coding: utf-8 -*-
"""单表四类 SQL 拼装与错误映射（sql_exec）。

锁定三件事（spec FR-015/FR-016/FR-017）：
1. 语句只由声明拼装：标识符反引号转义、值全部参数化（值绝不进 SQL 文本）；
2. 上限：``limit`` 截到 500、超限记录截断日志；
3. 失败三分：不可达/超时 → ``RuntimeError``（isError）；唯一键冲突 → ``success=false``；
   成功 → ``data.result`` / ``data.affected_rows``，并递归剔除 null。

驱动全部打桩（``_connect`` 用假游标），不连真实 MySQL。
"""
import logging
import sys
from pathlib import Path

import mysql.connector
import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT))
# 容器内 mcp-shared 被复制到 /app，本地跑测试时手动加进 sys.path（envelope 的唯一来源）
sys.path.insert(0, str(_REPO_ROOT.parent / "mcp-shared"))

import sql_exec  # noqa: E402

QUERY = {"name": "query_a", "sql": {"connection": "c", "op": "query", "table": "a",
                                    "select": ["x", "y"], "where": ["x", "y"]}}
CREATE = {"name": "create_a", "sql": {"connection": "c", "op": "create", "table": "a",
                                      "write": ["x", "y"], "select": [], "pk": ["id"]}}
UPDATE = {"name": "update_a", "sql": {"connection": "c", "op": "update", "table": "a",
                                      "write": ["y"], "pk": ["id"]}}
DELETE = {"name": "delete_a", "sql": {"connection": "c", "op": "delete", "table": "a", "pk": ["id"]}}


class FakeCursor:
    def __init__(self, responses, log, rowcount=0, lastrowid=None, error=None):
        self._responses = list(responses)
        self._log = log
        self._rows = []
        self.rowcount = rowcount
        self.lastrowid = lastrowid
        self._error = error

    def execute(self, statement, params=()):
        self._log.append((statement, list(params)))
        if self._error is not None:
            raise self._error
        self._rows = self._responses.pop(0) if self._responses else []

    def fetchall(self):
        return self._rows

    def close(self):
        pass


class FakeConn:
    def __init__(self, cursor):
        self._cursor = cursor
        self.closed = False

    def cursor(self, dictionary=True):
        return self._cursor

    def close(self):
        self.closed = True


def stub(monkeypatch, responses=(), rowcount=0, lastrowid=None, error=None):
    log = []
    cursor = FakeCursor(responses, log, rowcount=rowcount, lastrowid=lastrowid, error=error)
    conn = FakeConn(cursor)
    monkeypatch.setattr(sql_exec, "connect", lambda info, **kwargs: conn)
    monkeypatch.setattr(sql_exec, "resolve_connection", lambda name, cfg: {"name": name, "host": "h"})
    return log, conn


# ─── 查询 ───────────────────────────────────────────────────────────────────


def test_query_builds_select_with_filters_and_default_limit(monkeypatch):
    log, _ = stub(monkeypatch, responses=[[{"x": 1, "y": 2}]])
    payload = sql_exec.execute(QUERY, {"x": 1}, "/cfg")
    statement, params = log[0]
    assert statement == "SELECT `x`, `y` FROM `a` WHERE `x` = %s LIMIT %s"
    assert params == [1, 100]
    assert payload["success"] is True
    assert payload["data"] == {"result": [{"x": 1, "y": 2}]}


def test_query_skips_none_filters(monkeypatch):
    log, _ = stub(monkeypatch)
    sql_exec.execute(QUERY, {"x": None, "y": 3, "limit": 10}, "/cfg")
    statement, params = log[0]
    assert statement == "SELECT `x`, `y` FROM `a` WHERE `y` = %s LIMIT %s"
    assert params == [3, 10]


def test_query_limit_capped_to_max_rows(monkeypatch):
    log, _ = stub(monkeypatch)
    sql_exec.execute(QUERY, {"limit": 99999}, "/cfg")
    assert log[0][1][-1] == 500


def test_query_offset_appended(monkeypatch):
    log, _ = stub(monkeypatch)
    sql_exec.execute(QUERY, {"limit": 5, "offset": 20}, "/cfg")
    statement, params = log[0]
    assert statement.endswith("LIMIT %s OFFSET %s")
    assert params == [5, 20]


def test_values_never_inlined_into_sql(monkeypatch):
    log, _ = stub(monkeypatch)
    sql_exec.execute(QUERY, {"x": "1'; DROP TABLE a; --"}, "/cfg")
    statement, params = log[0]
    assert "DROP TABLE" not in statement
    assert params[0] == "1'; DROP TABLE a; --"


def test_truncation_is_logged(monkeypatch, caplog):
    rows = [{"x": index} for index in range(sql_exec.MAX_ROWS)]
    stub(monkeypatch, responses=[rows])
    with caplog.at_level(logging.WARNING, logger="business-mcp"):
        sql_exec.execute(QUERY, {}, "/cfg")
    assert any("可能被截断" in record.getMessage() for record in caplog.records)


def test_nulls_are_stripped_recursively(monkeypatch):
    stub(monkeypatch, responses=[[{"x": None, "y": 1, "nested": {"z": None, "w": 2}}]])
    payload = sql_exec.execute(QUERY, {}, "/cfg")
    assert payload["data"] == {"result": [{"y": 1, "nested": {"w": 2}}]}


# ─── 入参必填组合（require_all / require_any，2026-12-07）─────────────────────

REQUIRE_ALL = {"name": "query_all", "sql": {"connection": "c", "op": "query", "table": "a",
                                           "select": ["x"], "where": ["x", "y"],
                                           "require_all": ["x", "y"]}}
REQUIRE_ANY = {"name": "query_any", "sql": {"connection": "c", "op": "query", "table": "a",
                                           "select": ["x"], "where": ["x", "y"],
                                           "require_any": ["x", "y"]}}


def test_require_all_rejects_missing_filter(monkeypatch):
    log, _ = stub(monkeypatch)
    payload = sql_exec.execute(REQUIRE_ALL, {"x": 1}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "400"
    assert "缺少必填过滤参数" in payload["error"]["message"]
    assert log == []  # 未发语句


def test_require_any_rejects_when_nothing_supplied(monkeypatch):
    log, _ = stub(monkeypatch)
    payload = sql_exec.execute(REQUIRE_ANY, {"limit": 10}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "400"
    assert "至少需提供以下之一" in payload["error"]["message"]
    assert log == []


def test_require_any_passes_with_one_filter(monkeypatch):
    log, _ = stub(monkeypatch, responses=[[{"x": 1}]])
    payload = sql_exec.execute(REQUIRE_ANY, {"y": 3}, "/cfg")
    assert payload["success"] is True
    statement, params = log[0]
    assert statement == "SELECT `x` FROM `a` WHERE `y` = %s LIMIT %s"
    assert params == [3, 100]


def test_require_groups_absent_keeps_filters_optional(monkeypatch):
    """存量声明（无 require_*）行为不变：一个过滤条件都不传也能查。"""
    log, _ = stub(monkeypatch)
    payload = sql_exec.execute(QUERY, {}, "/cfg")
    assert payload["success"] is True
    assert log[0][0] == "SELECT `x`, `y` FROM `a` LIMIT %s"


# ─── 模糊查询（2026-12-18）─────────────────────────────────────────────────

FUZZY_QUERY = {"name": "query_fuzzy", "sql": {
    "connection": "c", "op": "query", "table": "a", "select": ["x", "y"],
    "where": ["x", "y"], "fuzzy": True, "fuzzy_fields": ["x"],
}}


def test_fuzzy_query_uses_like_for_string_fields_only(monkeypatch):
    """只有声明在 fuzzy_fields 里的字符串列走 LIKE；其余过滤列保持等值。"""
    log, _ = stub(monkeypatch, responses=[[{"x": "ab", "y": 1}]])
    payload = sql_exec.execute(FUZZY_QUERY, {"x": "a", "y": 1}, "/cfg")
    statement, params = log[0]
    assert statement == (
        "SELECT `x`, `y` FROM `a` WHERE `x` LIKE %s AND `y` = %s LIMIT %s")
    assert params == ["%a%", 1, 100]
    assert payload["success"] is True


def test_fuzzy_query_escapes_like_wildcards(monkeypatch):
    log, _ = stub(monkeypatch)
    sql_exec.execute(FUZZY_QUERY, {"x": "a%b_c\\d"}, "/cfg")
    _, params = log[0]
    assert params == ["%a\\%b\\_c\\\\d%", 100]


def test_fuzzy_query_skips_empty_string_filter(monkeypatch):
    """空串按未传处理：跳过条件，不能变成 LIKE '%%' 匹配所有行。"""
    log, _ = stub(monkeypatch)
    sql_exec.execute(FUZZY_QUERY, {"x": "", "y": 2}, "/cfg")
    statement, params = log[0]
    assert statement == "SELECT `x`, `y` FROM `a` WHERE `y` = %s LIMIT %s"
    assert params == [2, 100]


def test_fuzzy_require_all_treats_empty_string_as_missing(monkeypatch):
    log, _ = stub(monkeypatch)
    decl = {"name": "query_fuzzy_required", "sql": {
        **FUZZY_QUERY["sql"], "require_all": ["x"],
    }}
    payload = sql_exec.execute(decl, {"x": ""}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "400"
    assert "缺少必填过滤参数" in payload["error"]["message"]
    assert log == []


# ─── 新增 / 修改 / 删除 ────────────────────────────────────────────────────


def test_create_insert_and_affected_rows(monkeypatch):
    log, _ = stub(monkeypatch, rowcount=1)
    payload = sql_exec.execute(CREATE, {"x": 1, "y": 2}, "/cfg")
    statement, params = log[0]
    assert statement == "INSERT INTO `a` (`x`, `y`) VALUES (%s, %s)"
    assert params == [1, 2]
    assert payload["data"] == {"affected_rows": 1}


def test_create_skips_absent_columns(monkeypatch):
    """未传的 write 列不进 INSERT：显式 NULL 会覆盖库表 DEFAULT（有默认值的列是可选的）。"""
    log, _ = stub(monkeypatch, rowcount=1)
    payload = sql_exec.execute(CREATE, {"x": 1, "y": None}, "/cfg")
    statement, params = log[0]
    assert statement == "INSERT INTO `a` (`x`) VALUES (%s)"
    assert params == [1]
    assert payload["data"] == {"affected_rows": 1}


def test_create_without_any_value_fails(monkeypatch):
    stub(monkeypatch)
    payload = sql_exec.execute(CREATE, {"y": None}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "400"


def test_create_reads_back_by_lastrowid(monkeypatch):
    log, _ = stub(monkeypatch, responses=[[], [{"id": 7, "x": 1}]], rowcount=1, lastrowid=7)
    decl = {**CREATE, "sql": {**CREATE["sql"], "select": ["id", "x"]}}
    payload = sql_exec.execute(decl, {"x": 1, "y": 2}, "/cfg")
    assert log[1][0] == "SELECT `id`, `x` FROM `a` WHERE `id` = %s"
    assert log[1][1] == [7]
    assert payload["data"] == {"result": [{"id": 7, "x": 1}]}


def test_update_builds_set_and_where(monkeypatch):
    log, _ = stub(monkeypatch, rowcount=1)
    sql_exec.execute(UPDATE, {"y": 5, "id": 9}, "/cfg")
    statement, params = log[0]
    assert statement == "UPDATE `a` SET `y` = %s WHERE `id` = %s"
    assert params == [5, 9]


def test_update_sets_only_supplied_columns(monkeypatch):
    """部分更新：只有主键必填，未传的 write 列不 SET（data-model §2.1）。"""
    log, _ = stub(monkeypatch, rowcount=1)
    decl = {**UPDATE, "sql": {**UPDATE["sql"], "write": ["x", "y"]}}
    sql_exec.execute(decl, {"y": 5, "id": 9}, "/cfg")
    statement, params = log[0]
    assert statement == "UPDATE `a` SET `y` = %s WHERE `id` = %s"
    assert params == [5, 9]


def test_update_without_any_value_fails(monkeypatch):
    stub(monkeypatch)
    payload = sql_exec.execute(UPDATE, {"id": 9}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "400"


def test_update_without_write_column_fails(monkeypatch):
    stub(monkeypatch)
    decl = {**UPDATE, "sql": {**UPDATE["sql"], "write": []}}
    payload = sql_exec.execute(decl, {"id": 1}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "400"


def test_delete_requires_pk_value(monkeypatch):
    stub(monkeypatch)
    payload = sql_exec.execute(DELETE, {}, "/cfg")
    assert payload["success"] is False
    assert "主键参数" in payload["error"]["message"]


def test_delete_without_pk_declared_is_rejected(monkeypatch):
    stub(monkeypatch)
    decl = {**DELETE, "sql": {**DELETE["sql"], "pk": []}}
    payload = sql_exec.execute(decl, {}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "400"


def test_delete_builds_where(monkeypatch):
    log, _ = stub(monkeypatch, rowcount=2)
    payload = sql_exec.execute(DELETE, {"id": 3}, "/cfg")
    assert log[0][0] == "DELETE FROM `a` WHERE `id` = %s"
    assert payload["data"] == {"affected_rows": 2}


# ─── 错误映射 ───────────────────────────────────────────────────────────────


def test_unreachable_raises_runtime_error(monkeypatch):
    stub(monkeypatch, error=mysql.connector.OperationalError("Can't connect", errno=2003))
    with pytest.raises(RuntimeError, match="不可达"):
        sql_exec.execute(QUERY, {}, "/cfg")


def test_integrity_error_returns_business_failure(monkeypatch):
    stub(monkeypatch, error=mysql.connector.IntegrityError("Duplicate entry '1'", errno=1062))
    payload = sql_exec.execute(CREATE, {"x": 1, "y": 2}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "409"
    assert "约束冲突" in payload["error"]["message"]


def test_data_error_returns_400(monkeypatch):
    stub(monkeypatch, error=mysql.connector.DataError("Incorrect integer value", errno=1366))
    payload = sql_exec.execute(CREATE, {"x": "abc", "y": 2}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "400"


def test_missing_required_column_returns_400(monkeypatch):
    """缺必填列（errno 1364）是调用方错误：业务拒绝，不得混进可重试的 isError（FR-017）。"""
    stub(monkeypatch, error=mysql.connector.DatabaseError(
        "1364 (HY000): Field 'y' doesn't have a default value", errno=1364))
    payload = sql_exec.execute(CREATE, {"x": 1}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "400"


def test_missing_connection_raises_runtime_error(monkeypatch, tmp_path):
    monkeypatch.setattr(sql_exec, "resolve_connection", sql_exec.resolve_connection)
    with pytest.raises(RuntimeError, match="不存在"):
        sql_exec.execute(QUERY, {}, tmp_path)
