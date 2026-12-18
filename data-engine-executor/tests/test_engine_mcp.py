# -*- coding: utf-8 -*-
"""MCP 分发器单测（_call_engine_mcp）——引擎唯一形态=MCP，engine_type 已删出 schema。

mcp 客户端连接（_mcp_call_tool）整体打桩——单测只锁定分发器的本责：
target 校验、输入输出双向白名单、错误穿透、
target.headers 鉴权头透传、已删除类型（SQL/HTTP）显式标注的报错兜底。
"""
import asyncio
import logging
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(_REPO_ROOT / "mcp-shared"))
sys.path.insert(0, str(_REPO_ROOT / "data-engine-executor"))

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
    assert captured["arguments"] == {"rawMaterialName": "高强度钢板"}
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


def test_location路径直接读本体跳过id全库扫描(monkeypatch):
    """入口已校验归属位置时不再全库扫描 id → 名称；直接按位置读本体。"""
    data = {
        "behaviors": [{"name": "queryRawMaterial", "params": {}}],
        "data_engines": [_de()],
    }
    monkeypatch.setattr(executor.data_store, "load_ontology_data_by_id",
                        lambda *_: pytest.fail("不应触发 id 全库扫描"))
    monkeypatch.setattr(executor.data_store, "load_ontology_data", lambda sc, on: data)

    async def fake_call(server_url, tool_name, arguments, headers=None):
        return {}

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    result = asyncio.run(executor.execute_behavior(
        "1", "queryRawMaterial", {}, location=("生产调度", "原材料采购和库存")))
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
        assert asyncio.run(executor._call_engine_mcp(_de(output_mapping={}), {}))["data"] == {}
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
    with pytest.raises(ValueError, match="多个数据引擎"):
        asyncio.run(executor.execute_engine("1", "second", {}))


@pytest.mark.parametrize("entry", [executor.execute_behavior, executor.execute_engine])
def test_both_entries_enforce_contract_and_mapping(monkeypatch, entry):
    engine = _de(input_mapping={}, output_mapping={})
    behavior = {"name": engine["behavior_name"], "params": {}, "response": {}}
    data = {"behaviors": [behavior], "data_engines": [engine]}
    monkeypatch.setattr(executor.data_store, "load_ontology_data_by_id", lambda _: (data, "s", "o"))
    calls = []

    async def fake_call(server_url, tool_name, arguments, headers=None):
        calls.append(arguments)
        return {"rows": [{"count": 0, "extra": 123, "private": True}]}

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    name = engine["behavior_name"] if entry == executor.execute_behavior else engine["name"]

    def call(params):
        return asyncio.run(entry("1", name, params))["data"]

    assert call({}) == {}
    assert call({"ignored": 1}) == {}
    assert calls == [{}, {}]
    spec = {"type": "array", "items": {"type": "object", "properties": {
        "qty": {"type": "integer", "required": True}, "note": {"type": "string"},
    }}}
    behavior["params"] = {"lines": {**spec, "required": True}, "active": {"type": "boolean"}}
    behavior["response"] = {"result": spec}
    params = {"lines": [{"qty": 0, "note": "not mapped", "hidden": 3}], "active": False, "extra": 42}
    with pytest.raises(ValueError, match="lines"):
        call(params)
    engine["input_mapping"] = {"lines[*].qty": "items[*].count", "lines[*].hidden": "items[*].private",
                               "active": "enabled", "extra": "other"}
    engine["output_mapping"] = {"result[*].qty": "rows[*].count", "result[*].hidden": "rows[*].private"}
    with pytest.raises(ValueError, match="qty"):
        call({"lines": [{}]})
    with pytest.raises(ValueError, match="type"):
        call({"lines": [{"qty": "bad"}]})
    assert len(calls) == 2
    # 返回只按 output_mapping 白名单换名/丢弃未映射字段：映射了但行为 response 没声明的 hidden 也保留
    assert call(params) == {"result": [{"qty": 0, "hidden": True}]}
    assert calls[-1] == {"items": [{"count": 0}], "enabled": False}
    # 不按行为 response 契约校验/裁剪：类型不符（期望 integer 实际 bool）不报错
    engine["output_mapping"] = {"result[*].qty": "rows[*].private"}
    assert call(params) == {"result": [{"qty": True}]}


# ─── P0 性能路径：校验器缓存 + 映射补齐复用（语义必须不变）──────────────────────

def test_契约校验器按schema内容复用且随内容换键():
    """同一 schema 复用同一校验器实例；schema 内容变化必须换键（本体热更新安全）。"""
    import json as _json
    schema_a = {"type": "object", "properties": {"a": {"type": "string"}}}
    schema_b = {"type": "object", "properties": {"a": {"type": "integer"}}}
    ka = _json.dumps(schema_a, sort_keys=True, default=str)
    kb = _json.dumps(schema_b, sort_keys=True, default=str)
    va = executor._validator_for(ka)
    assert executor._validator_for(ka) is va
    assert executor._validator_for(kb) is not va
    executor._check_contract({"a": "x"}, schema_a, "输入")
    with pytest.raises(ValueError, match="不符合契约"):
        executor._check_contract({"a": 1}, schema_a, "输入")
    with pytest.raises(ValueError, match="不符合契约"):
        executor._check_contract({"a": "x"}, schema_b, "输入")


def test_已补齐输入映射与默认路径等价(monkeypatch):
    """_call_engine_mcp 收到 completed_input_mapping 时，下发参数与默认补齐路径一致。"""
    captured = []

    async def fake_call(server_url, tool_name, arguments, headers=None):
        captured.append(arguments)
        return {}

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)
    de = _de(input_mapping={"data[*].lines[*].prod": "result[*].items[*].prod_name"})
    params = {"data": [{"lines": [{"prod": "P1"}]}]}
    asyncio.run(executor._call_engine_mcp(de, dict(params)))
    asyncio.run(executor._call_engine_mcp(
        de, dict(params),
        completed_input_mapping=executor._complete_mapping(de["input_mapping"])))
    assert captured[0] == captured[1] == {"result": [{"items": [{"prod_name": "P1"}]}]}


def test_whitespace_target_is_not_callable(monkeypatch):
    monkeypatch.setattr(executor, "_mcp_call_tool", lambda *_a, **_kw: pytest.fail("unexpected dispatch"))
    with pytest.raises(ValueError, match="server_url"):
        asyncio.run(executor._call_engine_mcp(_de(target={"server_url": " ", "tool_name": "tool"}), {}))


def test_blank_optional_params_skip_contract_check(monkeypatch):
    """非必填留空（空串/空对象）不触发 enum/pattern，也不下发下游；必填空串仍拦。"""
    engine = _de(
        name="查询设备", behavior_name="QueryDevice",
        input_mapping={"deviceId": "device_id", "deviceType": "device_type",
                       "status": "status", "filters": "filters"},
        output_mapping={},
    )
    behavior = {
        "name": "QueryDevice",
        "related_concept": "Device",
        "params": {
            "deviceId": {"type": "string", "required": False},
            "deviceType": {"type": "string", "required": False},
            "status": {"type": "string", "required": False},
            "filters": {"type": "object", "required": False,
                        "properties": {"keyword": {"type": "string"}}},
        },
        "response": {},
    }
    concepts = [{
        "name": "Device",
        "attributes": [
            {"name": "deviceId", "constraint": {"pattern": "^[A-Za-z0-9-]{1,32}$"}},
            {"name": "deviceType", "constraint": {"enum": ["堆垛机", "输送机"]}},
            {"name": "status", "constraint": {"enum": ["停机", "运行", "维护"]}},
        ],
    }]
    data = {"behaviors": [behavior], "concepts": concepts, "data_engines": [engine]}
    monkeypatch.setattr(executor.data_store, "load_ontology_data_by_id", lambda _: (data, "s", "o"))
    calls = []

    async def fake_call(server_url, tool_name, arguments, headers=None):
        calls.append(arguments)
        return {}

    monkeypatch.setattr(executor, "_mcp_call_tool", fake_call)

    # 全部留空：不触发 enum/pattern，空字段不下发下游
    asyncio.run(executor.execute_behavior("1", "QueryDevice", {
        "deviceId": "", "deviceType": "", "status": "", "filters": {}}))
    assert calls[-1] == {}

    # 已填写的合法值照常校验并下发；留空的字段不下发
    asyncio.run(executor.execute_behavior("1", "QueryDevice", {
        "deviceId": "DEV-001", "deviceType": "堆垛机", "status": ""}))
    assert calls[-1] == {"device_id": "DEV-001", "device_type": "堆垛机"}

    # 非法值仍拦
    with pytest.raises(ValueError, match="pattern"):
        asyncio.run(executor.execute_behavior("1", "QueryDevice", {"deviceId": "DEV_001"}))
    with pytest.raises(ValueError, match="enum"):
        asyncio.run(executor.execute_behavior("1", "QueryDevice", {"deviceType": "堆垛机 "}))

    # 必填字段为空串仍拦（minLength）
    behavior["params"]["deviceId"]["required"] = True
    with pytest.raises(ValueError, match="不符合契约"):
        asyncio.run(executor.execute_behavior("1", "QueryDevice", {"deviceId": ""}))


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
