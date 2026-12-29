"""AI 初稿本地终态落盘（取消/失败）与诊断报告。

引擎不可达、排队中取消或心跳超时时，由 core 在归档目录直接写入终态与诊断报告，
保证与完成互斥（已取消/失败任务不再发布主产物）。
"""
from __future__ import annotations

from repositories import fs_store as fs
from services import draft_store as store
from services.draft_contract import contract


def stage_skip(stage: dict, detail: str) -> dict:
    if stage.get("status") in ("finish", "skip", "error"):
        return stage
    return {**stage, "status": "skip", "finished_at": store.now_iso(), "duration_ms": None,
            "detail": detail}


def diagnostic_report(snapshot: dict, note: str, error: dict | None) -> str:
    questions = snapshot.get("questions") or []
    lines = [
        "# AI 初稿报告（诊断）", "",
        f"- 任务：`{snapshot.get('run_id')}`",
        f"- 状态：{snapshot.get('status')}",
        f"- 模型：{contract.PROVIDER_LABELS.get(snapshot.get('provider', ''), snapshot.get('provider', ''))} · `{snapshot.get('model', '')}`",
        f"- 模式：{contract.MODE_LABELS.get(snapshot.get('mode', ''), snapshot.get('mode', ''))}",
        "",
        "## 结论与边界",
        note,
        "本报告为诊断报告；未完成全部校验，不构成任何通过结论。已保留输入、已完成阶段产物与事件，可重新运行。",
    ]
    if error:
        lines.append(f"失败原因：{error.get('message', '')}（错误码：{error.get('code', '')}）")
    if questions:
        lines += ["", "## 原题", ""]
        lines += [f"- {q.get('id', '')}：{q.get('text', '')}" for q in questions]
    lines += ["", "## 阶段执行情况", ""]
    for stage in snapshot.get("stages") or []:
        if stage.get("status") == "wait":
            continue
        lines.append(f"- {contract.STAGE_LABELS.get(stage.get('key'), stage.get('key'))}：{stage.get('status')}"
                     f"{' — ' + stage.get('detail', '') if stage.get('detail') else ''}")
    lines.append("")
    return "\n".join(lines)


def default_stages() -> list[dict]:
    return [{"key": key, "status": "wait", "started_at": None, "finished_at": None,
             "duration_ms": None, "detail": "", "warnings": [], "retries": 0,
             "reused_from": None, "outputs": []} for key in contract.STAGE_KEYS]


def finalize_local_cancel(oid: str, run_id: str, status: dict, note: str | None = None) -> dict:
    """排队中/引擎工作区缺失时本地落盘取消终态（与完成互斥）。"""
    current = store.read_status(oid, run_id) or status
    if current.get("status") in contract.TERMINAL_STATUSES and current.get("status") != "cancelled":
        return current
    if current.get("status") == "cancelled":
        return current
    stages = [stage_skip(s, "任务已取消") for s in (current.get("stages") or default_stages())]
    snapshot = {
        **current, "run_id": run_id, "ontology_id": oid, "status": "cancelled",
        "delivery_status": None, "flags": ["cancelled"], "conclusion": "任务已取消",
        "downloadable": False, "stage": None, "inflight": None,
        "stages": stages, "checks": current.get("checks") or [],
        "questions": current.get("questions") or [], "term_calls": current.get("term_calls") or [],
        "finished_at": store.now_iso(), "updated_at": store.now_iso(), "queue_position": None,
        "error": None, "artifacts": [],
    }
    message = note or "任务已取消，未生成初稿"
    store.append_synthetic_event(oid, run_id, "input", "run.cancelled", "AI初稿队列", "failed", message)
    fs.write_text(store.run_dir(oid, run_id) / "report.md",
                  diagnostic_report({**snapshot, "status": "cancelled"}, message, None))
    snapshot["artifacts"] = [{"name": "report.md", "size": len(message.encode("utf-8")),
                              "kind": "md", "deliverable": False, "available": False}]
    snapshot["last_event_id"] = store.last_event_seq(oid, run_id)
    store.write_status(oid, run_id, snapshot)
    store.refresh_index_entry(oid, run_id)
    return snapshot


def finalize_local_failed(oid: str, run_id: str, status: dict, code: str, message: str) -> dict:
    current = store.read_status(oid, run_id) or status
    if current.get("status") in contract.TERMINAL_STATUSES:
        return current
    stages = []
    for stage in current.get("stages") or default_stages():
        if stage.get("status") == "process":
            stages.append({**stage, "status": "error", "finished_at": store.now_iso(), "detail": message})
        elif stage.get("status") == "wait":
            stages.append({**stage, "status": "skip", "finished_at": store.now_iso(), "detail": "任务中断未执行"})
        else:
            stages.append(stage)
    error = {"code": code, "message": message}
    snapshot = {
        **current, "run_id": run_id, "ontology_id": oid, "status": "failed",
        "delivery_status": None, "flags": ["failed"], "conclusion": "运行失败",
        "downloadable": False, "stage": None, "inflight": None, "stages": stages,
        "finished_at": store.now_iso(), "updated_at": store.now_iso(), "queue_position": None,
        "error": error, "artifacts": [],
    }
    store.append_synthetic_event(oid, run_id, "package", "run.failed", "AI初稿队列", "failed",
                                 f"运行失败：{message}", data={"code": code})
    fs.write_text(store.run_dir(oid, run_id) / "report.md",
                  diagnostic_report(snapshot, "任务执行失败，仅提供诊断。", error))
    snapshot["artifacts"] = [{"name": "report.md", "size": len(message.encode("utf-8")),
                              "kind": "md", "deliverable": False, "available": False}]
    snapshot["last_event_id"] = store.last_event_seq(oid, run_id)
    store.write_status(oid, run_id, snapshot)
    store.refresh_index_entry(oid, run_id)
    return snapshot
