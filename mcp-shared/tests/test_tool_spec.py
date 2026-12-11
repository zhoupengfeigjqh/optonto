"""工具事实（mcp-shared/tool_spec.py）的单一 test surface。

运行：cd mcp-shared && python -m pytest tests/test_tool_spec.py -q

覆盖：源数据 → 发布快照 → 协议投影的一条链，以及约束冲突不再被丢弃、就绪判据仍同源。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tool_contract import (  # noqa: E402
    CATEGORY_BEHAVIOR, CATEGORY_FUNCTION, CATEGORY_KEY, SCOPE_KEY, TITLE_KEY,
    with_category,
)
from tool_spec import ToolSpec  # noqa: E402


NOTE = "。返回为统一信封 {\"success\": bool, \"data\": 业务数据, \"error\": 业务失败信息}"


def _item():
    return {
        "name": "CreateOrder",
        "title": "创建订单",
        "description": "创建一笔订单",
        "params": {
            "orderId": {"type": "string", "title": "订单编号", "required": True},
            "tagList": {"type": "array", "title": "标签列表", "items": {
                "type": "string", "title": "标签"}},
        },
    }


def _spec(item=None, *, category=CATEGORY_FUNCTION):
    return ToolSpec.from_item(
        item or _item(), ontology_name="订单本体", category=category, note=NOTE,
        scope={"ontology_id": "1", "scenario_id": None, "scenario_name": "采购",
               "ontology_name": "订单本体"},
        concepts=[{"name": "Order", "attributes": [
            {"name": "orderId", "type": "string",
             "constraint": {"enum": ["A-001"], "required": True}},
        ]}],
    )


def test_源数据到发布快照字段完整且不变形():
    spec = _spec()
    snapshot = spec.to_snapshot()
    assert list(snapshot) == ["name", "title", "category", "ontologyScope",
                              "description", "inputSchema"]
    assert snapshot["name"] == "CreateOrder"
    assert snapshot["title"] == "创建订单"
    assert snapshot["category"] == CATEGORY_FUNCTION
    assert snapshot["description"] == f"创建订单：创建一笔订单（本体「订单本体」）{NOTE}"
    assert snapshot["ontologyScope"] == {
        "ontology_id": "1", "scenario_name": "采购", "ontology_name": "订单本体",
    }
    schema = snapshot["inputSchema"]
    assert schema["type"] == "object"
    assert schema["required"] == ["ontology_id", "orderId"]
    assert schema["properties"]["ontology_id"]["title"] == "本体ID"
    assert schema["properties"]["orderId"]["enum"] == ["A-001"]
    assert schema["properties"]["tagList"]["items"]["title"] == "标签"
    for key in (CATEGORY_KEY, SCOPE_KEY, TITLE_KEY, "outputSchema"):
        assert key not in schema


def test_工具事实到协议投影与既有断言一致():
    spec = _spec()
    kw = spec.to_tool_kwargs()
    assert kw["title"] == "创建订单"
    schema = kw["inputSchema"]
    assert schema[TITLE_KEY] == "创建订单"
    assert schema[CATEGORY_KEY] == CATEGORY_FUNCTION
    assert schema[SCOPE_KEY] == spec.ontology_scope
    assert schema["properties"]["ontology_id"]  # 投影不吞参数面
    assert schema == {
        **spec.to_snapshot()["inputSchema"],
        TITLE_KEY: "创建订单", CATEGORY_KEY: CATEGORY_FUNCTION,
        SCOPE_KEY: spec.ontology_scope,
    }
    assert "title" not in ToolSpec.project_kwargs(
        schema, title="  ", supports_title=False,
    )
    assert TITLE_KEY not in ToolSpec.project_kwargs(
        {**schema, TITLE_KEY: "旧值"}, title="  ",
    )["inputSchema"]


def test_老SDK只丢协议标题而内部投影保留():
    kw = _spec().to_tool_kwargs(supports_title=False)
    assert "title" not in kw
    assert kw["inputSchema"][TITLE_KEY] == "创建订单"


def test_约束冲突作为一等字段返回且不改变快照形状():
    item = _item()
    concepts = [
        {"name": "A", "attributes": [{"name": "orderId", "type": "string",
                                      "constraint": {"enum": ["A-001"]}}]},
        {"name": "B", "attributes": [{"name": "orderId", "type": "string",
                                      "constraint": {"enum": ["B-001"]}}]},
    ]
    spec = ToolSpec.from_item(
        item, ontology_name="订单本体", category=CATEGORY_FUNCTION, note=NOTE,
        scope={"ontology_id": "1"}, concepts=concepts,
    )
    assert len(spec.conflicts) == 1
    assert "orderId" in spec.conflicts[0]
    assert "conflicts" not in spec.to_snapshot()
    assert spec.to_snapshot()["inputSchema"]["properties"]["orderId"]["enum"] == ["A-001"]


def test_就绪名单与底层判据同源且仅行为类受闸():
    data = {"data_engines": [
        {"behavior_name": "CreateOrder",
         "target": {"server_url": "http://engine:8000", "tool_name": "create"}},
        {"behavior_name": "CancelOrder", "target": {"tool_name": "cancel"}},
    ]}
    assert ToolSpec.ready_names(data, CATEGORY_BEHAVIOR) == {"CreateOrder"}
    assert ToolSpec.ready_names(data, CATEGORY_FUNCTION) is None


def test_底层导出保持兼容():
    assert with_category({"type": "object"}, CATEGORY_FUNCTION)[CATEGORY_KEY] == CATEGORY_FUNCTION
    assert isinstance(_spec(), ToolSpec)
