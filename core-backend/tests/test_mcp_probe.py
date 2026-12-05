"""设计期 MCP 探针契约测试（stdlib unittest，core 未接 pytest）。

覆盖两层语义（不依赖 FastAPI，连接层整体打桩、单测不出网）：
- 工具整形：title 优先、退回 ``inputSchema['x-title']``、schema 缺失兜底；
- 负载解析：JSON 文本 / 普通文本 / structuredContent 回退、工具级错误转 RuntimeError；
- 对外折叠：远端失败 → ``{success:false, error}``；缺参 → ``ProbeBadRequest``（路由转 400）。

    cd core-backend && python -m unittest tests.test_mcp_probe -v
"""

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services import mcp_probe  # noqa: E402


def _tool(**over):
    base = {"name": "query_raw_materials", "description": "查询原材料",
            "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}}}
    base.update(over)
    return SimpleNamespace(**base)


def _result(**over):
    base = {"content": [SimpleNamespace(text='{"rawMaterialId": "RM-1"}')], "isError": False,
            "structuredContent": None}
    base.update(over)
    return SimpleNamespace(**base)


async def _resolved(value):
    return value


def _patch_session(result):
    """把 _with_session 换成「不建连、直接跑回调」的版本（签名与实现一致：url, headers, fn, timeout_s）。"""
    async def fake(url, headers, fn, timeout_s=None):
        return await fn(SimpleNamespace(
            list_tools=lambda: _resolved(SimpleNamespace(tools=result)),
            call_tool=lambda name, args: _resolved(result),
        ))
    return patch.object(mcp_probe, "_with_session", fake)


class ShapeToolCase(unittest.TestCase):
    def test_title_preferred(self):
        self.assertEqual(mcp_probe.shape_tool(_tool(title="原材料查询"))["title"], "原材料查询")

    def test_title_falls_back_to_x_title(self):
        tool = _tool(inputSchema={"type": "object", "properties": {}, "x-title": "旧服务中文名"})
        self.assertEqual(mcp_probe.shape_tool(tool)["title"], "旧服务中文名")

    def test_missing_schema_defaults_to_empty_object(self):
        shaped = mcp_probe.shape_tool(_tool(inputSchema=None))
        self.assertEqual(shaped["inputSchema"], {"type": "object", "properties": {}})
        self.assertIsNone(shaped["outputSchema"])


class ListToolsCase(unittest.TestCase):
    def test_shapes_tools(self):
        with _patch_session([_tool(), _tool(name="create_purchase_record")]):
            tools = asyncio.run(mcp_probe.list_tools("http://biz:8004/mcp"))
        self.assertEqual([t["name"] for t in tools], ["query_raw_materials", "create_purchase_record"])
        self.assertEqual(tools[0]["description"], "查询原材料")


class CallToolCase(unittest.TestCase):
    def test_parses_json_text(self):
        with _patch_session(_result()):
            data = asyncio.run(mcp_probe.call_tool("http://biz:8004/mcp", "t", {}))
        self.assertEqual(data, {"rawMaterialId": "RM-1"})

    def test_keeps_plain_text(self):
        with _patch_session(_result(content=[SimpleNamespace(text="OK")])):
            data = asyncio.run(mcp_probe.call_tool("http://biz:8004/mcp", "t", {}))
        self.assertEqual(data, "OK")

    def test_falls_back_to_structured_content(self):
        payload = {"items": [1]}
        with _patch_session(_result(content=[], structuredContent=payload)):
            data = asyncio.run(mcp_probe.call_tool("http://biz:8004/mcp", "t", {}))
        self.assertEqual(data, payload)

    def test_tool_error_becomes_runtime_error(self):
        """工具级错误（isError）是业务失败，前缀「工具报错:」与旧接口一致，前端直接展示。"""
        with _patch_session(_result(isError=True, content=[SimpleNamespace(text="boom")])):
            with self.assertRaises(RuntimeError) as ctx:
                asyncio.run(mcp_probe.call_tool("http://biz:8004/mcp", "t", {}))
        self.assertIn("工具报错: boom", str(ctx.exception))


class HandleToolsCase(unittest.TestCase):
    def test_success(self):
        with _patch_session([_tool()]):
            body = asyncio.run(mcp_probe.handle_tools({"url": "http://biz:8004/mcp"}))
        self.assertTrue(body["success"])
        self.assertEqual(body["tools"][0]["name"], "query_raw_materials")

    def test_remote_failure_collapsed(self):
        """远端连不上是业务结果：HTTP 200 + success=false，前端据此提示，不当成接口坏。"""
        async def boom(url, headers=None, timeout_s=None):
            raise RuntimeError("连接超时")
        with patch.object(mcp_probe, "list_tools", boom):
            body = asyncio.run(mcp_probe.handle_tools({"url": "http://biz:8004/mcp"}))
        self.assertEqual(body, {"success": False, "error": "连接超时", "tools": []})

    def test_missing_url(self):
        with self.assertRaises(mcp_probe.ProbeBadRequest):
            asyncio.run(mcp_probe.handle_tools({"url": "  "}))


class HandleCallToolCase(unittest.TestCase):
    def test_success(self):
        with _patch_session(_result()):
            body = asyncio.run(mcp_probe.handle_call_tool(
                {"url": "http://biz:8004/mcp", "tool_name": "t"}))
        self.assertEqual(body, {"success": True, "data": {"rawMaterialId": "RM-1"}})

    def test_failure_collapsed(self):
        async def boom(url, tool_name, arguments=None, headers=None, timeout_s=None):
            raise RuntimeError("工具报错: 鉴权失败")
        with patch.object(mcp_probe, "call_tool", boom):
            body = asyncio.run(mcp_probe.handle_call_tool(
                {"url": "http://biz:8004/mcp", "tool_name": "t"}))
        self.assertEqual(body, {"success": False, "error": "工具报错: 鉴权失败"})

    def test_missing_tool_name(self):
        with self.assertRaises(mcp_probe.ProbeBadRequest):
            asyncio.run(mcp_probe.handle_call_tool({"url": "http://biz:8004/mcp"}))


if __name__ == "__main__":
    unittest.main()
