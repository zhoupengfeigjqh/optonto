"""optonto-data-engine-executor — 数据引擎执行服务（行为/引擎执行的**唯一实现**，零工具）。

职责：把「本体行为」翻译成对外部业务系统的调用——

- **执行链**：行为名 → 反查**就绪**数据引擎（契约 ⑥）→ 映射翻译入参 → 调下游 MCP
  （``target.server_url`` + ``target.tool_name``）→ 解目标信封 → 映射翻译 data → 包统一信封
  （``{success, data, error}``，与本体函数同形；见 specs/2026-12-04-unified-envelope.md）；
- **执行端点**：``/call-behavior``（按行为名执行）、``/call-engine``（按引擎名直调）。
  路径常量与另两个执行底座同源：``mcp-shared/executor_paths.py``。

**工具面已下线**（2026-10-19 方案 B，用户拍板）：本服务是**零工具执行底座**
（``transport=none``，不挂 ``/mcp``、``/sse``，外部误连直接 404）。对 Agent 提供
"可执行行为"的唯一出口是自建发布（``mcp-publish`` 动态容器：按本体切片、带令牌、
发布即授权）；本服务只作为它的下游执行面，以及 core 设计器测试的转发目标。

这样两类执行底座口径一致（本体函数执行 8006 / 数据引擎执行 8005 都是零工具），
且"谁能调用哪些行为"完全由发布配置决定，不再存在第二套全量工具面。

直读 .data（data_store），运行期零回调 core-backend。
core-backend 的 ``/behaviors/{name}/call`` 与 ``/data-engines/{name}/call`` 转发到本服务
（设计器测试与 Agent 走同一路径，消灭双执行路径）。

运行：python -m uvicorn server:starlette_app --host 0.0.0.0 --port 8005
"""

import asyncio
import logging
import sys
from pathlib import Path

# 本地直跑兜底：Docker 镜像内 mcp-shared 的模块已在 /app 顶层可直接 import
for _p in (Path(__file__).resolve().parent.parent / "mcp-shared",):
    if _p.exists() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from executor_paths import CALL_BEHAVIOR, CALL_ENGINE
from mcp_app import TRANSPORT_NONE, build_mcp_app
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from tool_contract import (
    owner_label, require_ontology_id, require_ontology_match, require_scope_match,
)

import behavior_index
import executor

logger = logging.getLogger(__name__)


async def _preheat() -> None:
    """启动时预热行为索引：把首个真实请求的冷加载挪到启动阶段。

    预热失败不阻断启动（如 .data 尚未挂载），仍保留首次调用时的按指纹重建；
    仅记录告警，运行语义不变。
    """
    try:
        await asyncio.to_thread(behavior_index.load_behavior_index)
    except Exception:
        logger.warning("行为索引预热失败，将在首次调用时重试", exc_info=True)


async def _list_tools() -> list:
    """零工具：本服务不通过 MCP 协议暴露任何工具（``/tools`` 恒为空，仅作自检）。"""
    return []


# ─── 执行入口（REST；自建发布与 core 设计器测试共用同一实现）───────────────────
# 成功一律原样返回信封：失败已由信封 ``success/error`` 表达，不再造第二套 HTTP 错误码。


async def _handle_call_behavior(request: Request) -> JSONResponse:
    """POST /call-behavior {ontology_id, scope, behavior_name, params}（ontology_id 必填）。

    ``ontology_id`` 由调用方（LLM）填写；``scope`` 是自建发布时固化的本体上下文。两道闸：
    ① 发布声明 == 调用意图（``require_scope_match``，无 scope 时跳过——设计期 REST 调用）；
    ② 调用意图 == 数据事实（``require_ontology_match``，防伪造 scope 跨本体路由）。
    """
    body = await request.json()
    bname = body.get("behavior_name")
    try:
        oid = require_ontology_id(body.get("ontology_id"), f"行为 {bname}")
        require_scope_match(body.get("scope"), oid, f"行为 {bname}")

        # 数据归属：来自行为索引（与发布面同一份就绪判据）。查索引含文件校验，
        # 放线程池执行，避免同步磁盘 IO 阻塞事件循环、把并发请求串行化。
        def _resolve_entry():
            entry = behavior_index.behavior_entries().get(bname)
            require_ontology_match((entry or {}).get("ontology_id"), oid, f"行为 {bname}", owner_label(entry))
            return entry

        entry = await asyncio.to_thread(_resolve_entry)
        location = None
        if entry and entry.get("scenario_name") and entry.get("ontology_name"):
            location = (entry["scenario_name"], entry["ontology_name"])
        params = body.get("params", {})
        if location is not None:
            result = await executor.execute_behavior(oid, bname, params, location=location)
        else:
            result = await executor.execute_behavior(oid, bname, params)
    except ValueError as e:
        return JSONResponse({"detail": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({"detail": f"调用失败: {str(e)}"}, status_code=500)
    return JSONResponse(result)


async def _handle_call_engine(request: Request) -> JSONResponse:
    """POST /call-engine {ontology_id, engine_name, params}（ontology_id 必填）。"""
    body = await request.json()
    ename = body.get("engine_name")
    try:
        oid = require_ontology_id(body.get("ontology_id"), f"数据引擎 {ename}")
        result = await executor.execute_engine(oid, ename, body.get("params", {}))
    except ValueError as e:
        return JSONResponse({"detail": str(e)}, status_code=400)
    except Exception as e:
        return JSONResponse({"detail": f"调用失败: {str(e)}"}, status_code=500)
    return JSONResponse(result)


starlette_app = build_mcp_app(
    None, _list_tools, "optonto-data-engine-executor",
    transport=TRANSPORT_NONE,
    on_startup=_preheat,
    extra_routes=[
        Route(CALL_BEHAVIOR, endpoint=_handle_call_behavior, methods=["POST"]),
        Route(CALL_ENGINE, endpoint=_handle_call_engine, methods=["POST"]),
    ],
)
