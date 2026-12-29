"""AI 初稿引擎内部服务（仅 core 访问，不对外暴露）。

职责：
- 执行工作流并维护独立任务工作区（status.json / events.jsonl / 阶段产物）；
- 支持同 run_id 断点恢复（resume）：复用阶段产物与已保存模型响应；
- 发现「模型请求已发出但响应未保存」的 inflight 标记时，不静默重试，标记中断原因；
- 提供引擎健康与本地检查就绪状态（供 core /health 聚合）。
"""
from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse

import contract

from . import config
from .context import RunContext
from .workspace import Workspace, now_iso
from .workflow import run_workflow, stage_package

# 允许从来源任务注入的复用产物（仅阶段产物，禁止任意文件名）
REUSE_FILES = (
    "atoms.json", "cq_terms.json", "cq_identified_terms.json",
    "cq_refined_terms.json", "axiom.json", "answer.json", "tests.json",
)

_active: dict[str, asyncio.Task] = {}
_locks: dict[str, asyncio.Lock] = {}
_health_cache: dict[str, Any] = {"ts": 0.0, "data": None}
_HEALTH_TTL = 10.0


def _lock(run_id: str) -> asyncio.Lock:
    if run_id not in _locks:
        _locks[run_id] = asyncio.Lock()
    return _locks[run_id]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    config.WORKSPACE_ROOT.mkdir(parents=True, exist_ok=True)
    yield
    tasks = list(_active.values())
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    _active.clear()


app = FastAPI(title="optonto-ai-draft", docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=lifespan)


# ─── 工作区辅助 ──────────────────────────────────────────────────────────────


def _valid_run_id(run_id: str) -> bool:
    return bool(run_id) and all(ch.isalnum() or ch in "-_." for ch in run_id) and run_id not in (".", "..")


def _workspace(run_id: str) -> Workspace:
    if not _valid_run_id(run_id):
        raise HTTPException(status_code=400, detail="无效的任务标识")
    return Workspace(run_id)


def _workspace_exists(run_id: str) -> bool:
    return _valid_run_id(run_id) and (config.WORKSPACE_ROOT / run_id).is_dir()


def _read_events(ws: Workspace, after: int = 0, limit: int = 2000) -> list[dict]:
    target = ws.path("events.jsonl")
    if not target.is_file():
        return []
    events: list[dict] = []
    try:
        for line in target.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(event, dict):
                continue
            seq = int(event.get("seq") or 0)
            if seq > after:
                events.append(event)
                if len(events) >= limit:
                    break
    except OSError:
        return []
    return events


def _is_active(run_id: str) -> bool:
    task = _active.get(run_id)
    return bool(task and not task.done())


async def _finalize_interrupted(run_id: str, payload: dict, inflight: dict) -> None:
    """模型响应未保存的中断：写失败诊断，不重新调用模型。"""
    ws = Workspace(run_id)
    ctx = RunContext({**payload, "resume": False}, ws)
    key = str(inflight.get("key") or "")
    if key and ws.exists(f"responses/{key}.json"):
        return  # 响应实际已保存，交给正常恢复流程复用
    stage = str(inflight.get("stage") or ctx._current_stage() or "input")
    agent = str(inflight.get("agent") or "模型适配器")
    message = "上次模型请求已发出但响应未保存，无法确认是否计费；未自动重试，请由用户决定重新生成"
    ctx.failure = {"code": "interrupted_inflight", "message": message}
    ws.emit(stage, "agent.failed", agent, "failed", "任务中断（未确认是否计费）", message,
            data={"code": "interrupted_inflight", "inflight": inflight})
    ctx.fail_stage(stage, message, code="interrupted_inflight")
    ws.patch_status(inflight=None, error=ctx.failure)
    async with _lock(run_id):
        await stage_package(ctx)


async def _execute(run_id: str, payload: dict) -> None:
    ws = Workspace(run_id)
    try:
        reuse = payload.get("reuse") or {}
        for name in (() if payload.get("resume") else REUSE_FILES):
            content = (reuse.get("files") or {}).get(name)
            if isinstance(content, str) and not ws.exists(name):
                ws.write_text(name, content)
        if payload.get("resume"):
            status = ws.read_status()
            inflight = status.get("inflight")
            if isinstance(inflight, dict) and inflight.get("key"):
                key = str(inflight["key"])
                if not ws.exists(f"responses/{key}.json"):
                    await _finalize_interrupted(run_id, payload, inflight)
                    return
                ws.patch_status(inflight=None)
            if status.get("status") in contract.TERMINAL_STATUSES:
                return
        ctx = RunContext(payload, ws)
        if ctx.resume and not ctx.can_resume():
            ctx.failure = {"code": "invalid_checkpoint", "message": "保存点不完整或输入已变化，已停止恢复以避免重复调用"}
            await stage_package(ctx)
            return
        await run_workflow(ctx)
    except asyncio.CancelledError:
        # 服务关闭：保留 inflight 标记与已完成产物，重启后由 core 以 resume 触发恢复
        raise
    except Exception as error:  # 兜底：不让异常静默，写失败状态与诊断
        try:
            if ws.read_status().get("status") not in contract.TERMINAL_STATUSES:
                ctx = RunContext({**payload, "resume": False}, ws)
                ctx.failure = {"code": "engine_failed", "message": f"引擎执行异常（{type(error).__name__}）"}
                ws.emit("package", "run.failed", "AI初稿引擎", "failed", ctx.failure["message"],
                        data={"code": "engine_failed"})
                async with _lock(run_id):
                    await stage_package(ctx)
        except Exception:
            ws.patch_status(status="failed", error={"code": "engine_failed",
                                                    "message": f"引擎执行异常（{type(error).__name__}）"},
                            finished_at=now_iso())


# ─── 健康检查 ────────────────────────────────────────────────────────────────


def _image_available(image: str) -> bool:
    try:
        result = subprocess.run([config.DOCKER_BIN, "image", "inspect", image],
                                capture_output=True, timeout=8)
        return result.returncode == 0
    except Exception:
        return False


def _oops_ready() -> dict:
    if config.OOPS_URL:
        try:
            import httpx
            response = httpx.get(f"{config.OOPS_URL}/health", timeout=3, trust_env=False)
            if response.status_code == 200:
                data = response.json()
                return {"available": bool(data.get("ok")), "mode": "service",
                        "detail": "" if data.get("ok") else str(data.get("detail") or "执行单元未就绪")}
            return {"available": False, "mode": "service", "detail": f"HTTP {response.status_code}"}
        except Exception as error:
            return {"available": False, "mode": "service", "detail": type(error).__name__}
    available = _image_available(config.OOPS_IMAGE)
    return {"available": available, "mode": "container",
            "detail": "" if available else f"本地镜像 {config.OOPS_IMAGE} 不可用"}


def _probe_health() -> dict:
    now = time.monotonic()
    if _health_cache["data"] is not None and now - _health_cache["ts"] < _HEALTH_TTL:
        return _health_cache["data"]
    themis_image = _image_available(config.THEMIS_IMAGE)
    oops = _oops_ready()
    themis_ready = bool(config.THEMIS_ENABLED and themis_image)
    tools = {
        "syntax_check": {"available": True, "detail": "进程内 rdflib 解析与图等价"},
        "tbox_guard": {"available": True, "detail": "进程内允许公理 / 零个体检查"},
        "cq_coverage": {"available": True, "detail": "进程内覆盖评估"},
        "oops_scan": {"available": oops["available"],
                      "detail": oops["detail"] or ("执行单元就绪" if oops["mode"] == "service" else "断网镜像就绪")},
        "hermit_consistency": {"available": bool(themis_image),
                               "detail": "" if themis_image else f"本地镜像 {config.THEMIS_IMAGE} 不可用"},
        "themis_test": {"available": themis_ready,
                        "detail": "" if themis_ready else ("已禁用" if not config.THEMIS_ENABLED
                                                           else f"本地镜像 {config.THEMIS_IMAGE} 不可用")},
    }
    data = {
        "ok": True, "engine": "ready", "workspace": str(config.WORKSPACE_ROOT),
        "themis_enabled": bool(config.THEMIS_ENABLED), "oops": oops, "tools": tools,
        "active_runs": sum(1 for task in _active.values() if not task.done()),
        "checked_at": now_iso(),
    }
    _health_cache["ts"] = now
    _health_cache["data"] = data
    return data


# ─── 内部接口 ────────────────────────────────────────────────────────────────


@app.get("/internal/health")
async def health():
    return await asyncio.to_thread(_probe_health)


@app.post("/internal/runs/{run_id}/execute", status_code=202)
async def execute(run_id: str, request: Request):
    if not _valid_run_id(run_id):
        raise HTTPException(status_code=400, detail="无效的任务标识")
    body = await _safe_json(request)
    payload = body.get("payload") if isinstance(body.get("payload"), dict) else body
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="缺少任务参数")
    payload = {**payload, "run_id": run_id}
    if _is_active(run_id):
        return {"run_id": run_id, "started": False, "active": True, "last_event_id": Workspace(run_id).last_seq}
    async with _lock(run_id):
        ws = _workspace(run_id)
        status = ws.read_status()
        if status.get("status") in contract.TERMINAL_STATUSES:
            return {"run_id": run_id, "started": False, "status": status.get("status"),
                    "last_event_id": ws.last_seq}
        if status.get("status") == "running" and not payload.get("resume"):
            # 派发响应丢失后的同 ID 重试不能绕过保存点及计费检查。
            payload = {**payload, "resume": True}
        if ws.cancelled() and not payload.get("resume"):
            return {"run_id": run_id, "started": False, "status": "cancelled",
                    "last_event_id": ws.last_seq}
        task = asyncio.create_task(_execute(run_id, payload))
        _active[run_id] = task
        task.add_done_callback(lambda _t, rid=run_id: _active.pop(rid, None))
    return {"run_id": run_id, "started": True, "last_event_id": ws.last_seq}


async def _safe_json(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=422, detail="请求体不是有效 JSON") from None
    return data if isinstance(data, dict) else {}


@app.get("/internal/runs/{run_id}/snapshot")
async def snapshot(run_id: str):
    if not _workspace_exists(run_id):
        raise HTTPException(status_code=404, detail="任务工作区不存在")
    ws = Workspace(run_id)
    return {"snapshot": ws.read_status(), "active": _is_active(run_id), "last_event_id": ws.last_seq}


@app.get("/internal/runs/{run_id}/events")
async def events(run_id: str, after: int = Query(0, ge=0), limit: int = Query(2000, ge=1, le=5000)):
    if not _workspace_exists(run_id):
        raise HTTPException(status_code=404, detail="任务工作区不存在")
    ws = Workspace(run_id)
    rows = await asyncio.to_thread(_read_events, ws, after, limit)
    # 并发写入下 _seq 可能领先，按文件实际最大序号作为游标更安全
    last = max([int(r.get("seq") or 0) for r in rows] + [after])
    return {"events": rows, "last_event_id": last, "active": _is_active(run_id)}


@app.post("/internal/runs/{run_id}/cancel")
async def cancel(run_id: str):
    if not _workspace_exists(run_id):
        raise HTTPException(status_code=404, detail="任务工作区不存在")
    ws = _workspace(run_id)
    status = ws.read_status()
    if status.get("status") in contract.TERMINAL_STATUSES:
        return {"run_id": run_id, "status": status.get("status"), "active": False,
                "last_event_id": ws.last_seq}
    ws.request_cancel()
    try:
        ws.write_text("cancel.flag", now_iso())
    except OSError:
        pass
    if _is_active(run_id) or status.get("status") == "queued" or not status.get("status"):
        if not _is_active(run_id) and status.get("status") == "queued":
            # 尚未开始执行：直接以取消终态落盘（与完成互斥）
            async with _lock(run_id):
                if not _is_active(run_id):
                    ctx = RunContext({"run_id": run_id}, ws)
                    await stage_package(ctx)
            return {"run_id": run_id, "status": "cancelled", "active": False,
                    "last_event_id": ws.last_seq}
        return {"run_id": run_id, "status": "cancelling", "active": _is_active(run_id),
                "last_event_id": ws.last_seq}
    # 引擎重启后遗留的非终态任务：活动任务不存在，直接以取消终态落盘
    async with _lock(run_id):
        latest = ws.read_status()
        if latest.get("status") in contract.TERMINAL_STATUSES:
            return {"run_id": run_id, "status": latest.get("status"), "active": False,
                    "last_event_id": ws.last_seq}
        ctx = RunContext({"run_id": run_id}, ws)
        await stage_package(ctx)
    return {"run_id": run_id, "status": "cancelled", "active": False, "last_event_id": ws.last_seq}


@app.get("/internal/runs/{run_id}/files")
async def list_files(run_id: str):
    if not _workspace_exists(run_id):
        raise HTTPException(status_code=404, detail="任务工作区不存在")
    ws = _workspace(run_id)
    files = []
    for name in contract.ARTIFACT_FILES:
        if ws.exists(name):
            text = ws.read_text(name) or ""
            files.append({"name": name, "size": len(text.encode("utf-8"))})
    return {"files": files}


@app.get("/internal/runs/{run_id}/files/{name}")
async def read_file(run_id: str, name: str):
    if name not in contract.ARTIFACT_FILES:
        raise HTTPException(status_code=404, detail="文件不在允许的产物清单内")
    if not _workspace_exists(run_id):
        raise HTTPException(status_code=404, detail="任务工作区不存在")
    ws = _workspace(run_id)
    if not ws.exists(name):
        raise HTTPException(status_code=404, detail="产物尚未生成")
    text = ws.read_text(name) or ""
    media = "application/octet-stream" if name.endswith((".owl", ".ttl", ".json", ".md")) else "text/plain"
    return PlainTextResponse(text, media_type=f"{media}; charset=utf-8")


@app.delete("/internal/runs/{run_id}")
async def delete_workspace(run_id: str):
    if not _valid_run_id(run_id):
        raise HTTPException(status_code=400, detail="无效的任务标识")
    if _is_active(run_id):
        return JSONResponse(status_code=409, content={"code": 409, "message": "任务仍在运行，不能删除",
                                                      "detail": "running"})
    target = (config.WORKSPACE_ROOT / run_id).resolve()
    root = config.WORKSPACE_ROOT.resolve()
    if target.parent != root:
        raise HTTPException(status_code=400, detail="无效的任务标识")
    async with _lock(run_id):
        if target.exists():
            await asyncio.to_thread(shutil.rmtree, target, True)
    return {"run_id": run_id, "deleted": True}
