"""optonto-business-mcp — 业务集成面 MCP 服务（阶段二落地）。

定位：模拟业务系统（真实部署时对应客户自建的 MCP 服务）。非平台内置——
由人手工配进 Agent 的 mcp-config（与外部远程 MCP 同一入口）；启停与平台其他固定服务同权（页面可操作）。

职责：按 config/tools.yaml 声明把业务 REST 端点包装为 MCP 工具——
自描述 input/outputSchema（强制，缺一条即启动失败），不知本体/映射/Agent。
工具字段名一律业务系统原始命名；换名是 data-engine-mcp 映射层的职责。

信封语义（2026-12-04 统一，见 specs/2026-12-04-unified-envelope.md）：
出口一律包 {success, data, error}。config 里的 outputSchema 只描述 data（配置层），
协议层声明由本服务包一层（data_schema_to_output_schema）。失败三分：不可达/超时/HTTP>=500
抛错（MCP isError，可重试）；业务拒绝（REST 4xx 或 code != 0）回 success=false（不重试）。

修改 tools.yaml 后重启容器生效（重启方式与平台其他固定服务一致：在「MCP发布」页停止/启动）。

运行：python -m uvicorn server:starlette_app --host 0.0.0.0 --port 8004
"""

import json
import os
import re
import sys
import urllib.parse
from pathlib import Path

import httpx

for _p in (Path(__file__).resolve().parent.parent / "mcp-shared",):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from mcp.server import Server
from mcp.types import TextContent, Tool

from envelope import data_schema_to_output_schema, fail, ok
from mcp_app import build_mcp_app, tool_kwargs
from decls import load_tool_decls
from timeouts import MCP_CALL_TIMEOUT_S

BUSINESS_API_BASE = os.environ.get("BUSINESS_API_BASE", "http://optonto-business-backend:8080")
TOOLS_YAML = Path(__file__).resolve().parent / "config" / "tools.yaml"
# 工具即"一次 MCP 调用"：与平台其余 MCP 调用同口径 60s（mcp-shared/timeouts.py 唯一来源）
HTTP_TIMEOUT = MCP_CALL_TIMEOUT_S

server = Server("optonto-business-mcp")

TOOL_DECLS = load_tool_decls(TOOLS_YAML)

# path 中的 {pathParam} 占位（从工具入参取值替换，替换后该参数不再进 query/body）
_PATH_PARAM_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


async def _list_tools() -> list[Tool]:
    return [
        Tool(name=t["name"], description=t["description"],
             # 配置层只写 data，协议层包一层信封（线上真实形状）
             outputSchema=data_schema_to_output_schema(t["outputSchema"]),
             # 中文名走协议标准 Tool.title（老 SDK 自动退化为只有 x-title 投影）
             **tool_kwargs(t["inputSchema"], title=t.get("title")))
        for t in TOOL_DECLS.values()
    ]


@server.list_tools()
async def handle_list_tools() -> list[Tool]:
    return await _list_tools()


@server.call_tool()
async def handle_call_tool(name: str, arguments: dict) -> list[TextContent]:
    decl = TOOL_DECLS.get(name)
    if decl is None:
        raise ValueError(f"未知工具: {name}")
    ep = decl["endpoint"]
    args = dict(arguments or {})

    # path 占位替换（值 URL 转义；缺参数=调用方错误）
    path = ep["path"]
    for pm in _PATH_PARAM_RE.findall(path):
        if pm not in args:
            raise ValueError(f"缺少路径参数: {pm}")
        path = path.replace("{" + pm + "}", urllib.parse.quote(str(args.pop(pm)), safe=""))

    method = ep["method"].upper()
    url = BUSINESS_API_BASE + path
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            if method == "GET":
                resp = await client.get(url, params={k: v for k, v in args.items() if v is not None})
            else:
                resp = await client.request(method, url, json=args)
    except httpx.TimeoutException:
        raise RuntimeError(f"业务系统调用超时（{HTTP_TIMEOUT}s）: {method} {path}")
    except httpx.RequestError as e:
        raise RuntimeError(f"业务系统不可达: {e}")

    if resp.status_code >= 400:
        message = _api_error_message(resp)
        if resp.status_code >= 500:
            raise RuntimeError(message)  # 系统故障：可重试
        # 4xx = 业务系统明确拒绝（参数/状态不合法），重试无效 → 业务失败通道
        return _respond(fail(resp.status_code, message))
    try:
        body = resp.json()
    except ValueError:
        raise RuntimeError(f"业务系统返回非 JSON: {resp.text[:300]}")
    if isinstance(body, dict) and "code" in body:
        if body["code"] != 0:
            return _respond(fail(body["code"], body.get("message") or "业务系统拒绝"))
        body = body.get("data")
    # data 恒为对象：非对象负载（查询类数组）包进 {"result": [...]}。
    # 递归剔除 null：可选字段缺省=不存在（同 Jackson NON_NULL 语义），Agent/映射不必面对垃圾空值。
    payload = _strip_nulls(body)
    if not isinstance(payload, dict):
        payload = {"result": payload}
    return _respond(ok(payload))


def _api_error_message(resp) -> str:
    """业务系统统一错误体 ApiResponse{code,message}：优先取 message，取不到退回原文。"""
    try:
        err = resp.json()
    except ValueError:
        err = None
    if isinstance(err, dict) and err.get("message"):
        return f"业务系统拒绝: {err['message']}"
    return f"业务系统返回 HTTP {resp.status_code}: {resp.text[:300]}"


def _respond(payload: dict):
    """同一份负载走文本与 structuredContent 两个通道（无双口径）。"""
    return [TextContent(type="text", text=json.dumps(payload, ensure_ascii=False, default=str))], payload


def _strip_nulls(v):
    if isinstance(v, dict):
        return {k: _strip_nulls(x) for k, x in v.items() if x is not None}
    if isinstance(v, list):
        return [_strip_nulls(x) for x in v]
    return v


starlette_app = build_mcp_app(server, _list_tools, "optonto-business-mcp")
