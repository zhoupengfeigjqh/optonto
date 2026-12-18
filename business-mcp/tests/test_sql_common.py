# -*- coding: utf-8 -*-
"""共用原语单测（sql_common）。

锁定三件事：
1. 异常分类口径与既有 ``sql_exec`` 完全一致（约束 409 / 参数 400 / 其余可重试）；
2. ``:name`` 绑定：同名按位置重复绑定、字符串与注释里的 ``:x`` 不绑定、可选参数绑 NULL、
   required 缺参抛 ``Reject(400)``；
3. ``strip_nulls`` 递归剔除 null（信封里"缺省=不存在"的唯一实现）。
"""
import sys
from pathlib import Path

import mysql.connector
import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT))
sys.path.insert(0, str(_REPO_ROOT.parent / "mcp-shared"))

import sql_common  # noqa: E402


def test_integrity_error_is_business_conflict():
    code, message = sql_common.classify_error(mysql.connector.IntegrityError("dup", errno=1062))
    assert code == 409
    assert "业务约束冲突" in message


def test_data_error_is_argument_error():
    code, message = sql_common.classify_error(mysql.connector.DataError("bad int", errno=1366))
    assert code == 400
    assert "类型不匹配" in message


def test_lock_wait_is_retryable():
    code, _message = sql_common.classify_error(mysql.connector.OperationalError("lock wait", errno=1205))
    assert code is None


def test_interface_error_is_retryable():
    code, _message = sql_common.classify_error(mysql.connector.InterfaceError("gone", errno=2013))
    assert code is None


def test_unknown_error_is_retryable_with_message():
    code, message = sql_common.classify_error(mysql.connector.Error("boom", errno=1146))
    assert code is None
    assert "1146" in message


def test_bind_repeats_same_name_in_order():
    statement, params = sql_common.bind_named_params(
        "UPDATE t SET a = :x WHERE b = :x AND c = :y", {"x": 1, "y": 2})
    assert statement == "UPDATE t SET a = %s WHERE b = %s AND c = %s"
    assert params == [1, 1, 2]


def test_bind_skips_string_literals_and_comments():
    statement, params = sql_common.bind_named_params(
        "SELECT ':x' AS s, a FROM t WHERE a = :a -- 备注 :y", {"a": 5})
    assert "':x'" in statement
    assert "-- 备注 :y" in statement
    assert params == [5]


def test_bind_optional_missing_binds_none():
    statement, params = sql_common.bind_named_params(
        "SELECT * FROM t WHERE (:p IS NULL OR a = :p)", {}, optional={"p"})
    assert statement.count("%s") == 2
    assert params == [None, None]


def test_bind_required_missing_rejects():
    with pytest.raises(sql_common.Reject) as excinfo:
        sql_common.bind_named_params("SELECT * FROM t WHERE a = :p", {})
    assert excinfo.value.code == 400
    assert "缺少参数值：p" in excinfo.value.message


def test_strip_trailing_semicolon_only_tail():
    assert sql_common.strip_trailing_semicolon(" SELECT 1 ; ") == "SELECT 1"
    assert sql_common.strip_trailing_semicolon("SELECT ';'") == "SELECT ';'"


def test_strip_nulls_recurses():
    payload = {"a": None, "b": [{"c": None, "d": 1}], "e": 0}
    assert sql_common.strip_nulls(payload) == {"b": [{"d": 1}], "e": 0}


def test_escape_like_escapes_wildcards_and_backslash():
    assert sql_common.escape_like("100%_\\a") == "100\\%\\_\\\\a"
    assert sql_common.like_pattern("a%b") == "%a\\%b%"
