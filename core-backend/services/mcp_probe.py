"""MCP 探针：一次性的临时连接，只做「列出工具」与「试调一次」，不读写任何平台配置。

为什么在设计面（core）而不是运行面：接口映射的「目标接口设置」需要在选工具时拿到该服务的
工具清单与 schema、在工具没有 outputSchema 时真实调一次反推输出结构。这些动作随平台内智能体
一并下线（2026-12-04 用户决策：平台只做本体建模 + MCP/技能供给），但语义上它们是**设计期
只读探询**，与智能体无关，故迁入 core。

传输：``/mcp`` 走 Streamable HTTP；URL 以 ``/sse`` 结尾回退 SSE —— 存量第三方快照（历史映射的
target）仍是 SSE 端点。每次探询建连即关、不缓存会话：anyio 的 cancel scope 不能跨 task 关闭，
缓存会话在并发下会炸（与 ``data-engine-executor/executor.py`` 同一结论）。

超时取 ``mcp-shared/timeouts.py`` 唯一来源，不另写常量。
"""

import asyncio
import json

from services.mcp_contract_bridge import MCP_CALL_TIMEOUT_S, envelope_data_schema


def _connect(url: str, headers: dict | None):
    """按端点形态选传输：``/sse`` → SSE，其余 → Streamable HTTP。"""
    if url.rstrip("/").endswith("/sse"):
        from mcp.client.sse import sse_client
        return sse_client(url, headers=headers or None)
    from mcp.client.streamable_http import streamablehttp_client
    return streamablehttp_client(url, headers=headers or None, timeout=MCP_CALL_TIMEOUT_S)


async def _with_session(url: str, headers: dict | None, fn):
    """建连 → initialize → 执行 → 关连接（异常原样上抛，由调用方决定对外文案）。"""
    from mcp import ClientSession

    async with _connect(url, headers) as streams:
        async with ClientSession(streams[0], streams[1]) as session:
            await session.initialize()
            return await fn(session)


def _text_content(result) -> str:
    return "".join(getattr(c, "text", "") or "" for c in (getattr(result, "content", None) or []))


def shape_tool(tool) -> dict:
    """工具整形：中文名权威源是协议 Tool.title，老 SDK 只投影了 ``inputSchema['x-title']``。"""
    schema = getattr(tool, "inputSchema", None) or {}
    title = getattr(tool, "title", None) or (schema.get("x-title") if isinstance(schema, dict) else None)
    output_schema = getattr(tool, "outputSchema", None)
    return {
        "name": getattr(tool, "name", ""),
        "title": title,
        "description": getattr(tool, "description", "") or "",
        "inputSchema": schema or {"type": "object", "properties": {}},
        "outputSchema": output_schema,
        # 配置层口径：剥掉 {success,data,error} 后的 data 结构（第三方未包信封时就是 outputSchema 本身）
        "dataSchema": envelope_data_schema(output_schema) or output_schema,
    }


async def list_tools(url: str, headers: dict | None = None) -> list[dict]:
    """只读列出工具（含 inputSchema/outputSchema）。失败抛异常，不吞。"""

    async def _do(session):
        result = await asyncio.wait_for(session.list_tools(), timeout=MCP_CALL_TIMEOUT_S)
        return [shape_tool(t) for t in (getattr(result, "tools", None) or [])]

    return await _with_session(url, headers, _do)


async def call_tool(url: str, tool_name: str, arguments: dict | None = None,
                    headers: dict | None = None):
    """真实调用一次工具并返回解析后的负载（文本通道优先，无文本退 structuredContent）。

    工具级错误（isError）转 RuntimeError——与旧实现同文案前缀「工具报错:」，前端直接展示。
    传输层失败同样上抛：不自动重试，避免写操作重发。
    """

    async def _do(session):
        return await asyncio.wait_for(
            session.call_tool(tool_name, arguments or {}), timeout=MCP_CALL_TIMEOUT_S)

    result = await _with_session(url, headers, _do)
    if getattr(result, "isError", False):
        detail = _text_content(result)[:300]
        raise RuntimeError(f"工具报错: {detail or '未知错误'}")

    text = _text_content(result)
    if not text:
        structured = getattr(result, "structuredContent", None)
        return structured if structured is not None else text
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return text


# ─── 对外语义层（路由薄壳只做 HTTP 映射，逻辑留在这里以便脱离 FastAPI 测试）──────

class ProbeBadRequest(ValueError):
    """请求体缺字段：由路由转 400；其余失败一律折叠成 ``success: false``。"""


def _require_text(body: dict, message: str, *keys: str) -> list[str]:
    values = []
    for key in keys:
        value = body.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ProbeBadRequest(message)
        values.append(value.strip())
    return values


async def handle_tools(body: dict) -> dict:
    """``{url, headers?}`` → ``{success, tools[]}``；远端失败是业务结果，不抛。"""
    url, = _require_text(body, "缺少 MCP 服务 URL", "url")
    try:
        return {"success": True, "tools": await list_tools(url, body.get("headers"))}
    except Exception as e:  # noqa: BLE001 - 远端任何失败都折叠为业务错误，原样带出消息
        return {"success": False, "error": str(e) or "连接失败", "tools": []}


async def handle_call_tool(body: dict) -> dict:
    """``{url, tool_name, arguments?, headers?}`` → ``{success, data|error}``。"""
    url, tool_name = _require_text(body, "缺少 MCP 服务 URL 或工具名", "url", "tool_name")
    try:
        data = await call_tool(url, tool_name, body.get("arguments") or {}, body.get("headers"))
        return {"success": True, "data": data}
    except Exception as e:  # noqa: BLE001
        return {"success": False, "error": str(e) or "调用失败"}
