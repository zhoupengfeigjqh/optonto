# -*- coding: utf-8 -*-
"""MCP 分发器单测（_call_engine_mcp）——引擎唯一形态=MCP，engine_type 已删出 schema。

mcp 客户端连接（_mcp_call_tool）整体打桩——单测只锁定分发器的本责：
target 校验、输入映射翻译（换名，未映射字段透传）、输出映射翻译（白名单）、错误穿透、
target.headers 鉴权头透传、已删除类型（SQL/HTTP）显式标注的报错兜底。
"""
import asyncio
import logging
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT / "mcp-shared"))
sys.path.insert(0, str(_REPO_ROOT / "data-engine-mcp"))

import executor


def _de(**over):
    de = {
        "name": "查询原材料",
        "behavior_name": "queryRawMaterial",
        "target": {"server_url": "http://optonto-business-mcp:8004/mcp", "tool_name": "query_raw_materials"},
        "input_mapping": {"原材料名称": "rawMaterialName"},
        "output_mapping": {"材料编号": "rawMaterialId", "单位": "unit"},
    }
    de.update(over)
    return de


def test_missing_target_raises_value_error():
    with pytest.raises(ValueError, match="server_url"):
        asyncio.run(executor._call_engine_mcp(_de(target={}), {}))
    with pytest.raises(ValueError, match="server_url"):
        asyncio.run(executor._call_engine_mcp(_de(target={"server_url": "http://x/mcp"}), {}))


def test_dispatch_translates_input_and_output(monkeypatch):
    captured = {}

    async def fake_call(server_url, tool_name, arguments, headers=None):
        captured.update(server_url=server_url, tool_name=tool_name, arguments=arguments, headers=headers)
        return {"rawMaterialId": "RM-001", "unit": "吨", "extra": "丢"}

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    result = asyncio.run(executor._call_engine_mcp(
        _de(), {"原材料名称": "高强度钢板", "未映射字段": "不进下游"}))

    assert captured["server_url"] == "http://optonto-business-mcp:8004/mcp"
    assert captured["tool_name"] == "query_raw_materials"
    # 输入映射：换名，未映射字段原样透传（与 HTTP 型同口径——_translate_input 非白名单）
    assert captured["arguments"] == {"rawMaterialName": "高强度钢板", "未映射字段": "不进下游"}
    # 输出映射：换名 + 白名单（extra 未映射被丢弃）；出口包统一信封
    assert result == {"success": True, "data": {"材料编号": "RM-001", "单位": "吨"}, "error": None}


def test_downstream_error_passthrough(monkeypatch):
    async def fake_call(server_url, tool_name, arguments, headers=None):
        raise RuntimeError("下游 MCP 工具 query_raw_materials 报错: boom")

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    with pytest.raises(RuntimeError, match="boom"):
        asyncio.run(executor._call_engine_mcp(_de(), {"原材料名称": "x"}))


def test_execute_behavior_routes_mcp_engine(monkeypatch):
    """行为入口走 MCP 分发（缺省即 MCP，无需 engine_type）。"""
    data = {
        "behaviors": [{"name": "queryRawMaterial", "params": {}}],
        "data_engines": [_de()],
    }
    monkeypatch.setattr(executor.data_store, "load_ontology_data_by_id",
                        lambda oid: (data, "生产调度", "原材料采购和库存"))

    async def fake_call(server_url, tool_name, arguments, headers=None):
        return {}

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    result = asyncio.run(executor.execute_behavior(1, "queryRawMaterial", {}))
    assert result["success"] is True


def test_target_headers_forwarded(monkeypatch):
    """target.headers 配置的鉴权头透传给下游 MCP 连接；未配置时传 None。"""
    captured = {}

    async def fake_call(server_url, tool_name, arguments, headers=None):
        captured["headers"] = headers
        return {}

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    de = _de(target={"server_url": "http://x/mcp", "tool_name": "t",
                     "headers": {"Authorization": "Bearer tok-1"}})
    asyncio.run(executor._call_engine_mcp(de, {}))
    assert captured["headers"] == {"Authorization": "Bearer tok-1"}

    asyncio.run(executor._call_engine_mcp(_de(), {}))
    assert captured["headers"] is None


def test_映射值重复时告警(monkeypatch, caplog):
    """同一映射值被两个源字段指向 → 翻译时后者覆盖前者，warn-only 留痕（设计期难自查）。"""
    async def fake_call(server_url, tool_name, arguments, headers=None):
        return {}

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    with caplog.at_level(logging.WARNING):
        asyncio.run(executor._call_engine_mcp(_de(input_mapping={"a": "z", "b": "z"}), {"a": 1, "b": 2}))
    assert "同指" in caplog.text


def test_输出映射全未命中时告警(monkeypatch, caplog):
    """映射目标路径与真实响应根结构不一致（裸数组 vs result[*].x）→ 白名单滤空并告警。"""
    async def fake_call(server_url, tool_name, arguments, headers=None):
        return [{"rawMaterialId": "RM-1"}]

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    de = _de(output_mapping={"data": "result", "data[*].rawMaterialId": "result[*].rawMaterialId"})
    with caplog.at_level(logging.WARNING):
        result = asyncio.run(executor._call_engine_mcp(de, {}))
    assert result["data"] == [{}]
    assert "输出映射未命中任何字段" in caplog.text


def test_正常白名单过滤不误报零命中(monkeypatch, caplog):
    """有字段被丢弃但仍有映射命中（或未配映射）时，不得触发零命中告警。"""
    async def fake_call(server_url, tool_name, arguments, headers=None):
        return {"rawMaterialId": "RM-1", "extra": "丢"}

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    with caplog.at_level(logging.WARNING):
        asyncio.run(executor._call_engine_mcp(_de(), {}))          # 部分命中
        asyncio.run(executor._call_engine_mcp(_de(output_mapping={}), {}))  # 无映射：原样返回
    assert "输出映射未命中任何字段" not in caplog.text


def test_deleted_engine_type_raises(monkeypatch):
    """显式标已删除类型（SQL/HTTP）的旧配置 → ValueError 兜底（executor._ensure_mcp）。"""
    data = {
        "behaviors": [{"name": "queryRawMaterial", "params": {}}],
        "data_engines": [_de(engine_type="SQL")],
    }
    monkeypatch.setattr(executor.data_store, "load_ontology_data_by_id",
                        lambda oid: (data, "生产调度", "原材料采购和库存"))
    with pytest.raises(ValueError, match="已删除的 SQL 型"):
        asyncio.run(executor.execute_behavior(1, "queryRawMaterial", {}))


# ─── 统一信封（2026-12-04，见 specs/2026-12-04-unified-envelope.md）──────────────

def test_目标信封解包后只映射data(monkeypatch):
    """目标是统一信封时，映射只看 data 内部，信封字段不进结果。"""
    async def fake_call(server_url, tool_name, arguments, headers=None):
        return {"success": True, "data": {"rawMaterialId": "RM-001", "unit": "吨"}, "error": None}

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    result = asyncio.run(executor._call_engine_mcp(_de(), {}))
    assert result == {"success": True, "data": {"材料编号": "RM-001", "单位": "吨"}, "error": None}


def test_目标业务失败原样透传不映射(monkeypatch):
    """业务拒绝走成功通道回 success=False：不重试、不映射、不补壳。"""
    failure = {"success": False, "data": None, "error": {"code": "1001", "message": "库存不足"}}

    async def fake_call(server_url, tool_name, arguments, headers=None):
        return dict(failure)

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    assert asyncio.run(executor._call_engine_mcp(_de(), {})) == failure


def test_envelope为none时整包当data(monkeypatch):
    """第三方负载自带 success 字段：显式 none 后整包当 data，不被误剥成信封。"""
    async def fake_call(server_url, tool_name, arguments, headers=None):
        return {"success": False, "msg": "任务完成", "rawMaterialId": "RM-1"}

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    de = _de(target={"server_url": "http://x/mcp", "tool_name": "t", "envelope": "none"},
             output_mapping={"状态": "success", "编号": "rawMaterialId"})
    result = asyncio.run(executor._call_engine_mcp(de, {}))
    assert result["data"] == {"状态": False, "编号": "RM-1"}


def test_envelope为success_data_error但形状不符报错(monkeypatch):
    """配置声称对方包信封、实际没包 → 报配置错，不静默降级成空结果。"""
    async def fake_call(server_url, tool_name, arguments, headers=None):
        return {"rawMaterialId": "RM-1"}

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    de = _de(target={"server_url": "http://x/mcp", "tool_name": "t", "envelope": "success_data_error"})
    with pytest.raises(ValueError, match="target.envelope"):
        asyncio.run(executor._call_engine_mcp(de, {}))


def test_duplicate_binding_never_dispatches_first_engine(monkeypatch):
    data = {"behaviors": [{"name": "queryRawMaterial"}], "data_engines": [_de(), _de(name="second")]}
    monkeypatch.setattr(executor.data_store, "load_ontology_data_by_id", lambda _: (data, "s", "o"))
    monkeypatch.setattr(executor, "_mcp_call_tool", lambda *_a, **_kw: pytest.fail("unexpected dispatch"))
    with pytest.raises(ValueError, match="多个数据引擎"):
        asyncio.run(executor.execute_behavior("1", "queryRawMaterial", {}))


def test_whitespace_target_is_not_callable(monkeypatch):
    monkeypatch.setattr(executor, "_mcp_call_tool", lambda *_a, **_kw: pytest.fail("unexpected dispatch"))
    with pytest.raises(ValueError, match="server_url"):
        asyncio.run(executor._call_engine_mcp(_de(target={"server_url": " ", "tool_name": "tool"}), {}))


@pytest.mark.parametrize("scope", ["disable", ["disable"], ["team"]])
def test_behavior_scope_applies_to_engine_and_behavior_calls(monkeypatch, scope):
    data = {"behaviors": [{"name": "queryRawMaterial"}], "data_engines": [_de()],
            "securities": [{"action_name": "queryRawMaterial", "scope": scope}]}
    monkeypatch.setattr(executor.data_store, "load_ontology_data_by_id", lambda _: (data, "s", "o"))
    monkeypatch.setattr(executor, "_mcp_call_tool", lambda *_a, **_kw: pytest.fail("unexpected dispatch"))
    with pytest.raises(ValueError, match="权限范围"):
        asyncio.run(executor.execute_behavior("1", "queryRawMaterial", {}))
    with pytest.raises(ValueError, match="权限范围"):
        asyncio.run(executor.execute_engine("1", _de()["name"], {}))
