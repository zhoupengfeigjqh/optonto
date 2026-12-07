# -*- coding: utf-8 -*-
"""声明加载校验单测（decls）。

唯一来源 ``interfaces.yaml``（013 主线，``sql`` 分支）锁定：合法四类声明、``mode: custom``、
空文件、文件缺失、YAML 损坏、缺字段、非法 op、重复名、输出列为空，以及 REST 声明已被拒绝。
存量 ``config/tools.yaml`` 与 ``endpoint`` 分支已于 T068 下线。

配置错误必须启动即炸（抛 ``ValueError``），不静默跳过——本服务由人手工运维。
"""
import sys
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT / "business-mcp"))

from decls import load_interface_decls  # noqa: E402


def _write(tmp_path, tools, name="interfaces.yaml"):
    path = tmp_path / name
    path.write_text(yaml.safe_dump({"tools": tools}, allow_unicode=True), encoding="utf-8")
    return path


def _query(**over):
    decl = {
        "name": "query_a",
        "title": "查询 A",
        "description": "查询 a（连接 c）",
        "sql": {"connection": "c", "op": "query", "table": "a", "select": ["x"], "where": []},
        "inputSchema": {"type": "object", "properties": {}},
        "outputSchema": {"type": "object", "properties": {"result": {"type": "array"}}},
    }
    decl.update(over)
    return decl


def _custom(**over):
    decl = _query(name="query_custom")
    decl["sql"] = {
        "connection": "c", "op": "query", "mode": "custom", "tables": ["a"],
        "statement": "SELECT x FROM a WHERE x = :p",
        "params": [{"name": "p", "type": "string"}],
    }
    decl["outputSchema"] = {
        "type": "object",
        "properties": {"result": {"type": "array", "items": {"type": "object",
                                                             "properties": {"x": {"type": "string"}}}}},
    }
    decl.update(over)
    return decl


def test_custom_require_any_must_reference_declared_params(tmp_path):
    bad = _custom()
    bad["sql"] = {**bad["sql"], "params": [{"name": "p", "type": "string"}, {"name": "q", "type": "string"}],
                  "require_any": ["p", "ghost"]}
    with pytest.raises(ValueError, match="require_any 含未声明的参数"):
        load_interface_decls(_write(tmp_path, [bad]))


def test_custom_require_any_single_param_rejected(tmp_path):
    bad = _custom()
    bad["sql"] = {**bad["sql"], "require_any": ["p"]}
    with pytest.raises(ValueError, match="至少需要两个参数"):
        load_interface_decls(_write(tmp_path, [bad]))


def test_custom_require_all_rejected(tmp_path):
    bad = _custom()
    bad["sql"] = {**bad["sql"], "params": [{"name": "p", "type": "string"}, {"name": "q", "type": "string"}],
                  "require_all": ["p"]}
    with pytest.raises(ValueError, match="不支持 sql.require_all"):
        load_interface_decls(_write(tmp_path, [bad]))


def test_custom_require_any_accepted_when_valid(tmp_path):
    ok = _custom()
    ok["sql"] = {**ok["sql"], "params": [{"name": "p", "type": "string"}, {"name": "q", "type": "string"}],
                 "require_any": ["p", "q"]}
    assert set(load_interface_decls(_write(tmp_path, [ok]))) == {"query_custom"}


# ─── interfaces.yaml ────────────────────────────────────────────────────────


def test_missing_file_means_empty(tmp_path):
    assert load_interface_decls(tmp_path / "nope.yaml") == {}


def test_empty_file_means_empty(tmp_path):
    path = tmp_path / "interfaces.yaml"
    path.write_text("", encoding="utf-8")
    assert load_interface_decls(path) == {}


def test_empty_tools_means_empty(tmp_path):
    path = tmp_path / "interfaces.yaml"
    path.write_text("tools: []\n", encoding="utf-8")
    assert load_interface_decls(path) == {}


def test_corrupted_yaml_fails_with_path(tmp_path):
    path = tmp_path / "interfaces.yaml"
    path.write_text("tools: [{name: x\n", encoding="utf-8")
    with pytest.raises(ValueError, match="解析失败"):
        load_interface_decls(path)


def test_tools_not_array_rejected(tmp_path):
    path = tmp_path / "interfaces.yaml"
    path.write_text("tools: {name: x}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="必须是数组"):
        load_interface_decls(path)


def test_four_kinds_of_sql_ops_load(tmp_path):
    decls = [
        _query(name="query_a"),
        _query(name="create_a", sql={"connection": "c", "op": "create", "table": "a",
                                     "write": ["x"], "select": []}),
        _query(name="update_a", sql={"connection": "c", "op": "update", "table": "a",
                                     "write": ["x"], "pk": ["id"]}),
        _query(name="delete_a", sql={"connection": "c", "op": "delete", "table": "a", "pk": ["id"]}),
    ]
    loaded = load_interface_decls(_write(tmp_path, decls))
    assert set(loaded) == {"query_a", "create_a", "update_a", "delete_a"}


def test_custom_decl_loads(tmp_path):
    loaded = load_interface_decls(_write(tmp_path, [_custom()]))
    assert loaded["query_custom"]["sql"]["mode"] == "custom"


def test_missing_required_field_rejected(tmp_path):
    bad = _query()
    del bad["outputSchema"]
    with pytest.raises(ValueError, match="outputSchema"):
        load_interface_decls(_write(tmp_path, [bad]))


def test_missing_title_rejected(tmp_path):
    with pytest.raises(ValueError, match="title"):
        load_interface_decls(_write(tmp_path, [_query(title="")]))


def test_illegal_op_rejected(tmp_path):
    with pytest.raises(ValueError, match="sql.op"):
        load_interface_decls(_write(tmp_path, [_query(sql={"connection": "c", "op": "upsert", "table": "a"})]))


def test_duplicate_name_rejected(tmp_path):
    with pytest.raises(ValueError, match="重复"):
        load_interface_decls(_write(tmp_path, [_query(), _query()]))


def test_query_without_select_rejected(tmp_path):
    with pytest.raises(ValueError, match="sql.select"):
        load_interface_decls(_write(tmp_path, [_query(sql={"connection": "c", "op": "query", "table": "a"})]))


def test_delete_without_pk_rejected(tmp_path):
    with pytest.raises(ValueError, match="sql.pk"):
        load_interface_decls(_write(tmp_path, [_query(sql={"connection": "c", "op": "delete", "table": "a"})]))


def test_require_groups_must_stay_inside_where(tmp_path):
    bad = _query(sql={"connection": "c", "op": "query", "table": "a",
                      "select": ["x"], "where": ["x"], "require_any": ["x", "z"]})
    with pytest.raises(ValueError, match="require_any 含未声明的过滤字段"):
        load_interface_decls(_write(tmp_path, [bad]))


def test_require_all_and_any_conflict(tmp_path):
    bad = _query(sql={"connection": "c", "op": "query", "table": "a", "select": ["x"],
                      "where": ["x", "y"], "require_all": ["x"], "require_any": ["x", "y"]})
    with pytest.raises(ValueError, match="不能同时声明"):
        load_interface_decls(_write(tmp_path, [bad]))


def test_require_any_single_field_rejected(tmp_path):
    bad = _query(sql={"connection": "c", "op": "query", "table": "a", "select": ["x"],
                      "where": ["x"], "require_any": ["x"]})
    with pytest.raises(ValueError, match="至少需要两个字段"):
        load_interface_decls(_write(tmp_path, [bad]))


def test_require_groups_accepted_when_valid(tmp_path):
    ok = _query(sql={"connection": "c", "op": "query", "table": "a", "select": ["x"],
                     "where": ["x", "y"], "require_any": ["x", "y"]})
    assert set(load_interface_decls(_write(tmp_path, [ok]))) == {"query_a"}


def test_custom_requires_tables(tmp_path):
    bad = _custom()
    bad["sql"]["tables"] = []
    with pytest.raises(ValueError, match="sql.tables"):
        load_interface_decls(_write(tmp_path, [bad]))


def test_custom_requires_query_op(tmp_path):
    bad = _custom()
    bad["sql"]["op"] = "delete"
    with pytest.raises(ValueError, match="只允许 op=query"):
        load_interface_decls(_write(tmp_path, [bad]))


def test_custom_requires_output_columns(tmp_path):
    bad = _custom()
    bad["outputSchema"] = {"type": "object", "properties": {"result": {"type": "array"}}}
    with pytest.raises(ValueError, match="不能为空"):
        load_interface_decls(_write(tmp_path, [bad]))


def test_custom_param_needs_type(tmp_path):
    bad = _custom()
    bad["sql"]["params"] = [{"name": "p"}]
    with pytest.raises(ValueError, match="type"):
        load_interface_decls(_write(tmp_path, [bad]))


def test_schema_type_must_be_object(tmp_path):
    with pytest.raises(ValueError, match="type 必须是 object"):
        load_interface_decls(_write(tmp_path, [_query(inputSchema={"type": "array", "properties": {}})]))


# ─── REST 分支已下线 ────────────────────────────────────────────────────────


def test_rest_decl_rejected_after_retirement(tmp_path):
    """T068：没有 ``sql`` 的声明一律拒绝（不再兼容 ``endpoint`` 分支）。"""
    rest = {
        "name": "query_x",
        "title": "查询 X",
        "description": "查询 X",
        "endpoint": {"method": "GET", "path": "/api/x"},
        "inputSchema": {"type": "object", "properties": {}},
        "outputSchema": {"type": "object", "properties": {}},
    }
    with pytest.raises(ValueError, match="必须声明 sql"):
        load_interface_decls(_write(tmp_path, [rest]))
