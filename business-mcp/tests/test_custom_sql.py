# -*- coding: utf-8 -*-
"""自定义 SQL 的运行期行为（sql_exec，spec FR-025/FR-028）。

锁三点：
1. ``:name`` → 驱动占位符，**按出现顺序**绑定；同名重复按位置重复绑定；
2. 外层强制包裹并加 ``LIMIT 500``（用户语句自带 LIMIT 也不放宽）；
3. 缺参数 → ``success=false``；不可达 → ``isError``（RuntimeError）。
"""
import sys
from pathlib import Path

import mysql.connector
import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT))
# 容器内 mcp-shared 被复制到 /app，本地跑测试时手动加进 sys.path（envelope 的唯一来源）
sys.path.insert(0, str(_REPO_ROOT.parent / "mcp-shared"))

import sql_exec  # noqa: E402

CUSTOM = {"name": "query_custom", "sql": {
    "connection": "c", "op": "query", "mode": "custom", "tables": ["a"],
    "statement": "SELECT x FROM a WHERE x = :p AND y = :q",
    "params": [{"name": "p", "type": "string"}, {"name": "q", "type": "string"}],
}}


class FakeCursor:
    def __init__(self, responses, log, error=None):
        self._responses = list(responses)
        self._log = log
        self._rows = []
        self.rowcount = 0
        self.lastrowid = None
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

    def cursor(self, dictionary=True):
        return self._cursor

    def close(self):
        pass


def stub(monkeypatch, responses=(), error=None):
    log = []
    cursor = FakeCursor(responses, log, error=error)
    monkeypatch.setattr(sql_exec, "connect", lambda info, **kwargs: FakeConn(cursor))
    monkeypatch.setattr(sql_exec, "resolve_connection", lambda name, cfg: {"name": name})
    return log


def test_binding_order_and_outer_limit(monkeypatch):
    log = stub(monkeypatch, responses=[[{"x": 1}]])
    payload = sql_exec.execute(CUSTOM, {"q": "b", "p": "a"}, "/cfg")
    statement, params = log[0]
    assert statement == (
        "SELECT * FROM (SELECT x FROM a WHERE x = %s AND y = %s) AS _q LIMIT 500")
    assert params == ["a", "b"]
    assert payload["data"] == {"result": [{"x": 1}]}


def test_trailing_semicolon_from_stored_declaration_is_stripped(monkeypatch):
    """存量接口可能把带末尾分号的语句落了盘：包裹时裁掉，否则内层分号触发 MySQL 1064。"""
    log = stub(monkeypatch)
    decl = {**CUSTOM, "sql": {**CUSTOM["sql"],
                              "statement": "SELECT x FROM a WHERE x = :p AND y = :q;"}}
    sql_exec.execute(decl, {"p": "a", "q": "b"}, "/cfg")
    statement, _params = log[0]
    assert statement == (
        "SELECT * FROM (SELECT x FROM a WHERE x = %s AND y = %s) AS _q LIMIT 500")
    assert ";" not in statement


def test_repeated_param_bound_by_position(monkeypatch):
    log = stub(monkeypatch)
    decl = {**CUSTOM, "sql": {**CUSTOM["sql"],
                              "statement": "SELECT x FROM a WHERE x = :p OR y = :p"}}
    sql_exec.execute(decl, {"p": "v"}, "/cfg")
    statement, params = log[0]
    assert statement.count("%s") == 2
    assert params == ["v", "v"]


def test_string_literal_placeholder_is_not_bound(monkeypatch):
    log = stub(monkeypatch)
    decl = {**CUSTOM, "sql": {**CUSTOM["sql"],
                              "statement": "SELECT ':p' AS lit FROM a WHERE x = :p"}}
    sql_exec.execute(decl, {"p": "v"}, "/cfg")
    statement, params = log[0]
    assert "':p'" in statement
    assert params == ["v"]


def test_placeholder_in_line_comment_is_not_bound(monkeypatch):
    """注释里的 ``:q`` 不是参数：core 校验会跳过它，运行期若照扫会多绑一个 NULL。

    回归（2026-12-10）：曾出现「校验通过 → 运行期 400 / 参数个数对不上」。
    """
    log = stub(monkeypatch)
    decl = {**CUSTOM, "sql": {**CUSTOM["sql"],
                              "statement": "SELECT x FROM a WHERE x = :p -- 备注 :q"}}
    sql_exec.execute(decl, {"p": "v"}, "/cfg")
    statement, params = log[0]
    assert statement.count("%s") == 1
    assert "-- 备注 :q" in statement
    assert params == ["v"]


def test_placeholder_in_block_comment_is_not_bound(monkeypatch):
    log = stub(monkeypatch)
    decl = {**CUSTOM, "sql": {**CUSTOM["sql"],
                              "statement": "SELECT /* :q */ x FROM a WHERE x = :p"}}
    sql_exec.execute(decl, {"p": "v"}, "/cfg")
    statement, params = log[0]
    assert statement.count("%s") == 1
    assert "/* :q */" in statement
    assert params == ["v"]


def test_missing_required_argument_returns_business_failure(monkeypatch):
    stub(monkeypatch)
    decl = {**CUSTOM, "sql": {**CUSTOM["sql"], "params": [
        {"name": "p", "type": "string", "required": True}, {"name": "q", "type": "string"}]}}
    payload = sql_exec.execute(decl, {"q": "b"}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "400"
    assert "缺少参数值" in payload["error"]["message"]


def test_missing_optional_argument_binds_null(monkeypatch):
    """未标 required 的参数缺省绑 NULL，语句才能写 (:p IS NULL OR x = :p)。"""
    log = stub(monkeypatch)
    sql_exec.execute(CUSTOM, {"p": "a"}, "/cfg")
    statement, params = log[0]
    assert params == ["a", None]


REQUIRE_ANY_CUSTOM = {"name": "query_custom_any", "sql": {
    "connection": "c", "op": "query", "mode": "custom", "tables": ["a"],
    "statement": "SELECT x FROM a WHERE (:p IS NULL OR x = :p) AND (:q IS NULL OR y = :q)",
    "params": [{"name": "p", "type": "string"}, {"name": "q", "type": "string"}],
    "require_any": ["p", "q"],
}}


def test_require_any_rejects_when_nothing_supplied(monkeypatch):
    log = stub(monkeypatch)
    payload = sql_exec.execute(REQUIRE_ANY_CUSTOM, {}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "400"
    assert "至少需提供以下之一" in payload["error"]["message"]
    assert log == []


def test_require_any_passes_with_one_param(monkeypatch):
    log = stub(monkeypatch, responses=[[{"x": 1}]])
    payload = sql_exec.execute(REQUIRE_ANY_CUSTOM, {"q": "kw"}, "/cfg")
    assert payload["success"] is True
    _, params = log[0]
    assert params == [None, None, "kw", "kw"]


def test_unreachable_raises(monkeypatch):
    stub(monkeypatch, error=mysql.connector.OperationalError("Lost connection", errno=2013))
    with pytest.raises(RuntimeError):
        sql_exec.execute(CUSTOM, {"p": "a", "q": "b"}, "/cfg")


# ─── 模糊查询（2026-12-18）─────────────────────────────────────────────────

FUZZY_CUSTOM = {"name": "query_custom_fuzzy", "sql": {
    "connection": "c", "op": "query", "mode": "custom", "tables": ["a"],
    "statement": "SELECT x FROM a WHERE (:p IS NULL OR x = :p) AND y = :q",
    "params": [{"name": "p", "type": "string"}, {"name": "q", "type": "integer"}],
    "fuzzy": True,
}}


def test_fuzzy_custom_rewrites_equality_for_string_param_only(monkeypatch):
    log = stub(monkeypatch, responses=[[{"x": 1}]])
    payload = sql_exec.execute(FUZZY_CUSTOM, {"p": "kw", "q": 2}, "/cfg")
    statement, params = log[0]
    assert "x LIKE %s" in statement
    assert "y = %s" in statement
    assert params == ["kw", "%kw%", 2]
    assert payload["success"] is True


def test_fuzzy_custom_keeps_existing_like_and_escapes_wildcards(monkeypatch):
    log = stub(monkeypatch)
    decl = {**FUZZY_CUSTOM, "sql": {
        **FUZZY_CUSTOM["sql"],
        "statement": "SELECT x FROM a WHERE x LIKE :p AND y = :q",
    }}
    sql_exec.execute(decl, {"p": "100%_\\x", "q": 2}, "/cfg")
    statement, params = log[0]
    assert statement == "SELECT * FROM (SELECT x FROM a WHERE x LIKE %s AND y = %s) AS _q LIMIT 500"
    assert params == ["%100\\%\\_\\\\x%", 2]


def test_fuzzy_custom_empty_string_binds_null_and_skips(monkeypatch):
    log = stub(monkeypatch)
    sql_exec.execute(FUZZY_CUSTOM, {"p": "", "q": 2}, "/cfg")
    _, params = log[0]
    assert params == [None, None, 2]


def test_fuzzy_custom_required_empty_string_rejected(monkeypatch):
    stub(monkeypatch)
    decl = {**FUZZY_CUSTOM, "sql": {
        **FUZZY_CUSTOM["sql"],
        "params": [{"name": "p", "type": "string", "required": True},
                   {"name": "q", "type": "integer"}],
    }}
    payload = sql_exec.execute(decl, {"p": "", "q": 2}, "/cfg")
    assert payload["success"] is False
    assert payload["error"]["code"] == "400"
    assert "缺少参数值：p" in payload["error"]["message"]


def test_fuzzy_custom_reversed_equality_rewritten(monkeypatch):
    log = stub(monkeypatch)
    decl = {**FUZZY_CUSTOM, "sql": {
        **FUZZY_CUSTOM["sql"],
        "statement": "SELECT x FROM a WHERE :p = x",
    }}
    sql_exec.execute(decl, {"p": "kw"}, "/cfg")
    statement, params = log[0]
    assert "x LIKE %s" in statement
    assert params == ["%kw%"]


def test_user_limit_is_not_widened(monkeypatch):
    log = stub(monkeypatch)
    decl = {**CUSTOM, "sql": {**CUSTOM["sql"],
                              "statement": "SELECT x FROM a LIMIT 10"}}
    sql_exec.execute(decl, {}, "/cfg")
    statement, _ = log[0]
    assert statement.endswith("AS _q LIMIT 500")
