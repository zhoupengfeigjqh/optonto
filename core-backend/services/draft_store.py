"""AI 初稿任务归档存储（目录拼接、文件读写、索引与事件日志的唯一实现）。

布局（方案 §8）：`.data/onto_market/{场景}/{本体}/ai_drafts/`
- index.json：任务列表缓存，加锁原子更新，可由各任务快照重建；
- {run_id}/status.json：权威快照（由 core 从引擎工作区同步并补充队列/产物信息）；
- {run_id}/events.jsonl：单调递增事件记录；
- {run_id}/request.json：发起参数与规范化输入（不含密钥）；
- {run_id}/inputs/：经授权保留的原件与清单；
- {run_id}/draft.owl、draft.ttl、report.md、provenance.json 及各阶段产物；
- 历史平铺的 {run_id}.json 继续只读兼容，不再写入。
"""
from __future__ import annotations

from contextvars import ContextVar
from functools import wraps
import json
import re
from datetime import datetime
from pathlib import Path

from repositories import fs_store as fs
from services import ontology_registry
from services.draft_contract import contract
from services.ontology_versions import ontology_root

RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$")
ACTIVE = set(contract.ACTIVE_STATUSES)

# 草稿名口径（方案 B）：显式名称与派生展示名共用上限，指纹计算一律不含本字段
DRAFT_NAME_MAX = 60
DRAFT_NAME_TOPIC_MAX = 24


def _clean_text(value) -> str:
    """折叠控制字符与连续空白，保留其余可见字符（与存量本体引用 _clean 同口径）。"""
    text = "" if value is None else str(value)
    out: list[str] = []
    prev_space = False
    for ch in text:
        if ch in "\r\n\t":
            if not prev_space:
                out.append(" ")
                prev_space = True
            continue
        out.append(ch)
        prev_space = ch == " "
    return "".join(out).strip()


def validate_draft_name(raw) -> str:
    """显式草稿名校验：非空、不超过 60 字符；失败抛 InvalidInputError。"""
    from errors import InvalidInputError
    name = _clean_text(raw)
    if not name:
        raise InvalidInputError("草稿名不能为空")
    if len(name) > DRAFT_NAME_MAX:
        raise InvalidInputError(f"草稿名不能超过 {DRAFT_NAME_MAX} 个字符")
    return name


def _timestamp_label(created_at: str) -> str:
    text = str(created_at or "")
    if "T" in text:
        date_part, tail = text.split("T", 1)
        time_part = tail[:5]
    else:
        date_part, time_part = text[:10], text[11:16] if len(text) >= 16 else ""
    md = date_part[5:10] if len(date_part) >= 10 else ""
    return f"{md} {time_part}".strip() if (md or time_part) else ""


def derived_draft_name(topic, created_at, run_id) -> str:
    """无显式名时的派生展示名：首题片段 · 时间 · 短 run_id（保证同题重跑可区分）。"""
    parts = [
        _clean_text(topic)[:DRAFT_NAME_TOPIC_MAX],
        _timestamp_label(created_at),
        f"#{str(run_id or '')[-4:]}" if run_id else "",
    ]
    return " · ".join(p for p in parts if p)[:DRAFT_NAME_MAX] or "AI 初稿"


def resolve_draft_name(raw, topic, created_at, run_id) -> str:
    """创建时的草稿名：显式填写须合法，留空则使用派生默认名。"""
    cleaned = _clean_text(raw)
    if not cleaned:
        return derived_draft_name(topic, created_at, run_id)
    if len(cleaned) > DRAFT_NAME_MAX:
        from errors import InvalidInputError
        raise InvalidInputError(f"草稿名不能超过 {DRAFT_NAME_MAX} 个字符")
    return cleaned


def display_draft_name(name, topic, created_at, run_id) -> str:
    """展示名唯一计算入口：显式名优先，存量/空名回退到派生名。"""
    explicit = _clean_text(name)
    return explicit[:DRAFT_NAME_MAX] if explicit else derived_draft_name(topic, created_at, run_id)


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


def valid_run_id(run_id: str) -> bool:
    return bool(run_id) and bool(RUN_ID_RE.match(run_id)) and ".." not in run_id


_read_root = ContextVar("draft_read_root", default=None)


def with_read_root(fn):
    """一次同步查询只解析一次目录，不跨请求保留本体位置。"""
    @wraps(fn)
    def scoped(oid, *args, **kwargs):
        token = _read_root.set((oid, drafts_root(oid)))
        try:
            return fn(oid, *args, **kwargs)
        finally:
            _read_root.reset(token)
    return scoped


def drafts_root(oid: str) -> Path:
    root = _read_root.get()
    if root and root[0] == oid:
        return root[1]
    pair = ontology_registry.scenario_and_ontology_of(oid, include_pending=True)
    if not pair:
        from errors import NotFoundError
        raise NotFoundError("本体不存在")
    return ontology_root(*pair) / "ai_drafts"


def ensure_root(oid: str) -> Path:
    return fs.ensure_dir(drafts_root(oid))


def run_dir(oid: str, run_id: str) -> Path:
    return drafts_root(oid) / run_id


def legacy_file(oid: str, run_id: str) -> Path:
    return drafts_root(oid) / f"{run_id}.json"


# ─── 请求与输入 ──────────────────────────────────────────────────────────────


def write_request(oid: str, run_id: str, request: dict) -> None:
    fs.write_json(run_dir(oid, run_id) / "request.json", request)


def read_request(oid: str, run_id: str) -> dict | None:
    data = fs.read_json(run_dir(oid, run_id) / "request.json")
    return data if isinstance(data, dict) else None


def write_inputs(oid: str, run_id: str, files: list[dict], manifest: dict) -> None:
    """保存经授权保留的原件与清单；files 项含 category/filename/bytes。"""
    base = fs.ensure_dir(run_dir(oid, run_id) / "inputs")
    files_dir = fs.ensure_dir(base / "files")
    stored = []
    for index, item in enumerate(files, 1):
        safe = re.sub(r"[^A-Za-z0-9._\u4e00-\u9fff-]+", "_", Path(item["filename"]).name)[:80] or "file"
        stored_name = f"{item['category']}_{index}_{safe}"
        # 二进制原件按 UTF-8 文本保存即可满足重跑与可读性；解析失败的二进制不进入此处
        fs.write_text(files_dir / stored_name, item["text"])
        stored.append({"category": item["category"], "filename": item["filename"],
                       "stored_name": stored_name, "size": item["size"]})
    fs.write_json(base / "manifest.json", {**manifest, "files": stored})


def read_input_manifest(oid: str, run_id: str) -> dict:
    data = fs.read_json(run_dir(oid, run_id) / "inputs" / "manifest.json")
    return data if isinstance(data, dict) else {"files": []}


def stored_input_path(oid: str, run_id: str, stored_name: str) -> Path:
    if not stored_name or "/" in stored_name or "\\" in stored_name or ".." in stored_name:
        return run_dir(oid, run_id) / "inputs" / "files" / "__invalid__"
    return run_dir(oid, run_id) / "inputs" / "files" / stored_name


# ─── 状态快照 ────────────────────────────────────────────────────────────────


def write_status(oid: str, run_id: str, status: dict) -> None:
    fs.write_json(run_dir(oid, run_id) / "status.json", status)


def read_status(oid: str, run_id: str) -> dict | None:
    if not valid_run_id(run_id):
        return None
    raw = fs.read_json(run_dir(oid, run_id) / "status.json")
    if isinstance(raw, dict):
        return raw
    legacy = fs.read_json(legacy_file(oid, run_id))
    if isinstance(legacy, dict) and legacy.get("run_id") == run_id:
        return legacy_snapshot(legacy)
    return None


def legacy_snapshot(item: dict) -> dict:
    """旧版平铺任务只读兼容视图。"""
    questions = item.get("questions") or []
    status = item.get("status") or "succeeded"
    delivery = "passed_auto" if status == "succeeded" and item.get("downloadable") else None
    if status == "succeeded" and not delivery:
        delivery = "not_compliant"
    label = contract.DELIVERY_STATUSES.get(delivery, {}).get("label") if delivery else None
    conclusion = label or {"cancelled": "任务已取消", "failed": "运行失败",
                           "queued": "排队中", "running": "运行中"}.get(status, "旧版任务")
    return {
        "run_id": item.get("run_id"), "ontology_id": item.get("ontology_id"),
        "legacy": True, "status": status, "delivery_status": delivery,
        "conclusion": "旧版初稿（只读）：" + conclusion,
        "downloadable": False, "provider": item.get("provider"), "model": item.get("model"),
        "mode": "standard", "options": contract.DEFAULT_OPTIONS, "base_uri": "",
        "created_at": item.get("created") or "", "timestamp": item.get("timestamp") or 0,
        "finished_at": item.get("created") or "",
        "topic": questions[0] if questions else "",
        "name": "",
        "display_name": display_draft_name("", questions[0] if questions else "",
                                           item.get("created") or "", item.get("run_id") or ""),
        "questions": [{"id": f"CQ{i}", "original_id": f"CQ{i}", "line": i, "text": q,
                       "fingerprint": contract.question_fingerprint(q), "atoms": [], "terms": {},
                       "rules": [], "pending_items": [], "decision_text": "旧版任务无逐题确认记录",
                       "axioms_written": [], "candidates": [],
                       "coverage": {"state": "missing", "atoms": [], "missing_terms": [],
                                    "missing_relations": [], "summary": "旧版任务未提供覆盖评估"},
                       "effective_tests": {"count": 0, "passed": 0, "failed": 0,
                                           "state": "unverified", "summary": "旧版任务未提供逐题测试", "tests": []},
                       "statuses": {}, "verification_scope": "旧版任务仅保留历史记录"}
                      for i, q in enumerate(questions, 1)],
        "stages": [], "term_calls": [], "checks": [], "stats": {}, "artifacts": [],
        "events": [], "last_event_id": 0, "summary": "", "error": item.get("error"),
        "legacy_report": item.get("report") or {}, "parent_run_id": item.get("parent"),
        "input_fingerprint": "", "warnings": [],
    }


# ─── 事件日志 ────────────────────────────────────────────────────────────────


def read_events(oid: str, run_id: str, after: int = 0, limit: int | None = 5000) -> list[dict]:
    if not valid_run_id(run_id):
        return []
    path = run_dir(oid, run_id) / "events.jsonl"
    raw = fs.read_text_if_exists(path)
    if not raw:
        return []
    events: list[dict] = []
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        try:
            seq = int(event.get("seq") or 0)
        except (TypeError, ValueError):
            continue
        if seq > after:
            events.append(event)
            if limit is not None and len(events) >= limit:
                break
    return events


def last_event_seq(oid: str, run_id: str) -> int:
    if not valid_run_id(run_id):
        return 0
    path = run_dir(oid, run_id) / "events.jsonl"
    raw = fs.read_text_if_exists(path)
    last = 0
    for line in (raw or "").splitlines():
        try:
            last = max(last, int(json.loads(line).get("seq") or 0))
        except Exception:
            continue
    return last


def append_events(oid: str, run_id: str, events: list[dict]) -> None:
    path = run_dir(oid, run_id) / "events.jsonl"
    lines = "".join(json.dumps(event, ensure_ascii=False) + "\n" for event in events)
    if lines:
        fs.append_text(path, lines)


def append_synthetic_event(oid: str, run_id: str, stage: str, event_type: str, actor: str,
                           status: str, message: str, detail: str = "", data: dict | None = None) -> dict:
    event = {
        "seq": last_event_seq(oid, run_id) + 1, "ts": now_iso(), "stage": stage,
        "type": event_type, "actor": actor, "status": status, "message": message, "detail": detail,
    }
    if data:
        event["data"] = data
    append_events(oid, run_id, [event])
    return event


# ─── 索引 ────────────────────────────────────────────────────────────────────


def _entry(request: dict, status: dict, legacy: bool = False) -> dict:
    questions = status.get("questions") or []
    topic = request.get("topic") or (questions[0].get("text") if questions else "")
    if not topic:
        topic = (request.get("questions")[0].get("text") if request.get("questions") else "")
    run_id = status.get("run_id") or request.get("run_id")
    created_at = request.get("created_at") or status.get("created_at") or ""
    name = _clean_text(status.get("name") or request.get("name") or "")
    return {
        "run_id": run_id,
        "ontology_id": request.get("ontology_id") or status.get("ontology_id"),
        "topic": topic or "",
        "name": name,
        "display_name": display_draft_name(name, topic, created_at, run_id),
        "provider": status.get("provider") or request.get("provider") or "online",
        "model": status.get("model") or request.get("model") or "",
        "mode": status.get("mode") or request.get("mode") or "standard",
        "status": status.get("status") or "queued",
        "delivery_status": status.get("delivery_status"),
        "conclusion": status.get("conclusion") or "",
        "created_at": created_at,
        "timestamp": request.get("timestamp") or status.get("timestamp") or 0,
        "updated_at": status.get("updated_at") or request.get("created_at") or "",
        "finished_at": status.get("finished_at"),
        "question_count": len(questions) or len(request.get("questions") or []),
        "parent_run_id": status.get("parent_run_id") or request.get("parent_run_id"),
        "rerun_of": request.get("rerun_of"),
        "legacy": legacy,
    }


def _legacy_entry(item: dict) -> dict:
    questions = item.get("questions") or []
    status = item.get("status") or "succeeded"
    return {
        "run_id": item.get("run_id"), "ontology_id": item.get("ontology_id"),
        "topic": questions[0] if questions else "",
        "name": "",
        "display_name": display_draft_name("", questions[0] if questions else "",
                                           item.get("created") or "", item.get("run_id") or ""),
        "provider": item.get("provider") or "online", "model": item.get("model") or "",
        "mode": "standard", "status": status, "delivery_status": None,
        "conclusion": "旧版初稿（只读）", "created_at": item.get("created") or "",
        "timestamp": item.get("timestamp") or 0, "updated_at": item.get("created") or "",
        "finished_at": item.get("created"), "question_count": len(questions),
        "parent_run_id": item.get("parent"), "rerun_of": None, "legacy": True,
    }


def _scan_all(oid: str) -> list[dict]:
    root = drafts_root(oid)
    entries: list[dict] = []
    for path in fs.list_dir(root):
        if not path.is_dir() or path.name.startswith("."):
            continue
        request = fs.read_json(path / "request.json")
        status = fs.read_json(path / "status.json")
        if isinstance(request, dict) and isinstance(status, dict):
            entries.append(_entry(request, status))
        elif isinstance(status, dict):
            entries.append(_entry({"ontology_id": oid, "run_id": path.name}, status))
    for path in fs.list_files(root, "*.json"):
        if path.name == "index.json":
            continue
        item = fs.read_json(path)
        if isinstance(item, dict) and item.get("run_id") and item.get("ontology_id") == oid:
            entries.append(_legacy_entry(item))
    return sorted(entries, key=lambda e: (float(e.get("timestamp") or 0), e.get("created_at") or ""),
                  reverse=True)


def rebuild_index(oid: str) -> list[dict]:
    root = ensure_root(oid)
    entries = _scan_all(oid)
    with fs.publication_lock(root):
        fs.write_json(root / "index.json", {"version": 1, "updated_at": now_iso(), "runs": entries})
    return entries


def read_index(oid: str) -> list[dict]:
    root = drafts_root(oid)
    cached = fs.read_json(root / "index.json")
    if isinstance(cached, dict) and isinstance(cached.get("runs"), list):
        return cached["runs"]
    return rebuild_index(oid)


def upsert_index(oid: str, run_id: str, entry: dict | None = None) -> None:
    """加锁更新索引：entry 为空时从 request/status 重新构造并移除不存在任务。"""
    root = ensure_root(oid)
    with fs.publication_lock(root):
        cached = fs.read_json(root / "index.json")
        runs = cached["runs"] if isinstance(cached, dict) and isinstance(cached.get("runs"), list) else _scan_all(oid)
        runs = [r for r in runs if r.get("run_id") != run_id]
        if entry is not None:
            runs.append(entry)
        elif not entry:
            request = fs.read_json(run_dir(oid, run_id) / "request.json")
            status = fs.read_json(run_dir(oid, run_id) / "status.json")
            if isinstance(status, dict):
                runs.append(_entry(request if isinstance(request, dict) else {"ontology_id": oid, "run_id": run_id}, status))
        runs.sort(key=lambda e: (float(e.get("timestamp") or 0), e.get("created_at") or ""), reverse=True)
        fs.write_json(root / "index.json", {"version": 1, "updated_at": now_iso(), "runs": runs})


def refresh_index_entry(oid: str, run_id: str) -> None:
    upsert_index(oid, run_id, None)


def remove_from_index(oid: str, run_id: str) -> None:
    root = ensure_root(oid)
    with fs.publication_lock(root):
        cached = fs.read_json(root / "index.json")
        runs = cached["runs"] if isinstance(cached, dict) and isinstance(cached.get("runs"), list) else _scan_all(oid)
        runs = [r for r in runs if r.get("run_id") != run_id]
        fs.write_json(root / "index.json", {"version": 1, "updated_at": now_iso(), "runs": runs})


def active_runs_for_ontology(oid: str) -> list[dict]:
    try:
        entries = read_index(oid)
    except Exception:
        return []
    return [e for e in entries if e.get("status") in ACTIVE and not e.get("legacy")]


def active_runs_for_scenario(scenario_name: str) -> list[dict]:
    found = []
    for row in ontology_registry.list_all_ontologies(include_pending=True):
        if row.get("scenario_name") != scenario_name:
            continue
        for entry in active_runs_for_ontology(str(row.get("id"))):
            found.append({**entry, "scenario_name": scenario_name})
    return found
