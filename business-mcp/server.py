"""optonto-business-mcp — 业务集成面 MCP 服务（数据库型业务系统适配器）。

定位（013）：把**数据库接口声明**包装成 MCP 工具——声明由 core 生成并落盘
``BUSINESS_CONFIG_DIR/business_interfaces/interfaces.yaml``，本服务只读、只执行，不知本体/映射/Agent。
存量 REST 分支（``config/tools.yaml``）已于 T068 下线：本服务只认 ``sql`` 声明。

信封语义（specs/2026-12-04-unified-envelope.md）：出口一律包 ``{success, data, error}``；
声明里的 ``outputSchema`` 只描述 ``data``，协议层声明由本服务包一层（``data_schema_to_output_schema``）。
失败三分（spec FR-017）：不可达/超时 → 抛错（MCP ``isError``，可重试）；
业务拒绝（唯一键冲突、参数缺失） → ``success=false``；成功 → ``data.result`` / ``data.affected_rows``。

配置变更后需重启容器生效（core 在生成/删除接口后自动重启并轮询 ``/health``）。
运行：python -m uvicorn server:starlette_app --host 0.0.0.0 --port 8004
"""

import asyncio
import json
import os
import sys
from pathlib import Path

for _p in (Path(__file__).resolve().parent.parent / "mcp-shared",):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from mcp.server import Server
from mcp.types import TextContent, Tool

from envelope import data_schema_to_output_schema, json_safe
from mcp_app import build_mcp_app, tool_kwargs
from decls import load_interface_decls
from timeouts import MCP_CALL_TIMEOUT_S

import sql_exec
import tx_exec

# 接口清单目录：compose 挂载 ./.data 只读进来（plan D2）
CONFIG_DIR = Path(os.environ.get("BUSINESS_CONFIG_DIR") or Path(__file__).resolve().parent)
INTERFACES_FILE = CONFIG_DIR / "business_interfaces" / "interfaces.yaml"
SQL_TIMEOUT = MCP_CALL_TIMEOUT_S

server = Server("optonto-business-mcp")

# 唯一来源：core 生成的接口声明（REST 分支与 tools.yaml 已下线）
TOOL_DECLS = load_interface_decls(INTERFACES_FILE)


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
    return await _call_sql(decl, dict(arguments or {}))


def _executor_of(decl: dict):
    """按 ``sql.mode`` 选执行器：事务接口走 ``tx_exec``，其余仍是 ``sql_exec``（行为不变）。"""
    mode = str((decl.get("sql") or {}).get("mode") or "table").strip().lower()
    return tx_exec.execute if mode == "script" else sql_exec.execute


async def _call_sql(decl: dict, args: dict):
    """执行数据库接口：整段（含回读/多步事务）在线程池里跑，外层 60s 兜底（spec FR-028）。"""
    executor = _executor_of(decl)
    deadline = tx_exec.TransactionDeadline(SQL_TIMEOUT) if executor is tx_exec.execute else None
    options = {"deadline": deadline} if deadline else {}
    try:
        payload = await asyncio.wait_for(
            asyncio.to_thread(executor, decl, args, CONFIG_DIR, **options),
            timeout=SQL_TIMEOUT,
        )
    except asyncio.CancelledError:
        if deadline:
            deadline.cancel()
        raise
    except asyncio.TimeoutError:
        if deadline and deadline.cancel():
            raise RuntimeError(f"事务提交超时，结果不确定，请核对数据后再操作：{decl.get('name')}") from None
        if deadline:
            raise RuntimeError(f"事务执行超时（{SQL_TIMEOUT}s），已取消提交：{decl.get('name')}") from None
        raise RuntimeError(f"业务查询超时（{SQL_TIMEOUT}s）: {decl.get('name')}") from None
    return _respond(payload)


def _respond(payload: dict):
    """同一份负载走文本与 structuredContent 两个通道（无双口径）。

    structuredContent 必须是 JSON 安全值：``datetime`` / ``Decimal`` 原样交给 SDK，会撞
    工具 ``outputSchema``（声明 string）的输出校验。两个通道都从同一次规范化结果派生。
    """
    structured = json_safe(payload)
    return [TextContent(type="text", text=json.dumps(structured, ensure_ascii=False))], structured


starlette_app = build_mcp_app(server, _list_tools, "optonto-business-mcp")
