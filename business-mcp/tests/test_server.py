# -*- coding: utf-8 -*-
"""工具分派单测（server）。

一处真相：``sql.mode`` 决定执行器——``script`` 走 ``tx_exec``，其余（含缺省）走 ``sql_exec``。
新增模式不得改到既有路径上（spec 016 FR-013）。
"""
import asyncio
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT))
sys.path.insert(0, str(_REPO_ROOT.parent / "mcp-shared"))

import server  # noqa: E402
import sql_exec  # noqa: E402
import tx_exec  # noqa: E402


def test_executor_selection_by_mode():
    assert server._executor_of({"sql": {"mode": "script"}}) is tx_exec.execute
    assert server._executor_of({"sql": {"mode": "custom"}}) is sql_exec.execute
    assert server._executor_of({"sql": {}}) is sql_exec.execute


def _capture(monkeypatch):
    calls: list[str] = []

    def fake_tx(decl, args, config_dir, *, deadline):
        assert isinstance(deadline, tx_exec.TransactionDeadline)
        calls.append("tx")
        return {"success": True, "data": {"steps": []}, "error": None}

    def fake_sql(decl, args, config_dir):
        calls.append("sql")
        return {"success": True, "data": {"result": []}, "error": None}

    monkeypatch.setattr(server.tx_exec, "execute", fake_tx)
    monkeypatch.setattr(server.sql_exec, "execute", fake_sql)
    return calls


def test_script_mode_uses_tx_exec(monkeypatch):
    calls = _capture(monkeypatch)
    asyncio.run(server._call_sql({"name": "tx_a", "sql": {"mode": "script"}}, {}))
    assert calls == ["tx"]


def test_table_and_custom_modes_keep_sql_exec(monkeypatch):
    calls = _capture(monkeypatch)
    asyncio.run(server._call_sql({"name": "query_a", "sql": {"op": "query"}}, {}))
    asyncio.run(server._call_sql({"name": "query_b", "sql": {"mode": "custom"}}, {}))
    assert calls == ["sql", "sql"]
