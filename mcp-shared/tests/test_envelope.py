"""统一返回信封单测（mcp-shared/envelope.py）。

运行：cd mcp-shared && python -m pytest tests -q
口径见 specs/2026-12-04-unified-envelope.md。
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from envelope import (  # noqa: E402
    ALWAYS, AUTO, NEVER, as_envelope, data_schema_to_output_schema,
    envelope_data_schema, fail, is_envelope, json_safe, ok,
)

DATA_SCHEMA = {
    "type": "object",
    "properties": {"purchaseOrderId": {"type": "string", "title": "采购单号"}},
}


def test_json_safe_把_datetime_与_decimal_落成字符串():
    """SQL 结果里的 datetime 直传 structuredContent 会撞 outputSchema（type: string）。"""
    from datetime import date, datetime
    from decimal import Decimal

    payload = ok({"result": [{
        "purchase_time": datetime(2026, 9, 28, 19, 18, 54),
        "arrival_date": date(2026, 9, 28),
        "amount": Decimal("12.50"),
    }]})
    row = json_safe(payload)["data"]["result"][0]
    assert row["purchase_time"] == "2026-09-28 19:18:54"
    assert row["arrival_date"] == "2026-09-28"
    assert row["amount"] == "12.50"


def test_json_safe_不改动已是_json_安全的负载():
    payload = ok({"result": [{"n": 1, "flag": True, "none": None, "rate": 1.5, "s": "x"}], "total": 1})
    assert json_safe(payload) == payload


def test_ok_信封三键齐全():
    assert ok({"a": 1}) == {"success": True, "data": {"a": 1}, "error": None}


def test_fail_错误码转字符串():
    assert fail(1001, "库存不足") == {
        "success": False, "data": None,
        "error": {"code": "1001", "message": "库存不足"},
    }


def test_识别只认布尔success():
    assert is_envelope({"success": True, "data": {}})
    assert not is_envelope({"success": "true", "data": {}}), "字符串 success 不算信封"
    assert not is_envelope({"success": True}), "缺 data 不算信封"
    assert not is_envelope([{"success": True, "data": {}}])


@pytest.mark.parametrize("payload", [
    {"purchaseOrderId": "PO-1"},
    {"result": [{"orderId": "SO-1"}]},
])
def test_auto_无信封整包作data(payload):
    assert as_envelope(payload) == {"success": True, "data": payload, "error": None}


def test_auto_有信封按信封解():
    payload = {"success": False, "data": None, "error": {"code": "E1", "message": "拒绝"}}
    assert as_envelope(payload) == payload


def test_none_强制整包当data_即便长得像信封():
    payload = {"success": False, "msg": "任务完成"}
    assert as_envelope(payload, NEVER) == {"success": True, "data": payload, "error": None}


def test_always_形状不符即报错():
    with pytest.raises(ValueError, match="target.envelope"):
        as_envelope({"purchaseOrderId": "PO-1"}, ALWAYS)


def test_always_形状相符原样通过():
    payload = {"success": True, "data": {"x": 1}, "error": None}
    assert as_envelope(payload, ALWAYS) == payload


def test_未知口径报错():
    with pytest.raises(ValueError, match="未知信封口径"):
        as_envelope({}, "wrapped")


def test_data_schema_包成协议outputSchema():
    out = data_schema_to_output_schema(DATA_SCHEMA)
    assert out["required"] == ["success", "data", "error"]
    assert out["properties"]["data"] == {**DATA_SCHEMA, "type": ["object", "null"]}
    assert out["properties"]["error"] == {"type": ["object", "null"]}, "失败时 error 可能是 null"


def test_失败信封通过协议schema校验():
    """业务失败 data 为 null：协议声明不放开 null 会被客户端判成输出非法。"""
    from jsonschema import validate  # mcp SDK 依赖，宿主机可用
    schema = data_schema_to_output_schema(DATA_SCHEMA)
    validate(instance={"success": False, "data": None,
                       "error": {"code": "1001", "message": "库存不足"}}, schema=schema)


def test_协议outputSchema剥回data结构():
    out = data_schema_to_output_schema(DATA_SCHEMA)
    assert envelope_data_schema(out) == DATA_SCHEMA


def test_未包装的schema剥不出data():
    assert envelope_data_schema(DATA_SCHEMA) is None, "第三方裸 schema 交回调用方兜底"
    assert envelope_data_schema(None) is None


def test_tool_payload_retains_transaction_failure_fields():
    from types import SimpleNamespace
    from envelope import tool_payload
    import json

    failure = {"success": False, "data": None,
               "error": {"step": 2, "reason": "conflict", "retryable": False, "rolled_back": True}}
    for text in ("  ", json.dumps(failure)):
        result = SimpleNamespace(content=[SimpleNamespace(text=text)], structuredContent=failure)
        assert tool_payload(result) == failure
