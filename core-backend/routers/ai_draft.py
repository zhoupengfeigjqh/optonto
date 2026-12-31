"""本体级 AI 初稿接口（路由层：只收参、调用服务、返回响应）。"""
from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, File, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse

from errors import UnprocessableError
from services import ai_draft
from services.draft_contract import contract

router = APIRouter(prefix="/api/ontologies/{oid}/ai-draft", tags=["AI 初稿"])


async def _read_upload(value, limit: int) -> tuple[str, bytes]:
    filename = str(getattr(value, "filename", "") or "未命名文件")
    raw = await value.read(limit + 1)
    return filename, raw


def _idempotency_key(form, request: Request) -> str:
    key = str(form.get("idempotency_key") or "").strip()
    return key or request.headers.get("idempotency-key", "").strip()


async def _form_payload(request: Request) -> dict:
    """读取 multipart 表单或兼容旧版 JSON 提交，统一为服务层普通参数。"""
    content_type = (request.headers.get("content-type") or "").lower()
    limit = contract.MAX_FILE_BYTES
    if content_type.startswith("application/json"):
        try:
            data = await request.json()
        except Exception:
            raise UnprocessableError("请求体不是有效 JSON") from None
        if not isinstance(data, dict):
            raise UnprocessableError("请求体必须是 JSON 对象")
        aux_files = []
        context = str(data.get("context") or "").strip()
        if context:
            aux_files.append({"category": "doc", "filename": "context.txt",
                              "bytes": context.encode("utf-8")})
        return {
            "cqs_text": str(data.get("cqs_text") or ""),
            "name": data.get("name"),
            "aux_files": aux_files,
            "provider": data.get("provider") or "online",
            "base_uri": data.get("base_uri") or "",
            "mode": data.get("mode") or "standard",
            "options": data.get("options"),
            "claro_lang": data.get("claro_lang") or "",
            "parent_run_id": data.get("parent_run_id") or "",
            "decisions": data.get("decisions"),
            "exclusions": data.get("exclusions"),
            "input_fingerprint": data.get("input_fingerprint") or "",
            "idempotency_key": data.get("idempotency_key")
            or request.headers.get("idempotency-key", ""),
        }
    try:
        form = await request.form()
    except Exception:
        raise UnprocessableError("表单内容无法解析，请检查上传文件") from None
    cached = form.get("snapshot") == "1"
    cqs_file = None
    upload = form.get("cqs")
    if upload is not None and not isinstance(upload, str) and getattr(upload, "filename", None):
        filename, raw = await _read_upload(upload, limit)
        if cached or raw:
            cqs_file = (filename, raw)
    elif cached and isinstance(upload, str):
        cqs_file = upload
    aux_files = []
    for category, meta in contract.AUX_CATEGORIES.items():
        values = form.getlist(meta["field"])
        for value in values:
            if cached and isinstance(value, str):
                aux_files.append({"category": category, "ref": value})
                continue
            if isinstance(value, str) or not getattr(value, "filename", None):
                continue
            filename, raw = await _read_upload(value, limit)
            if cached or raw:
                aux_files.append({"category": category, "filename": filename, "bytes": raw})
    return {
        "snapshot": cached,
        "reuse_text": cached and form.get("reuse_text") == "1",
        "session": request.headers.get("x-draft-session", "")[:128],
        "input_id": str(form.get("input_id") or ""),
        "atom_source_id": str(form.get("atom_source_id") or ""),
        "previous_input_id": str(form.get("previous_input_id") or ""),
        "cqs_file": cqs_file,
        "cqs_text": str(form.get("cqs_text") or ""),
        "name": str(form.get("name") or ""),
        "aux_files": aux_files,
        "provider": str(form.get("provider") or "online"),
        "base_uri": str(form.get("base_uri") or ""),
        "mode": str(form.get("mode") or "standard"),
        "options": form.get("options") or "",
        "claro_lang": str(form.get("claro_lang") or ""),
        "parent_run_id": str(form.get("parent_run_id") or ""),
        "decisions": form.get("decisions") or "",
        "exclusions": form.get("exclusions") or "",
        "input_fingerprint": str(form.get("input_fingerprint") or ""),
        "idempotency_key": _idempotency_key(form, request),
    }


@router.get("/health")
def health(oid: str):
    return ai_draft.health(oid)


@router.post("/precheck")
async def precheck(oid: str, request: Request):
    payload = await _form_payload(request)
    return await asyncio.to_thread(ai_draft.precheck, oid, payload)


@router.post("/runs", status_code=202)
async def create_run(oid: str, request: Request):
    payload = await _form_payload(request)
    if payload.get("snapshot") or payload.get("previous_input_id"):
        raise UnprocessableError("提交时请使用输入快照编号")
    return ai_draft.create_run(oid, payload)


@router.get("/runs")
def history(oid: str):
    return ai_draft.history(oid)


@router.get("/runs/{run_id}")
def snapshot(oid: str, run_id: str):
    return ai_draft.get_run(oid, run_id)


@router.get("/runs/{run_id}/editable-input")
def editable_input(oid: str, run_id: str):
    return ai_draft.editable_input(oid, run_id)


def _cursor(request: Request, last_event_id: str | None) -> int:
    raw = request.headers.get("last-event-id") or last_event_id or "0"
    try:
        return max(0, int(str(raw).strip()))
    except ValueError:
        return 0


@router.get("/runs/{run_id}/log")
def archived_events(oid: str, run_id: str):
    return ai_draft.archived_events(oid, run_id)


@router.get("/runs/{run_id}/events")
async def events(oid: str, run_id: str, request: Request, last_event_id: str | None = Query(None)):
    snapshot_data = await asyncio.to_thread(ai_draft.read_run_status, oid, run_id)
    cursor = _cursor(request, last_event_id)
    if snapshot_data.get("legacy"):
        cursor = max(cursor, int(snapshot_data.get("last_event_id") or 0))

    async def stream():
        yield ": connected\n\n"
        async for item in ai_draft.iter_events(oid, run_id, cursor):
            if item is None:
                yield ": heartbeat\n\n"
                continue
            data = json.dumps(item, ensure_ascii=False)
            yield f"id: {item.get('seq', '')}\ndata: {data}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no",
    })


@router.get("/runs/{run_id}/files/{filename}")
def download_file(oid: str, run_id: str, filename: str):
    content, media_type = ai_draft.file_content(oid, run_id, filename)
    return Response(content=content, media_type=media_type)


@router.get("/runs/{run_id}/download")
def download_zip(oid: str, run_id: str):
    data = ai_draft.download_zip(oid, run_id)
    return Response(content=data, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="ai-draft-{run_id}.zip"',
    })


@router.post("/runs/{run_id}/rerun", status_code=202)
async def rerun(oid: str, run_id: str, request: Request):
    payload: dict = {}
    if (request.headers.get("content-type") or "").lower().startswith("application/json"):
        try:
            body = await request.json()
            if isinstance(body, dict):
                payload = body
        except Exception:
            payload = {}
    key = str(payload.get("idempotency_key") or "").strip() or request.headers.get("idempotency-key", "").strip()
    if key:
        payload["idempotency_key"] = key
    return ai_draft.rerun(oid, run_id, payload)


@router.post("/runs/{run_id}/cancel")
def cancel(oid: str, run_id: str):
    return ai_draft.cancel_run(oid, run_id)


@router.put("/runs/{run_id}")
async def rename_run(oid: str, run_id: str, request: Request):
    payload = {}
    if (request.headers.get("content-type") or "").lower().startswith("application/json"):
        try:
            data = await request.json()
            if isinstance(data, dict):
                payload = data
        except Exception:
            raise UnprocessableError("请求体不是有效 JSON") from None
    else:
        form = await request.form()
        payload = {"name": form.get("name")}
    return ai_draft.rename_run(oid, run_id, payload.get("name"))


@router.delete("/runs/{run_id}")
def delete_run(oid: str, run_id: str):
    return ai_draft.delete_run(oid, run_id)


@router.post("/inputs/{category}")
def preview_input(oid: str, category: str, file: UploadFile = File(...)):
    """兼容旧版单附件预检接口（仅本地解析，不外发内容）。"""
    data = file.file.read(contract.MAX_FILE_BYTES + 1)
    if len(data) > contract.MAX_FILE_BYTES:
        raise UnprocessableError("文件超过 5 MiB 单文件上限")
    return ai_draft.preview_aux(oid, category, file.filename or "未命名文件", data)
