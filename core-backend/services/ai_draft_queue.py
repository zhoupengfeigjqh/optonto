"""AI 初稿单执行队列与引擎执行协调（core 管理队列/归档，引擎只写自己的工作区）。

- 单执行队列：全局同时只运行一个任务，其余按提交顺序排队（queue_position 从 1 开始）；
- 每个任务执行期间轮询引擎快照与事件，实时同步到本体 `ai_drafts/{run_id}/` 归档；
- 服务重启后保留同一任务 ID：扫描归档中的排队/运行任务重新入队，运行中任务以 resume 让引擎
  从最近有效保存点继续（终态任务不得恢复；模型响应未保存的 inflight 由引擎标记中断原因）；
- 取消与完成以互斥状态为准：已取消任务不再发布结果。
"""
from __future__ import annotations

import asyncio
import json
import logging
import hashlib
import time
from contextlib import asynccontextmanager
from pathlib import Path

from filelock import FileLock, Timeout

from errors import DomainError, NotConfiguredError
from repositories import fs_store as fs
from services import draft_engine_client as engine_client, draft_store as store
from services.ai_draft_local import (  # noqa: F401  (finalize_local_cancel 供 ai_draft 经队列调用)
    finalize_local_cancel, finalize_local_failed,
)
from services.ai_draft_payload import build_payload
from services.draft_contract import contract

POLL_INTERVAL = 0.6
MAX_HEARTBEAT_ERRORS = 30

_pending: list[tuple[str, str]] = []
_current: tuple[str, str] | None = None
_wake: asyncio.Event | None = None
_loop: asyncio.AbstractEventLoop | None = None
_tasks: list[asyncio.Task] = []


# ─── 队列状态 ────────────────────────────────────────────────────────────────


def _wake_worker() -> None:
    if _wake is None:
        return
    if _loop and _loop.is_running():
        try:
            _loop.call_soon_threadsafe(_wake.set)
        except RuntimeError:
            pass


def enqueue(oid: str, run_id: str) -> None:
    job = (oid, run_id)
    if job != _current and job not in _pending:
        _pending.append(job)
    _wake_worker()


def drop_pending(oid: str, run_id: str) -> bool:
    job = (oid, run_id)
    if job in _pending:
        _pending.remove(job)
        return True
    return False


def queue_position(oid: str, run_id: str) -> int | None:
    job = (oid, run_id)
    if job in _pending:
        return _pending.index(job) + 1
    return None


def is_running(oid: str, run_id: str) -> bool:
    return _current == (oid, run_id)


def queue_snapshot() -> dict:
    return {
        "ready": True, "max_active": 1,
        "queued": len(_pending), "running": 1 if _current else 0,
        "pending_run_ids": [rid for _, rid in _pending],
        "current_run_id": _current[1] if _current else None,
    }


def _status_key(snapshot: dict) -> str:
    return json.dumps([
        snapshot.get("status"), snapshot.get("stage"), snapshot.get("last_event_id"),
        len(snapshot.get("checks") or []), len(snapshot.get("questions") or []),
        snapshot.get("delivery_status"), (snapshot.get("error") or {}).get("code"),
        [s.get("status") for s in snapshot.get("stages") or []],
    ], ensure_ascii=False)


def _sync_events(oid: str, run_id: str, archived_seq: int, target: int | None = None) -> int:
    empty = 0
    for _ in range(50):
        data = engine_client.events(run_id, archived_seq)
        rows = (data or {}).get("events") or []
        if not rows:
            # 引擎已无新事件但游标未达目标：短暂等待重试，避免无间隔连续请求
            if target is not None and archived_seq < target and empty < 2:
                empty += 1
                time.sleep(0.05)
                continue
            break
        empty = 0
        store.append_events(oid, run_id, rows)
        archived_seq = max(archived_seq, max(int(e.get("seq") or 0) for e in rows))
    return archived_seq


def _pull_artifacts(oid: str, run_id: str) -> dict[str, str]:
    hashes = {}
    try:
        listed = engine_client.list_files(run_id)
    except DomainError:
        listed = []
    for item in listed or []:
        name = item.get("name")
        if name not in contract.ARTIFACT_FILES:
            continue
        try:
            content = engine_client.read_file(run_id, name)
        except DomainError:
            content = None
        if content:
            raw = content.encode("utf-8")
            if item.get("size", len(raw)) != len(raw):
                continue
            fs.write_text(store.run_dir(oid, run_id) / name, content)
            hashes[name] = hashlib.sha256(raw).hexdigest()
    return hashes


def _archive_complete(oid: str, run_id: str, snapshot: dict, hashes: dict) -> bool:
    delivery = snapshot.get("delivery_status")
    if not delivery or not {"report.md", "provenance.json"}.issubset(hashes):
        return False
    provenance = fs.read_json(store.run_dir(oid, run_id) / "provenance.json")
    if not isinstance(provenance, dict) or provenance.get("run_id") != run_id:
        return False
    if provenance.get("delivery_status") != delivery:
        return False
    if not contract.delivery_downloadable(delivery):
        return True
    expected = provenance.get("final_files") or {}
    return all(name in hashes and hashes[name] == expected.get(name)
               for name in ("draft.owl", "draft.ttl"))


# ─── 单任务执行 ──────────────────────────────────────────────────────────────


class _RunLock:
    """同一 run 跨进程互斥执行锁；进程退出自动释放。"""

    def __init__(self, path: Path, lock: FileLock):
        self.path = path
        self.lock = lock

    def release(self) -> None:
        try:
            self.lock.release()
        except Exception:
            pass


def _try_lock(oid: str, run_id: str) -> _RunLock | None:
    path = store.run_dir(oid, run_id) / ".run.lock"
    fs.ensure_dir(path.parent)
    lock = FileLock(str(path), timeout=0)
    try:
        lock.acquire()
        return _RunLock(path, lock)
    except Timeout:
        return None


async def _finalize_from_engine(oid: str, run_id: str, snapshot: dict, request: dict,
                                archived_seq: int) -> None:
    target = int(snapshot.get("last_event_id") or 0)
    try:
        archived_seq = await asyncio.to_thread(_sync_events, oid, run_id, archived_seq, target)
    except DomainError:
        pass
    success = snapshot.get("status") == "succeeded"
    for attempt in range(3):
        existing = store.read_status(oid, run_id) or {}
        if existing.get("status") in contract.TERMINAL_STATUSES:
            return
        try:
            hashes = await asyncio.to_thread(_pull_artifacts, oid, run_id)
            if not success or _archive_complete(oid, run_id, snapshot, hashes):
                break
        except Exception:
            logging.exception("同步引擎产物失败：%s/%s", oid, run_id)
            if not success:
                break
        if attempt < 2:
            await asyncio.sleep(0.3 * (attempt + 1))
    else:
        finalize_local_failed(oid, run_id, existing, "archive_incomplete",
                              "引擎已完成，但归档缺件或内容校验失败，未开放下载")
        return
    existing = store.read_status(oid, run_id) or {}
    if existing.get("status") in contract.TERMINAL_STATUSES:
        return
    final = {
        **existing,
        **snapshot,
        **request_meta(oid, request, existing),
        "run_id": run_id, "ontology_id": oid, "legacy": False,
        "queue_position": None,
        "updated_at": store.now_iso(),
    }
    if final.get("last_event_id") is None:
        final["last_event_id"] = archived_seq
    with fs.publication_lock(store.drafts_root(oid)):
        current = store.read_status(oid, run_id) or {}
        if current.get("status") in contract.TERMINAL_STATUSES:
            return
        if current.get("cancel_requested"):
            finalize_local_cancel(oid, run_id, current)
            return
        store.write_status(oid, run_id, final)
        store.refresh_index_entry(oid, run_id)


async def _dispatch_payload(oid: str, run_id: str, request: dict, status: dict, resume: bool):
    try:
        payload = await asyncio.to_thread(build_payload, oid, run_id, request, resume=resume)
    except NotConfiguredError as error:
        finalize_local_failed(oid, run_id, status, "not_configured", str(error.detail))
        return None
    if request.get("model") and payload.get("model") and payload["model"] != request["model"]:
        finalize_local_failed(oid, run_id, status, "model_changed", "模型配置已变化，请核对后重新提交")
        return None
    return payload


async def _execute_job(oid: str, run_id: str) -> None:
    lock = _try_lock(oid, run_id)
    if lock is None:
        return
    try:
        status = store.read_status(oid, run_id)
        request = store.read_request(oid, run_id)
        if not status or not request:
            return
        if status.get("status") in contract.TERMINAL_STATUSES:
            store.refresh_index_entry(oid, run_id)
            return
        if request.get("ontology_id") and request.get("ontology_id") != oid:
            return
        resume = status.get("status") == "running"
        if not resume:
            payload = await _dispatch_payload(oid, run_id, request, status, False)
            if payload is None:
                return

        with fs.publication_lock(store.drafts_root(oid)):
            status = store.read_status(oid, run_id)
            if not status or status.get("status") in contract.TERMINAL_STATUSES:
                return
            if not resume:
                status = {**status, "status": "running", "started_at": store.now_iso(),
                          "stage": "input", "updated_at": store.now_iso()}
                store.write_status(oid, run_id, status)
                store.refresh_index_entry(oid, run_id)

        # core 重启后先观察原任务。失联或丢卷时不能盲目重发模型请求。
        started = resume
        last_error = ""
        for attempt in range(0 if resume else 3):
            current = store.read_status(oid, run_id) or {}
            if current.get("cancel_requested") or current.get("status") == "cancelled":
                finalize_local_cancel(oid, run_id, current)
                return
            try:
                await asyncio.to_thread(engine_client.execute, run_id, payload)
                started = True
                break
            except DomainError as error:
                last_error = str(error.detail)
                await asyncio.sleep(1.5)
        if not started:
            finalize_local_failed(oid, run_id, status, "engine_unavailable",
                                  f"AI 初稿引擎服务不可用：{last_error or '无法连接'}")
            return

        archived_seq = await asyncio.to_thread(store.last_event_seq, oid, run_id)
        last_key = ""
        inactive = resumes = 0
        errors = 0
        while True:
            # 本地已落盘取消（引擎工作区缺失时）：通知引擎并保持取消终态
            try:
                current_archive = await asyncio.to_thread(store.read_status, oid, run_id) or {}
            except Exception:
                current_archive = {}
            if current_archive.get("status") == "cancelled":
                try:
                    await asyncio.to_thread(engine_client.cancel, run_id)
                except DomainError:
                    pass
                return
            if current_archive.get("cancel_requested"):
                try:
                    result = await asyncio.to_thread(engine_client.cancel, run_id)
                except DomainError:
                    errors += 1
                    if errors >= MAX_HEARTBEAT_ERRORS:
                        finalize_local_cancel(oid, run_id, current_archive, "引擎不可达，本地停止接收结果")
                        return
                    await asyncio.sleep(1)
                    continue
                if not result or result.get("status") == "cancelled":
                    finalize_local_cancel(oid, run_id, current_archive)
                    return
            try:
                archived_seq = await asyncio.to_thread(_sync_events, oid, run_id, archived_seq)
                data = await asyncio.to_thread(engine_client.snapshot, run_id)
            except DomainError as error:
                errors += 1
                last_error = str(error.detail)
                if errors >= MAX_HEARTBEAT_ERRORS:
                    finalize_local_failed(oid, run_id, status, "engine_unavailable",
                                          f"AI 初稿引擎服务中断：{last_error}")
                    return
                await asyncio.sleep(1.0)
                continue
            if not data or not data.get("snapshot"):
                errors += 1
                if errors >= 20:
                    finalize_local_failed(oid, run_id, status, "engine_workspace_lost",
                                          "引擎工作区丢失，任务中断；请使用重新生成")
                    return
                await asyncio.sleep(1.0)
                continue
            errors = 0
            snapshot = data["snapshot"]
            if (not current_archive.get("cancel_requested")
                    and snapshot.get("status") in contract.ACTIVE_STATUSES
                    and data.get("active") is False):
                inactive += 1
                if inactive >= 3:
                    if resumes >= 2:
                        finalize_local_failed(oid, run_id, status, "engine_resume_failed",
                                              "引擎无法恢复保存点，请检查任务记录")
                        return
                    resumes += 1
                    inactive = 0
                    try:
                        recovery = await _dispatch_payload(oid, run_id, request, status, True)
                        if recovery is None:
                            return
                        await asyncio.to_thread(engine_client.execute, run_id, recovery)
                    except DomainError:
                        logging.warning("恢复任务失败：%s", run_id)
            else:
                inactive = 0
            key = _status_key(snapshot)
            if key != last_key and snapshot.get("status") not in contract.TERMINAL_STATUSES:
                merged = {
                    **request_meta(oid, request),
                    **snapshot,
                    "run_id": run_id, "ontology_id": oid, "legacy": False,
                    "queue_position": None, "updated_at": store.now_iso(),
                }
                with fs.publication_lock(store.drafts_root(oid)):
                    previous = store.read_status(oid, run_id) or {}
                    if previous.get("status") in contract.TERMINAL_STATUSES:
                        return
                    if previous.get("cancel_requested"):
                        merged["cancel_requested"] = True
                    store.write_status(oid, run_id, merged)
                last_key = key
            if snapshot.get("status") in contract.TERMINAL_STATUSES:
                await _finalize_from_engine(oid, run_id, snapshot, request, archived_seq)
                return
            await asyncio.sleep(POLL_INTERVAL)
    finally:
        lock.release()


def request_meta(oid: str, request: dict, existing: dict | None = None) -> dict:
    existing = existing or {}
    return {
        "run_id": request.get("run_id") or existing.get("run_id"), "ontology_id": oid,
        "topic": request.get("topic") or existing.get("topic") or "",
        "created_at": request.get("created_at") or existing.get("created_at") or "",
        "timestamp": request.get("timestamp") or existing.get("timestamp") or 0,
        "input_fingerprint": request.get("input_fingerprint") or existing.get("input_fingerprint") or "",
        "parent_run_id": request.get("parent_run_id", existing.get("parent_run_id")),
        "rerun_of": request.get("rerun_of", existing.get("rerun_of")),
        "warnings": request.get("warnings") or existing.get("warnings") or [],
        "legacy": False,
    }


async def _worker() -> None:
    global _current
    while True:
        await _wake.wait()
        _wake.clear()
        while _pending:
            oid, run_id = _pending.pop(0)
            _current = (oid, run_id)
            try:
                await _execute_job(oid, run_id)
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.exception("AI 初稿任务执行异常：%s/%s", oid, run_id)
                try:
                    status = store.read_status(oid, run_id) or {}
                    if status.get("status") not in contract.TERMINAL_STATUSES:
                        finalize_local_failed(oid, run_id, status, "queue_failed",
                                              "任务执行协调异常，请重新生成")
                except Exception:
                    logging.exception("写入失败终态异常：%s/%s", oid, run_id)
            finally:
                _current = None


def recover() -> int:
    """扫描所有本体的归档，把排队/运行中的任务重新入队（终态任务不恢复）。"""
    from services import ontology_registry
    jobs: list[tuple[float, str, str]] = []
    try:
        for row in ontology_registry.list_all_ontologies(include_pending=True):
            oid = str(row.get("id"))
            try:
                entries = store.read_index(oid)
            except Exception:
                continue
            for entry in entries:
                if entry.get("legacy") or entry.get("status") not in contract.ACTIVE_STATUSES:
                    continue
                jobs.append((float(entry.get("timestamp") or 0), oid, str(entry.get("run_id"))))
    except Exception:
        logging.exception("扫描待恢复 AI 初稿任务失败")
    jobs.sort(key=lambda item: item[0])
    for _, oid, run_id in jobs:
        enqueue(oid, run_id)
    return len(jobs)


async def _start() -> None:
    global _wake, _loop
    _loop = asyncio.get_running_loop()
    _wake = asyncio.Event()
    task = asyncio.create_task(_worker(), name="ai-draft-queue")
    _tasks.append(task)
    recover()


async def _stop() -> None:
    global _wake
    for task in _tasks:
        task.cancel()
    if _tasks:
        await asyncio.gather(*_tasks, return_exceptions=True)
    _tasks.clear()
    _wake = None


@asynccontextmanager
async def lifespan(_app):
    await _start()
    try:
        yield
    finally:
        await _stop()
