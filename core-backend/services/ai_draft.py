"""AI 初稿业务服务：提交、重跑、取消、删除与改名/删除保护。

分层（章程 II）：路由只收参与返回；本层处理写侧业务规则与归属校验；
读侧视图（预检、快照、历史、编辑输入、事件流、文件与健康检查）在
services/ai_draft_views.py，目录拼接与文件访问在 services/draft_store.py，
引擎/模型边界分别在 services/draft_engine_client.py 与 services/draft_model.py。
"""
from __future__ import annotations

import hashlib
import json
import time
import uuid

from errors import (
    DomainError, NotFoundError, ResourceConflictError, UnprocessableError,
)
from repositories import fs_store as fs
from services import (
    ai_draft_queue as queue, ai_draft_revisions as revisions,
    draft_engine_client as engine_client,
    draft_inputs, draft_model, draft_store as store,
)
from services.ai_draft_views import (  # noqa: F401  (对外统一由本模块暴露)
    FILE_KINDS, MEDIA_TYPES, _copy, _require_ontology, decorate_snapshot,
    download_zip, editable_input, file_content, archived_events, get_run, read_run_status, health,
    history, initial_snapshot, iter_events, precheck, preview_aux,
    stored_originals,
)
from services import draft_snapshots
from services.draft_contract import contract


# ─── 参数校验 ────────────────────────────────────────────────────────────────


def _parse_options(raw, mode: str) -> dict:
    if mode not in contract.MODES:
        raise UnprocessableError("生成模式不支持，可选 standard、fast、custom")
    options: dict = {}
    if isinstance(raw, str) and raw.strip():
        try:
            options = json.loads(raw)
        except json.JSONDecodeError:
            raise UnprocessableError("options 必须是 JSON 对象") from None
    elif isinstance(raw, dict):
        options = raw
    if not isinstance(options, dict):
        raise UnprocessableError("options 必须是 JSON 对象")
    options = dict(options)
    # axioms 为必跑阶段，忽略旧客户端遗留的该开关，避免历史任务重跑失败。
    options.pop("axioms", None)
    unknown = [key for key in options if key not in contract.OPTION_KEYS]
    if unknown:
        raise UnprocessableError("options 包含未知开关：" + "、".join(str(k) for k in unknown))
    if any(not isinstance(value, bool) for value in options.values()):
        raise UnprocessableError("options 的开关值必须为布尔值")
    return contract.effective_options(mode, options)


def _parse_claro_lang(raw) -> str:
    if raw in (None, ""):
        return contract.DEFAULT_CLARO_LANG
    value = str(raw).strip().lower()
    if value not in contract.CLARO_LANGS:
        raise UnprocessableError("CLaRO 模板语言不支持，可选 zh 或 en")
    return value


def parse_decisions(raw) -> list[dict]:
    if raw in (None, "", [], {}):
        return []
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            raise UnprocessableError("decisions 必须是有效 JSON 数组") from None
    else:
        data = raw
    if not isinstance(data, list):
        raise UnprocessableError("decisions 必须是数组")
    valid_choices = set(contract.CARDINALITY_CHOICES) | set(contract.CLARIFICATION_CHOICES) | contract.REVIEW_CODES
    by_rule: dict[str, dict] = {}
    for index, item in enumerate(data, 1):
        if not isinstance(item, dict):
            raise UnprocessableError(f"decisions 第 {index} 项格式不正确")
        rule_id = str(item.get("rule_id") or "").strip()
        question_id = str(item.get("question_id") or "").strip()
        fingerprint = str(item.get("question_fingerprint") or "").strip()
        choice = str(item.get("choice") or "").strip()
        supplement = str(item.get("supplement") or "").strip()
        if not rule_id or not question_id or not fingerprint:
            raise UnprocessableError(f"decisions 第 {index} 项缺少规则标识、原题 ID 或题文指纹")
        if choice not in valid_choices:
            raise UnprocessableError(f"decisions 第 {index} 项选择值不支持")
        if len(supplement) > 1000:
            raise UnprocessableError(f"decisions 第 {index} 项补充说明超过 1000 字符")
        if rule_id in by_rule and (by_rule[rule_id]["choice"] != choice or by_rule[rule_id]["supplement"] != supplement):
            raise UnprocessableError("同一规则不能同时选择多个结论")
        by_rule[rule_id] = {
            "rule_id": rule_id, "question_id": question_id,
            "question_fingerprint": fingerprint, "choice": choice,
            "supplement": supplement,
        }
    return list(by_rule.values())


def _bind_reviews(parent, submitted, inherited):
    """回答只能引用父稿真实选项与关系，客户端不能指定公理或推荐答案。"""
    questions = parent.get("questions") or []
    contract.review_questions(questions)
    available = {r["rule_id"]: r for q in questions for r in q.get("rules") or []}
    combined = {d["rule_id"]: d for d in inherited if d["rule_id"] in available
                and d.get("choice") in available[d["rule_id"]]["choices"]}
    for d in submitted:
        r = available.get(d["rule_id"])
        if not r or any(r.get(k) != d[k] for k in ("question_id", "question_fingerprint")):
            raise UnprocessableError("复核项与原题不匹配，请重新打开初稿")
        if d["choice"] not in r["choices"]:
            raise UnprocessableError("请选择该问题提供的答案")
        if d["choice"] == "explain" and not d["supplement"]:
            raise UnprocessableError("请填写业务说明或选择暂不确定")
        bound = {k: r[k] for k in ("rule_id", "question_id", "question_fingerprint", "kind",
                 "question", "question_text", "answer_type", "priority", "choices", "choice_labels",
                 "proposal", "target", "subject", "predicate", "object", "subject_label", "predicate_label",
                 "object_label", "related_ids") if k in r}
        combined[d["rule_id"]] = {**d, "review_rule": bound}
    return list(combined.values())


def _request_fingerprint(oid: str, input_fingerprint: str, *, provider: str, mode: str,
                         options: dict, claro_lang: str, base_uri: str, parent_run_id,
                         decisions: list[dict], exclusions: list[dict] | None = None) -> str:
    canonical = {
        "ontology_id": oid, "input_fingerprint": input_fingerprint,
        "provider": provider, "mode": mode, "options": options,
        "claro_lang": claro_lang,
        "base_uri": base_uri, "parent_run_id": parent_run_id,
        "decisions": sorted(decisions, key=lambda d: d["rule_id"]),
        "exclusions": sorted(
            ({"signature": item.get("signature"), "reason": item.get("reason"),
              "note": item.get("note", "")} for item in exclusions or [] if isinstance(item, dict)),
            key=lambda d: str(d.get("signature") or "")),
    }
    raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ─── 提交与创建 ──────────────────────────────────────────────────────────────


def _persist_and_enqueue(oid: str, parsed: dict, *, provider: str, mode: str, options: dict,
                         claro_lang: str, base_uri: str, parent_run_id, rerun_of,
                         decisions: list[dict], idempotency_key: str, payload: dict,
                         request_fingerprint: str, name=None,
                         exclusions: list[dict] | None = None) -> dict:
    run_id = uuid.uuid4().hex
    root = store.ensure_root(oid)
    created_at = store.now_iso()
    model_info = draft_model.public_model_config(provider)
    topic = parsed["questions"][0]["text"]
    bound_exclusions = [
        {**item, "source_run_id": item.get("source_run_id") or run_id}
        for item in exclusions or [] if isinstance(item, dict)
    ]
    request = {
        "run_id": run_id, "ontology_id": oid, "created_at": created_at,
        "timestamp": time.time(), "topic": topic,
        "name": store.resolve_draft_name(name, topic, created_at, run_id),
        "provider": provider, "model": model_info["model"], "mode": mode, "options": options,
        "claro_lang": claro_lang,
        "base_uri": base_uri, "parent_run_id": parent_run_id, "rerun_of": rerun_of,
        "atom_source_id": payload.get("atom_source_id") or None,
        "atomize_version": "claro-full-v2",
        "idempotency_key": idempotency_key, "request_fingerprint": request_fingerprint,
        "input_fingerprint": parsed["input_fingerprint"],
        "questions": parsed["questions"], "warnings": parsed.get("warnings") or [],
        "aux": parsed.get("aux") or {}, "aux_info": parsed.get("aux_info") or {},
        "files": [{"category": f["category"], "filename": f["filename"], "size": f["size"]}
                  for f in parsed.get("stored_files") or parsed.get("files") or []],
        "decisions": decisions, "exclusions": bound_exclusions,
        "source": parsed.get("source") or {},
    }
    originals = parsed.get("originals")
    if originals is None:
        originals = stored_originals(payload)
    with fs.publication_lock(root):
        # 查询与建档共用同一个本体锁，防止并发请求同时通过查重。
        existing = _find_by_idempotency(oid, idempotency_key) if idempotency_key else None
        if existing:
            if existing.get("rerun_of") != rerun_of or existing.get("request_fingerprint") != request_fingerprint:
                raise ResourceConflictError("幂等键已用于其他任务或参数")
        elif not idempotency_key:
            existing = _find_duplicate_active(oid, request_fingerprint, rerun_of)
        if existing:
            rid = str(existing["run_id"])
            return {"run_id": rid, "queue_position": queue.queue_position(oid, rid) or 0, "duplicate": True}
        store.write_request(oid, run_id, request)
        store.write_inputs(oid, run_id, originals, {
            "run_id": run_id, "created_at": created_at,
            "source": request["source"], "warnings": request["warnings"],
        })
        store.write_status(oid, run_id, initial_snapshot(request))
        store.refresh_index_entry(oid, run_id)
    queue.enqueue(oid, run_id)
    position = queue.queue_position(oid, run_id)
    return {"run_id": run_id, "queue_position": position or 0}


def _find_by_idempotency(oid: str, key: str) -> dict | None:
    for entry in store.read_index(oid):
        if entry.get("legacy"):
            continue
        request = store.read_request(oid, str(entry.get("run_id")))
        if request and request.get("idempotency_key") == key:
            return {**entry, "request_fingerprint": request.get("request_fingerprint"),
                    "input_fingerprint": request.get("input_fingerprint")}
    return None


def _find_duplicate_active(oid: str, request_fingerprint: str, rerun_of=None) -> dict | None:
    for entry in store.read_index(oid):
        if entry.get("legacy") or entry.get("rerun_of") != rerun_of or entry.get("status") not in contract.ACTIVE_STATUSES:
            continue
        request = store.read_request(oid, str(entry.get("run_id")))
        if request and request.get("request_fingerprint") == request_fingerprint:
            return entry
    return None


def create_run(oid: str, payload: dict) -> dict:
    _require_ontology(oid)
    provider = str(payload.get("provider") or "online").strip()
    if provider not in contract.PROVIDERS:
        raise UnprocessableError("模型提供方不支持，可选 online 或 ollama")
    mode = str(payload.get("mode") or "standard").strip()
    options = _parse_options(payload.get("options"), mode)
    claro_lang = _parse_claro_lang(payload.get("claro_lang"))
    base_uri = str(payload.get("base_uri") or "").strip()
    base_uri = draft_inputs.validate_base_uri(base_uri) if base_uri else draft_inputs.default_base_uri(oid)
    decisions = parse_decisions(payload.get("decisions"))
    parent_run_id = str(payload.get("parent_run_id") or "").strip() or None
    idempotency_key = str(payload.get("idempotency_key") or "").strip()[:128]

    has_new_inputs = bool(payload.get("input_id") or payload.get("cqs_file") or (payload.get("cqs_text") or "").strip()
                          or payload.get("aux_files"))
    parent_request = None
    parent_status = None
    if parent_run_id:
        if not store.valid_run_id(parent_run_id):
            raise UnprocessableError("父任务标识不正确")
        parent_status = store.read_status(oid, parent_run_id)
        if not parent_status:
            raise NotFoundError("父任务不存在")
        if parent_status.get("legacy"):
            raise UnprocessableError("旧版任务不支持作为修改稿来源")
        parent_request = store.read_request(oid, parent_run_id)
        if not parent_request:
            raise UnprocessableError("父任务缺少输入记录，无法生成修改稿")

    exclusion_submission = revisions.prepare_submission(
        raw=payload.get("exclusions"), parent_run_id=parent_run_id,
        has_new_inputs=has_new_inputs, parent_snapshot=parent_status,
        parent_request=parent_request)
    exclusions = revisions.effective_exclusions(exclusion_submission["exclusions"])

    if decisions and (not parent_request or has_new_inputs):
        raise UnprocessableError("请基于原稿复核，修改问题后需重新生成")
    if parent_request and not has_new_inputs:
        decisions = _bind_reviews(parent_status, decisions, parent_request.get("decisions") or [])
        if not payload.get("claro_lang"):
            claro_lang = contract.effective_claro_lang(parent_request.get("claro_lang"))
        if not str(payload.get("base_uri") or "").strip():
            base_uri = parent_request.get("base_uri") or base_uri
        parsed = {
            "questions": parent_request.get("questions") or [],
            "warnings": parent_request.get("warnings") or [],
            "aux": parent_request.get("aux") or {},
            "aux_info": parent_request.get("aux_info") or {},
            "source": parent_request.get("source") or {},
            "stored_files": parent_request.get("files") or [],
            "base_uri": base_uri,
            "originals": None,
        }
        parent_originals = _parent_originals(oid, parent_run_id)
        if parent_originals is None:
            raise UnprocessableError("父任务原件缺失，请重新上传问题与业务参考资料")
        parsed["originals"] = parent_originals
        parsed["input_fingerprint"] = draft_inputs.compute_input_fingerprint(
            parsed["questions"], parsed.get("aux") or {}, base_uri)
    elif payload.get("input_id"):
        parsed = draft_snapshots.restore(oid, payload, base_uri)
    else:
        parsed = draft_inputs.build_inputs({**payload, "base_uri": base_uri})
        if parent_request and not payload.get("aux_files"):
            parsed["aux"] = parent_request.get("aux") or {}
            parsed["aux_info"] = parent_request.get("aux_info") or {}
            parsed["input_fingerprint"] = draft_inputs.compute_input_fingerprint(
                parsed["questions"], parsed.get("aux") or {}, base_uri)
        parsed["originals"] = stored_originals(payload)
        if parent_request and not payload.get("aux_files"):
            parsed["originals"] = parsed["originals"] + [
                item for item in (_parent_originals(oid, parent_run_id) or [])
                if item["category"] != "questions"
            ]

    submitted_fp = str(payload.get("input_fingerprint") or "").strip()
    if submitted_fp and submitted_fp != parsed["input_fingerprint"]:
        raise UnprocessableError("输入内容与预检时不一致或已变更，请重新预检后再提交")

    request_fingerprint = _request_fingerprint(
        oid, parsed["input_fingerprint"], provider=provider, mode=mode, options=options,
        claro_lang=claro_lang, base_uri=base_uri, parent_run_id=parent_run_id,
        decisions=decisions, exclusions=exclusions)

    result = _persist_and_enqueue(
        oid, parsed, provider=provider, mode=mode, options=options, claro_lang=claro_lang,
        base_uri=base_uri, parent_run_id=parent_run_id, rerun_of=None, decisions=decisions,
        idempotency_key=idempotency_key, payload=payload, request_fingerprint=request_fingerprint,
        name=payload.get("name"), exclusions=exclusions)
    return result


def _parent_originals(oid: str, parent_run_id: str) -> list[dict] | None:
    manifest = store.read_input_manifest(oid, parent_run_id)
    files = manifest.get("files") or []
    originals = []
    for item in files:
        path = store.stored_input_path(oid, parent_run_id, str(item.get("stored_name") or ""))
        if not fs.exists(path):
            return None
        originals.append({"category": item.get("category"), "filename": item.get("filename"),
                          "size": len((fs.read_text_if_exists(path) or "").encode("utf-8")),
                          "text": fs.read_text(path)})
    return originals or None


# ─── 重跑、取消、删除 ─────────────────────────────────────────────────────────


def rerun(oid: str, run_id: str, payload: dict | None = None) -> dict:
    _require_ontology(oid)
    payload = payload or {}
    old_status = store.read_status(oid, run_id)
    if not old_status:
        raise NotFoundError("初稿任务不存在")
    if old_status.get("legacy"):
        raise UnprocessableError("旧版任务不支持重新生成")
    if old_status.get("status") in contract.ACTIVE_STATUSES:
        raise ResourceConflictError("任务仍在排队或运行中，完成或取消后再重新生成")
    request = store.read_request(oid, run_id)
    if not request:
        raise UnprocessableError("任务缺少输入记录，无法重新生成")
    provider = request.get("provider") or "online"
    mode = request.get("mode") or "standard"
    options = _parse_options(request.get("options") or {}, mode)
    claro_lang = contract.effective_claro_lang(request.get("claro_lang"))
    base_uri = request.get("base_uri") or draft_inputs.default_base_uri(oid)
    decisions = list(request.get("decisions") or [])
    exclusions = revisions.effective_exclusions(request.get("exclusions") or [])
    parent_run_id = request.get("parent_run_id")
    idempotency_key = str(payload.get("idempotency_key") or "").strip()[:128]
    parsed = {
        "questions": request.get("questions") or [],
        "warnings": request.get("warnings") or [],
        "aux": request.get("aux") or {}, "aux_info": request.get("aux_info") or {},
        "source": request.get("source") or {}, "stored_files": request.get("files") or [],
        "base_uri": base_uri,
    }
    originals = _parent_originals(oid, run_id)
    if originals is None:
        raise UnprocessableError("原任务原件缺失，请重新上传后生成")
    parsed["originals"] = originals
    parsed["input_fingerprint"] = draft_inputs.compute_input_fingerprint(
        parsed["questions"], parsed.get("aux") or {}, base_uri)
    draft_model.public_model_config(provider)
    request_fingerprint = _request_fingerprint(
        oid, parsed["input_fingerprint"], provider=provider, mode=mode, options=options,
        claro_lang=claro_lang, base_uri=base_uri, parent_run_id=parent_run_id,
        decisions=decisions, exclusions=exclusions)
    parent_name = store.display_draft_name(
        request.get("name"), request.get("topic"), request.get("created_at"), run_id)
    inherited_name = f"{parent_name} · 修改稿"[:store.DRAFT_NAME_MAX]
    result = _persist_and_enqueue(
        oid, parsed, provider=provider, mode=mode, options=options, claro_lang=claro_lang,
        base_uri=base_uri, parent_run_id=parent_run_id, rerun_of=run_id, decisions=decisions,
        idempotency_key=idempotency_key, payload={}, request_fingerprint=request_fingerprint,
        name=inherited_name, exclusions=exclusions)
    return result


def cancel_run(oid: str, run_id: str) -> dict:
    _require_ontology(oid)
    status = store.read_status(oid, run_id)
    if not status:
        raise NotFoundError("初稿任务不存在")
    if status.get("status") in contract.TERMINAL_STATUSES:
        return get_run(oid, run_id)
    if status.get("legacy"):
        raise UnprocessableError("旧版任务不支持取消")
    with fs.publication_lock(store.drafts_root(oid)):
        status = store.read_status(oid, run_id)
        if not status or status.get("status") in contract.TERMINAL_STATUSES:
            return get_run(oid, run_id)
        if status.get("status") == "queued":
            queue.drop_pending(oid, run_id)
            queue.finalize_local_cancel(oid, run_id, status)
            return get_run(oid, run_id)
        store.write_status(oid, run_id, {**status, "cancel_requested": True})
    # 运行中：通知引擎取消；工作区不存在或引擎不可用时本地落盘取消终态
    try:
        result = engine_client.cancel(run_id)
    except DomainError:
        result = None
        if queue.is_running(oid, run_id):
            snapshot = get_run(oid, run_id)
            snapshot["cancel_requested"] = True
            return snapshot
    if result is None:
        queue.finalize_local_cancel(oid, run_id, status)
        return get_run(oid, run_id)
    if result.get("status") == "cancelled":
        # 引擎已落取消终态：由队列 worker 同步归档；若 worker 未在跑则直接落盘
        current = store.read_status(oid, run_id) or status
        if current.get("status") not in contract.TERMINAL_STATUSES and not queue.is_running(oid, run_id):
            queue.finalize_local_cancel(oid, run_id, current)
        return get_run(oid, run_id)
    snapshot = _copy(status)
    snapshot["cancel_requested"] = True
    snapshot["queue_position"] = None
    return snapshot


@store.with_read_root
def rename_run(oid: str, run_id: str, raw_name) -> dict:
    """为已完成的草稿命名/重命名；运行中或旧版任务禁止改名（与删除保护同口径）。"""
    _require_ontology(oid)
    if not store.valid_run_id(run_id):
        raise NotFoundError("初稿任务不存在")
    name = store.validate_draft_name(raw_name)
    root = store.ensure_root(oid)
    with fs.publication_lock(root):
        status = store.read_status(oid, run_id)
        if not status:
            raise NotFoundError("初稿任务不存在")
        if status.get("status") in contract.ACTIVE_STATUSES:
            raise ResourceConflictError("任务仍在排队或运行中，完成后再修改草稿名")
        if status.get("legacy"):
            raise UnprocessableError("旧版初稿不支持重命名")
        request = store.read_request(oid, run_id) or {}
        display = store.display_draft_name(
            name, status.get("topic") or request.get("topic"),
            status.get("created_at") or request.get("created_at") or "", run_id)
        status = {**status, "name": name, "display_name": display,
                  "updated_at": store.now_iso()}
        if request:
            store.write_request(oid, run_id, {**request, "name": name})
        store.write_status(oid, run_id, status)
        store.refresh_index_entry(oid, run_id)
    return {"run_id": run_id, "name": name, "display_name": display}


def delete_run(oid: str, run_id: str) -> dict:
    _require_ontology(oid)
    status = store.read_status(oid, run_id)
    if not status:
        raise NotFoundError("初稿任务不存在")
    if status.get("status") in contract.ACTIVE_STATUSES:
        raise ResourceConflictError("任务仍在排队或运行中，不能删除")
    if status.get("legacy"):
        fs.delete_file(store.legacy_file(oid, run_id))
        store.remove_from_index(oid, run_id)
        return {"run_id": run_id, "deleted": True}
    queue.drop_pending(oid, run_id)
    fs.delete_tree(store.run_dir(oid, run_id))
    store.remove_from_index(oid, run_id)
    try:
        if engine_client.configured():
            engine_client.delete(run_id)
    except DomainError:
        pass
    return {"run_id": run_id, "deleted": True}


# ─── 改名/删除保护 ────────────────────────────────────────────────────────────


def guard_ontology_active(oid: str) -> None:
    active = store.active_runs_for_ontology(oid)
    if active:
        raise ResourceConflictError("该本体存在排队或运行中的 AI 初稿任务，请等待完成或取消后再操作")


def guard_scenario_active(scenario_name: str) -> None:
    active = store.active_runs_for_scenario(scenario_name)
    if active:
        raise ResourceConflictError("该场景下存在排队或运行中的 AI 初稿任务，请等待完成或取消后再操作")
