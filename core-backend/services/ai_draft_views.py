"""AI 初稿读侧服务：预检、快照、历史、编辑输入、事件流、文件与健康检查。

分层（章程 II）：路由只收参与返回；本层处理读侧视图与产物白名单；
目录拼接与文件访问在 services/draft_store.py，队列状态在 services/ai_draft_queue.py。
"""
from __future__ import annotations

import asyncio
import json
import time

from errors import InvalidInputError, NotFoundError, UnprocessableError
from repositories import fs_store as fs
from services import (
    ai_draft_queue as queue, draft_engine_client as engine_client,
    draft_inputs, draft_model, draft_preview, draft_store as store,
)
from services import draft_snapshots
from services.draft_contract import contract

MEDIA_TYPES = {
    "owl": "application/rdf+xml; charset=utf-8",
    "ttl": "text/turtle; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "json": "application/json; charset=utf-8",
}
FILE_KINDS = {"draft.owl": "owl", "draft.ttl": "ttl", "report.md": "md", "provenance.json": "json"}


def _copy(data):
    return json.loads(json.dumps(data, ensure_ascii=False))


def _require_ontology(oid: str) -> None:
    store.drafts_root(oid)


# ─── 预检 ────────────────────────────────────────────────────────────────────


def precheck(oid: str, payload: dict) -> dict:
    _require_ontology(oid)
    base_uri = str(payload.get("base_uri") or "").strip() or draft_inputs.default_base_uri(oid)
    base_uri = draft_inputs.validate_base_uri(base_uri)
    if payload.get("snapshot"):
        return draft_snapshots.prepare(oid, {**payload, "base_uri": base_uri})
    parsed = draft_inputs.build_inputs({**payload, "base_uri": base_uri})
    return draft_inputs.precheck_payload(parsed)


def preview_aux(oid: str, category: str, filename: str, raw: bytes) -> dict:
    """兼容旧单附件预检：返回解析后的可审阅文本（不外发）。"""
    _require_ontology(oid)
    if category == "questions":
        questions, warnings = draft_inputs.parse_question_file(filename, raw)
        return {"text": "\n".join(q["text"] for q in questions), "warnings": warnings}
    if category not in contract.AUX_CATEGORIES:
        raise UnprocessableError(f"未知的业务参考资料分类：{category}")
    if len(raw) > contract.MAX_FILE_BYTES:
        raise UnprocessableError("文件超过 5 MiB 单文件上限")
    text = draft_inputs.parse_aux_file(category, filename, raw)
    return {"text": text, "chars": len(text)}


# ─── 快照与附件原件 ──────────────────────────────────────────────────────────


def stored_originals(payload: dict) -> list[dict]:
    files = []
    cqs_file = payload.get("cqs_file")
    if cqs_file:
        files.append({"category": "questions", "filename": cqs_file[0], "size": len(cqs_file[1]),
                      "text": draft_inputs.decode_original(cqs_file[0], cqs_file[1])})
    elif (payload.get("cqs_text") or "").strip():
        text = payload["cqs_text"]
        files.append({"category": "questions", "filename": "questions.txt",
                      "size": len(text.encode("utf-8")), "text": text})
    for item in payload.get("aux_files") or []:
        files.append({"category": item["category"], "filename": item["filename"],
                      "size": len(item["bytes"]),
                      "text": draft_inputs.decode_original(item["filename"], item["bytes"])})
    return files


def initial_snapshot(request: dict) -> dict:
    return {
        "run_id": request["run_id"], "ontology_id": request["ontology_id"],
        "legacy": False, "status": "queued", "stage": None,
        "created_at": request["created_at"], "timestamp": request["timestamp"],
        "started_at": None, "finished_at": None, "updated_at": request["created_at"],
        "topic": request["topic"],
        "name": request.get("name") or "",
        "display_name": store.display_draft_name(
            request.get("name"), request.get("topic"), request["created_at"], request["run_id"]),
        "provider": request["provider"], "model": request["model"],
        "mode": request["mode"], "options": request["options"], "base_uri": request["base_uri"],
        "parent_run_id": request.get("parent_run_id"), "rerun_of": request.get("rerun_of"),
        "input_fingerprint": request["input_fingerprint"],
        "warnings": request.get("warnings") or [],
        "stages": [{"key": key, "status": "wait", "started_at": None, "finished_at": None,
                    "duration_ms": None, "detail": "", "warnings": [], "retries": 0,
                    "reused_from": None, "outputs": []} for key in contract.STAGE_KEYS],
        "term_calls": [{"key": item["key"], "label": item["label"], "status": "wait",
                        "duration_ms": None, "detail": "", "reused_from": None}
                       for item in contract.TERM_SUBCALLS],
        "stats": {}, "checks": [], "questions": [], "artifacts": [],
        "delivery_status": None, "flags": [], "conclusion": "排队中",
        "downloadable": False, "error": None, "inflight": None,
        "last_event_id": 0, "summary": "", "queue_position": None,
    }


def decorate_snapshot(oid: str, rid: str, status: dict) -> dict:
    data = _copy(status)
    data["mandatory_tools"] = list(contract.MANDATORY_TOOLS)
    # 旧稿的内部文件可能标记为可下载，用户侧只按当前交付规则返回文档。
    data["artifacts"] = []
    if data.get("status") == "queued":
        data["queue_position"] = queue.queue_position(oid, rid)
    else:
        data["queue_position"] = None
    if data.get("legacy"):
        data["artifact_status"] = {"allowed": [], "present": [], "files": []}
        return data
    contract.review_questions(data.get("questions") or [])
    run_state = data.get("status")
    if run_state == "succeeded":
        allowed = contract.allowed_file_names(data.get("delivery_status") or "")
    else:
        allowed = []
    present, files = [], []
    for name in allowed:
        path = store.run_dir(oid, rid) / name
        size = fs.file_size(path)
        if size is not None:
            if name == "draft.ttl" and contract.delivery_downloadable(data.get("delivery_status") or ""):
                try:
                    data["preview"] = draft_preview.preview(fs.read_text(path), data.get("questions") or [])
                except Exception:
                    data["preview_error"] = "无法解析交付的 Turtle 文件，请检查文件或重新生成。"
            present.append(name)
            files.append({
                "name": name, "size": size, "kind": FILE_KINDS.get(name, "file"),
                "url": f"/api/ontologies/{oid}/ai-draft/runs/{rid}/files/{name}",
                "downloadable": True,
            })
    data["artifacts"] = [dict(item, available=True, deliverable=True) for item in files]
    data["downloadable"] = bool(files)
    data["artifact_status"] = {"allowed": allowed, "present": present, "files": files}
    if run_state == "succeeded" and not data.get("summary"):
        data["summary"] = contract.summary_text(data)
    return data


# ─── 历史、快照与编辑输入 ─────────────────────────────────────────────────────


def entry_view(oid: str, entry: dict) -> dict:
    data = dict(entry)
    if data.get("status") == "queued" and not data.get("legacy"):
        data["queue_position"] = queue.queue_position(oid, str(data.get("run_id")))
    else:
        data["queue_position"] = None
    data["delivery_label"] = contract.DELIVERY_STATUSES.get(data.get("delivery_status") or "", {}).get("label")
    return data


@store.with_read_root
def history(oid: str) -> dict:
    _require_ontology(oid)
    entries = [entry_view(oid, e) for e in store.read_index(oid)]
    return {
        "runs": entries,
        "models": draft_model.available(),
        "providers": draft_model.availability_status(),
        "queue": queue.queue_snapshot(),
        "default_base_uri": draft_inputs.default_base_uri(oid),
        "modes": [{"key": mode, "label": contract.MODE_LABELS[mode]} for mode in contract.MODES],
        "limits": {
            "max_questions": contract.MAX_QUESTIONS,
            "max_question_chars": contract.MAX_QUESTION_CHARS,
            "max_aux_chars": contract.MAX_AUX_CHARS,
            "max_upload_files": contract.MAX_UPLOAD_FILES,
            "max_file_bytes": contract.MAX_FILE_BYTES,
            "max_total_bytes": contract.MAX_TOTAL_BYTES,
            "aux_prompt_budget_chars": contract.AUX_PROMPT_BUDGET_CHARS,
        },
    }


@store.with_read_root
def read_run_status(oid: str, run_id: str) -> dict:
    _require_ontology(oid)
    if not store.valid_run_id(run_id):
        raise NotFoundError("初稿任务不存在")
    status = store.read_status(oid, run_id)
    if not status:
        raise NotFoundError("初稿任务不存在")
    return status


@store.with_read_root
def get_run(oid: str, run_id: str) -> dict:
    status = read_run_status(oid, run_id)
    result = decorate_snapshot(oid, run_id, status)
    if not status.get("legacy"):
        request = store.read_request(oid, run_id) or {}
        result["input_summary"] = {
            "run_id": run_id, "questions": request.get("questions") or [],
            "warnings": request.get("warnings") or [],
        }
    return result


@store.with_read_root
def archived_events(oid: str, run_id: str) -> list[dict]:
    """归档事件不进入实时订阅，避免重复触发终态刷新。"""
    if read_run_status(oid, run_id).get("status") not in contract.TERMINAL_STATUSES:
        raise UnprocessableError("任务仍在运行，请使用实时日志")
    return store.read_events(oid, run_id, limit=None)


@store.with_read_root
def editable_input(oid: str, run_id: str) -> dict:
    _require_ontology(oid)
    status = store.read_status(oid, run_id)
    if not status:
        raise NotFoundError("初稿任务不存在")
    if status.get("legacy"):
        raise UnprocessableError("旧版任务不支持编辑输入")
    request = store.read_request(oid, run_id)
    if not request:
        raise UnprocessableError("任务缺少输入记录，请重新上传")
    manifest = store.read_input_manifest(oid, run_id)
    attachments, need_reupload = [], []
    for item in manifest.get("files") or []:
        exists = fs.exists(store.stored_input_path(oid, run_id, str(item.get("stored_name") or "")))
        entry = {"category": item.get("category"), "filename": item.get("filename"),
                 "size": item.get("size"), "reusable": exists}
        attachments.append(entry)
        if not exists:
            need_reupload.append({"category": item.get("category"),
                                  "filename": item.get("filename")})
    rules = []
    for question in status.get("questions") or []:
        for rule in question.get("rules") or []:
            rules.append({
                "rule_id": rule.get("rule_id"), "question_id": rule.get("question_id"),
                "question_fingerprint": rule.get("question_fingerprint"),
                "question_text": rule.get("question_text"),
                "kind": rule.get("kind"), "question": rule.get("question"),
                "choices": rule.get("choices") or [],
                "choice_labels": {
                    choice: contract.choice_label(rule.get("kind"), choice)
                    for choice in (rule.get("choices") or [])
                },
                "status": rule.get("status"), "decision": rule.get("decision"),
                "default": rule.get("default"), "supplement": rule.get("supplement") or "",
                "subject_label": rule.get("subject_label"),
                "predicate_label": rule.get("predicate_label"),
                "object_label": rule.get("object_label"),
                "proposal": rule.get("proposal"),
            })
    return {
        "run_id": run_id, "parent_run_id": request.get("parent_run_id"),
        "questions": request.get("questions") or [],
        "warnings": request.get("warnings") or [],
        "rules": rules,
        "attachments": attachments,
        "need_reupload": need_reupload,
        "aux": request.get("aux_info") or {},
        "base_uri": request.get("base_uri") or "",
        "provider": request.get("provider") or "online",
        "model": request.get("model") or "",
        "mode": request.get("mode") or "standard",
        "claro_lang": request.get("claro_lang") or "zh",
        "options": request.get("options") or {},
        "decisions": request.get("decisions") or [],
        "input_fingerprint": request.get("input_fingerprint") or "",
    }


# ─── 事件流、文件与下载 ──────────────────────────────────────────────────────


async def iter_events(oid: str, run_id: str, after: int = 0):
    """按游标补发归档事件；15 秒心跳（yield None）；终态且事件发完后结束。"""
    cursor = max(0, int(after or 0))
    last_sent = time.monotonic()
    idle_rounds = 0
    while True:
        events = await asyncio.to_thread(store.read_events, oid, run_id, cursor)
        if events:
            idle_rounds = 0
            for event in events:
                seq = int(event.get("seq") or 0)
                if seq <= cursor:
                    continue
                cursor = seq
                yield event
            last_sent = time.monotonic()
            continue
        status = await asyncio.to_thread(store.read_status, oid, run_id)
        if not status:
            return
        if status.get("status") in contract.TERMINAL_STATUSES:
            # 终态：再确认没有新事件后结束（给 worker 最后一次落盘留出窗口）
            idle_rounds += 1
            if idle_rounds >= 2:
                return
            await asyncio.sleep(0.3)
            continue
        if time.monotonic() - last_sent >= 15:
            last_sent = time.monotonic()
            yield None
        await asyncio.sleep(0.35)


@store.with_read_root
def file_content(oid: str, run_id: str, filename: str) -> tuple[str, str]:
    snapshot = get_run(oid, run_id)
    allowed = (snapshot.get("artifact_status") or {}).get("allowed") or []
    if filename not in allowed or filename not in contract.ARTIFACT_FILES:
        raise NotFoundError("文件不在允许下载清单内")
    path = store.run_dir(oid, run_id) / filename
    content = fs.read_text_if_exists(path)
    if content is None:
        raise NotFoundError("产物文件尚未生成")
    return content, MEDIA_TYPES.get(FILE_KINDS.get(filename, ""), "text/plain; charset=utf-8")


@store.with_read_root
def download_zip(oid: str, run_id: str) -> bytes:
    from io import BytesIO
    from zipfile import ZipFile

    snapshot = get_run(oid, run_id)
    if snapshot.get("legacy"):
        raise UnprocessableError("旧版任务不支持下载")
    if snapshot.get("status") != "succeeded" or not contract.delivery_downloadable(
            snapshot.get("delivery_status") or ""):
        raise InvalidInputError("当前结论不允许下载主文件，请查看生成报告")
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name in contract.DELIVERABLE_FILES:
            content = fs.read_text_if_exists(store.run_dir(oid, run_id) / name)
            if content is None:
                raise NotFoundError(f"产物文件缺失：{name}")
            archive.writestr(name, content.encode("utf-8"))
    return buffer.getvalue()


# ─── 健康检查 ────────────────────────────────────────────────────────────────


def health(oid: str) -> dict:
    _require_ontology(oid)
    engine_health = engine_client.health()
    tool_map = (engine_health or {}).get("tools") or {}
    tools = []
    for tool in contract.TOOLS:
        info = tool_map.get(tool["key"]) or {"available": False,
                                             "detail": (engine_health or {}).get("detail") or "引擎服务不可达"}
        tools.append({**tool, "available": bool(info.get("available")),
                      "detail": info.get("detail") or ""})
    model_status = draft_model.availability_status()
    engine_ok = bool(engine_health.get("ok"))
    model_ready = bool(model_status["online"]["available"] or model_status["ollama"]["available"])
    queue_info = queue.queue_snapshot()
    return {
        "ready": engine_ok and model_ready,
        "engine": {
            "configured": bool(engine_health.get("configured")),
            "ok": engine_ok,
            "detail": engine_health.get("detail") or "",
        },
        "model": model_status,
        "tools": tools,
        "queue": {**queue_info, "ready": engine_ok},
        "offline_note": "六项本地检查均在断网环境执行，不向外部发送内容；仅模型调用会访问所选模型服务。",
    }

