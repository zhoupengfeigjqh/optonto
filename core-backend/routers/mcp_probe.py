"""MCP 探针 API —— 接口映射「目标接口设置」的两条只读探询。

契约与迁移前逐字一致（``success`` / ``tools`` / ``data`` / ``error`` 字段），前端只换调用地址：
- ``POST /api/mcp-probe/tools``     ``{url, headers?}`` → ``{success, tools[]}``
- ``POST /api/mcp-probe/call-tool`` ``{url, tool_name, arguments?, headers?}`` → ``{success, data|error}``

本模块只做 HTTP 映射：业务语义在 ``services.mcp_probe``（缺参抛 ``ProbeBadRequest`` → 400，
远端失败折叠进响应体），这样单测不需要起 FastAPI。
"""

from fastapi import APIRouter, HTTPException

from services import mcp_probe

router = APIRouter(prefix="/api/mcp-probe", tags=["MCP探针"])


@router.post("/tools")
async def probe_tools(body: dict):
    """只读列出该服务下的工具（不读平台配置、不写任何状态）。"""
    try:
        return await mcp_probe.handle_tools(body)
    except mcp_probe.ProbeBadRequest as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/call-tool")
async def probe_call_tool(body: dict):
    """真实调用一次工具（写操作由用户显式触发，平台不代劳）。"""
    try:
        return await mcp_probe.handle_call_tool(body)
    except mcp_probe.ProbeBadRequest as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
