"""AI 初稿队列协调与服务层分支测试（重试、恢复、取消、删除保护与队列生命周期）。"""
import asyncio
import json
from pathlib import Path

import pytest

from errors import (
    DomainError, NotConfiguredError, NotFoundError, ResourceConflictError,
    UnprocessableError, UpstreamUnavailableError,
)
from repositories import fs_store as fs
from services import (
    ai_draft, ai_draft_queue as queue, draft_engine_client as engine_client,
    draft_store as store,
)
from tests.test_ai_draft import _write_run, env  # noqa: F401


class _NoSleep:
    calls = 0

    def __init__(self, loop=None):
        self.loop = loop

    async def __call__(self, _seconds):
        _NoSleep.calls += 1


def _reset_queue():
    queue._pending.clear()
    queue._current = None
    queue._wake = None
    queue._loop = None
    queue._tasks.clear()


def _engine_down(*_args, **_kwargs):
    raise UpstreamUnavailableError("AI 初稿引擎服务", "http://engine")


# ─── 参数与服务写侧分支 ──────────────────────────────────────────────────────


def test_parse_options_and_decisions_edges():
    with pytest.raises(UnprocessableError):
        ai_draft.parse_decisions('{"a": 1}')
    with pytest.raises(UnprocessableError):
        ai_draft.parse_decisions([1])
    with pytest.raises(UnprocessableError):
        ai_draft.parse_decisions([{"question_id": "CQ1", "question_fingerprint": "f",
                                   "choice": "optional"}])
    with pytest.raises(UnprocessableError):
        ai_draft.parse_decisions([{"rule_id": "r", "question_id": "CQ1",
                                   "question_fingerprint": "f", "choice": "optional",
                                   "supplement": "x" * 1001}])
    deduped = ai_draft.parse_decisions([
        {"rule_id": "r", "question_id": "CQ1", "question_fingerprint": "f", "choice": "required"},
        {"rule_id": "r", "question_id": "CQ1", "question_fingerprint": "f", "choice": "required"},
    ])
    assert len(deduped) == 1 and deduped[0]["choice"] == "required"
    assert ai_draft.parse_decisions({}) == []
    with pytest.raises(UnprocessableError):
        ai_draft._parse_options({"unknown_key": True}, "standard")
    with pytest.raises(UnprocessableError):
        ai_draft._parse_options({"atomic": "yes"}, "custom")
    with pytest.raises(UnprocessableError):
        ai_draft._parse_options('["x"]', "standard")


def test_create_run_parent_errors_and_reuse(env, monkeypatch):
    with pytest.raises(UnprocessableError):
        ai_draft.create_run("demo", {"cqs_text": "订单？", "parent_run_id": "../bad"})
    fs.write_json(env / "ai_drafts" / "old-parent.json", {
        "ontology_id": "demo", "run_id": "old-parent", "status": "succeeded", "questions": []})
    with pytest.raises(UnprocessableError):
        ai_draft.create_run("demo", {"cqs_text": "订单？", "parent_run_id": "old-parent"})
    _write_run("demo", "parent-noreq", {"status": "succeeded", "delivery_status": "pending_review"})
    fs.delete_file(store.run_dir("demo", "parent-noreq") / "request.json")
    with pytest.raises(UnprocessableError):
        ai_draft.create_run("demo", {"parent_run_id": "parent-noreq"})
    parent = ai_draft.create_run("demo", {
        "cqs_text": "订单可以排产吗？", "aux_files": [
            {"category": "doc", "filename": "d.txt", "bytes": "业务说明".encode()}]})
    prun = parent["run_id"]
    manifest = store.read_input_manifest("demo", prun)
    stored_doc = [f["stored_name"] for f in manifest["files"] if f["category"] == "doc"][0]
    saved = fs.read_text(store.stored_input_path("demo", prun, stored_doc))
    fs.delete_file(store.stored_input_path("demo", prun, stored_doc))
    with pytest.raises(UnprocessableError):
        ai_draft.create_run("demo", {"parent_run_id": prun})
    fs.write_text(store.stored_input_path("demo", prun, stored_doc), saved)
    child = ai_draft.create_run("demo", {"cqs_text": "设备故障有什么影响？", "parent_run_id": prun})
    child_req = store.read_request("demo", child["run_id"])
    assert "业务说明" in child_req["aux"]["doc"]
    child_manifest = store.read_input_manifest("demo", child["run_id"])
    assert {f["category"] for f in child_manifest["files"]} == {"questions", "doc"}
    queue.drop_pending("demo", prun)
    queue.drop_pending("demo", child["run_id"])


def test_rerun_errors_and_duplicate_active(env):
    with pytest.raises(NotFoundError):
        ai_draft.rerun("demo", "missing-run", {})
    fs.write_json(env / "ai_drafts" / "old-rerun.json", {
        "ontology_id": "demo", "run_id": "old-rerun", "status": "succeeded", "questions": []})
    with pytest.raises(UnprocessableError):
        ai_draft.rerun("demo", "old-rerun", {})
    _write_run("demo", "rerun-noreq", {"status": "succeeded"})
    fs.delete_file(store.run_dir("demo", "rerun-noreq") / "request.json")
    with pytest.raises(UnprocessableError):
        ai_draft.rerun("demo", "rerun-noreq", {})
    _write_run("demo", "rerun-noinput", {"status": "succeeded"})
    with pytest.raises(UnprocessableError):
        ai_draft.rerun("demo", "rerun-noinput", {})
    rid = ai_draft.create_run("demo", {"cqs_text": "订单可以排产吗？"})["run_id"]
    _write_run("demo", rid, {"status": "succeeded", "delivery_status": "pending_review"},
               {"report.md": "# 报告"})
    first = ai_draft.rerun("demo", rid, {"idempotency_key": "rerun-dup"})
    again = ai_draft.rerun("demo", rid, {})
    assert again["duplicate"] and again["run_id"] == first["run_id"]
    queue.drop_pending("demo", first["run_id"])


def test_cancel_run_branches(env, monkeypatch):
    with pytest.raises(NotFoundError):
        ai_draft.cancel_run("demo", "missing-run")
    _write_run("demo", "ctrl-ok", {"status": "succeeded", "delivery_status": "passed_auto"})
    assert ai_draft.cancel_run("demo", "ctrl-ok")["status"] == "succeeded"
    fs.write_json(env / "ai_drafts" / "old-cancel.json", {
        "ontology_id": "demo", "run_id": "old-cancel", "status": "running", "questions": []})
    with pytest.raises(UnprocessableError):
        ai_draft.cancel_run("demo", "old-cancel")

    _write_run("demo", "ctrl-run1", {"status": "running"})
    monkeypatch.setattr(engine_client, "cancel", lambda run_id: {"status": "cancelling"})
    pending = ai_draft.cancel_run("demo", "ctrl-run1")
    assert pending["cancel_requested"] is True and pending["queue_position"] is None

    _write_run("demo", "ctrl-run2", {"status": "running"})
    monkeypatch.setattr(engine_client, "cancel", lambda run_id: {"status": "cancelled"})
    assert ai_draft.cancel_run("demo", "ctrl-run2")["status"] == "cancelled"

    _write_run("demo", "ctrl-run3", {"status": "running"})
    monkeypatch.setattr(engine_client, "cancel", _engine_down)
    assert ai_draft.cancel_run("demo", "ctrl-run3")["status"] == "cancelled"

    _write_run("demo", "ctrl-run4", {"status": "running"})
    monkeypatch.setattr(queue, "is_running", lambda oid, rid: True)
    running = ai_draft.cancel_run("demo", "ctrl-run4")
    assert running["cancel_requested"] is True
    assert store.read_status("demo", "ctrl-run4")["cancel_requested"] is True
    monkeypatch.setattr(queue, "is_running", queue.is_running)


def test_delete_and_guards(env, monkeypatch):
    with pytest.raises(NotFoundError):
        ai_draft.delete_run("demo", "missing-run")
    fs.write_json(env / "ai_drafts" / "old-del.json", {
        "ontology_id": "demo", "run_id": "old-del", "status": "succeeded", "questions": []})
    assert ai_draft.delete_run("demo", "old-del")["deleted"] is True
    _write_run("demo", "del-1", {"status": "succeeded", "delivery_status": "passed_auto"})
    monkeypatch.setattr(engine_client, "configured", lambda: True)
    monkeypatch.setattr(engine_client, "delete", _engine_down)
    assert ai_draft.delete_run("demo", "del-1")["deleted"] is True
    _write_run("demo", "del-2", {"status": "succeeded", "delivery_status": "passed_auto"})
    monkeypatch.setattr(engine_client, "configured", lambda: False)
    assert ai_draft.delete_run("demo", "del-2") is not None
    _write_run("demo", "del-active", {"status": "queued"})
    with pytest.raises(ResourceConflictError):
        ai_draft.delete_run("demo", "del-active")
    queue.drop_pending("demo", "del-active")
    assert ai_draft.guard_scenario_active("scenario-without-runs") is None
    monkeypatch.setattr(store, "active_runs_for_scenario", lambda name: [{"run_id": "x"}])
    with pytest.raises(ResourceConflictError):
        ai_draft.guard_scenario_active("s")


# ─── 队列基础与原语 ──────────────────────────────────────────────────────────


def test_queue_basics_and_wake():
    _reset_queue()
    queue._wake_worker()
    queue.enqueue("demo", "q1")
    queue.enqueue("demo", "q1")
    assert queue._pending == [("demo", "q1")]
    assert queue.queue_position("demo", "q1") == 1
    assert queue.queue_position("demo", "nope") is None
    assert queue.is_running("demo", "q1") is False
    assert queue.queue_snapshot()["queued"] == 1
    queue._current = ("demo", "c1")
    queue.enqueue("demo", "c1")
    assert queue._pending == [("demo", "q1")]
    assert queue.is_running("demo", "c1") is True
    assert queue.queue_snapshot()["current_run_id"] == "c1"
    assert queue.drop_pending("demo", "q1") is True
    assert queue.drop_pending("demo", "q1") is False

    class _FakeLoop:
        def __init__(self, running, raises=False):
            self._running, self._raises = running, raises

        def is_running(self):
            return self._running

        def call_soon_threadsafe(self, fn):
            if self._raises:
                raise RuntimeError("loop closed")
            fn()

    class _FakeWake:
        def __init__(self):
            self.called = False

        def set(self):
            self.called = True

    queue._wake, queue._loop = _FakeWake(), _FakeLoop(False)
    queue._wake_worker()
    assert queue._wake.called is False
    queue._loop = _FakeLoop(True, raises=True)
    queue._wake_worker()
    queue._loop = _FakeLoop(True)
    queue._wake_worker()
    assert queue._wake.called is True
    _reset_queue()


def test_queue_sync_helpers(env, monkeypatch):
    assert queue._status_key({"status": "running", "stages": [{"status": "process"}]})
    rows = [
        {"events": [{"seq": 1, "type": "a"}]},
        {"events": [{"seq": 2, "type": "b"}, {"seq": 3, "type": "c"}]},
        {"events": []},
        {"events": []},
    ]
    calls = []

    def events(run_id, after=0):
        calls.append(after)
        return rows.pop(0)
    monkeypatch.setattr(engine_client, "events", events)
    assert queue._sync_events("demo", "s1", 0, target=3) == 3
    assert calls == [0, 1, 3]

    _write_run("demo", "s2", {"status": "running"})
    state = {"first": True}

    def list_files(run_id):
        if state["first"]:
            state["first"] = False
            raise UpstreamUnavailableError("引擎", "http://engine")
        return [{"name": "inputs.txt"}, {"name": "report.md"}, {"name": "draft.owl"}]
    monkeypatch.setattr(engine_client, "list_files", list_files)
    queue._pull_artifacts("demo", "s2")
    assert not (store.run_dir("demo", "s2") / "draft.owl").exists()

    def read_file(run_id, name):
        if name == "report.md":
            raise UpstreamUnavailableError("引擎", "http://engine")
        return "<owl/>"
    monkeypatch.setattr(engine_client, "read_file", read_file)
    queue._pull_artifacts("demo", "s2")
    assert (store.run_dir("demo", "s2") / "draft.owl").read_text(encoding="utf-8") == "<owl/>"
    assert not (store.run_dir("demo", "s2") / "report.md").exists()
    assert not (store.run_dir("demo", "s2") / "inputs.txt").exists()


def test_queue_sync_events_stops_retrying_empty_target(env, monkeypatch):
    calls = []
    monkeypatch.setattr(engine_client, "events",
                        lambda run_id, after=0: calls.append(after) or {"events": []})
    monkeypatch.setattr(queue.time, "sleep", lambda _seconds: None)
    assert queue._sync_events("demo", "s-empty", 0, target=5) == 0
    assert calls == [0, 0, 0]


def test_queue_locks(env):
    first = queue._try_lock("demo", "lock-run")
    assert first is not None
    assert queue._try_lock("demo", "lock-run") is None
    first.release()
    second = queue._try_lock("demo", "lock-run")
    assert second is not None
    second.release()

    class _BadLock:
        def release(self):
            raise RuntimeError("already released")
    queue._RunLock(Path("x"), _BadLock()).release()


# ─── 引擎执行协调分支 ────────────────────────────────────────────────────────


def test_finalize_from_engine_branches(env, monkeypatch):
    _write_run("demo", "fin-cancel", {"status": "cancelled"})
    snapshot = {"run_id": "fin-cancel", "status": "succeeded", "delivery_status": "passed_auto"}
    asyncio.run(queue._finalize_from_engine(
        "demo", "fin-cancel", snapshot, {"topic": "订单"}, 0))
    assert store.read_status("demo", "fin-cancel")["status"] == "cancelled"

    _write_run("demo", "fin-ok", {"status": "queued"})
    monkeypatch.setattr(queue, "_sync_events", _engine_down)
    monkeypatch.setattr(queue, "_pull_artifacts", lambda oid, rid: (_ for _ in ()).throw(
        RuntimeError("同步失败")))
    asyncio.run(queue._finalize_from_engine(
        "demo", "fin-ok", {"run_id": "fin-ok", "status": "succeeded", "delivery_status": "pending_review",
                           "topic": "题目", "summary": "# 摘要"},
        {"topic": "题目", "created_at": "t", "timestamp": 2, "input_fingerprint": "fp"}, 7))
    final = store.read_status("demo", "fin-ok")
    assert final["status"] == "failed" and final["error"]["code"] == "archive_incomplete"
    assert final["downloadable"] is False


def test_execute_job_early_returns(env, monkeypatch):
    _reset_queue()
    monkeypatch.setattr(queue.asyncio, "sleep", _NoSleep())
    asyncio.run(queue._execute_job("demo", "no-such-run"))
    assert store.read_status("demo", "no-such-run") is None

    _write_run("demo", "term-job", {"status": "succeeded", "delivery_status": "passed_auto"})
    called = []
    monkeypatch.setattr(engine_client, "execute", lambda *a: called.append(1))
    asyncio.run(queue._execute_job("demo", "term-job"))
    assert called == []

    _write_run("demo", "mis-job", {"status": "queued"})
    request = store.read_request("demo", "mis-job")
    store.write_request("demo", "mis-job", {**request, "ontology_id": "other"})
    asyncio.run(queue._execute_job("demo", "mis-job"))
    assert called == [] and store.read_status("demo", "mis-job")["status"] == "queued"

    _write_run("demo", "nocfg-job", {"status": "queued"})
    monkeypatch.setattr(queue, "build_payload", lambda *a, **kw: (_ for _ in ()).throw(
        NotConfiguredError("模型未配置")))
    asyncio.run(queue._execute_job("demo", "nocfg-job"))
    failed = store.read_status("demo", "nocfg-job")
    assert failed["status"] == "failed" and failed["error"]["code"] == "not_configured"

    _write_run("demo", "down-job", {"status": "queued"})
    monkeypatch.setattr(queue, "build_payload", lambda *a, **kw: {"run_id": "down-job"})
    monkeypatch.setattr(engine_client, "execute", _engine_down)
    asyncio.run(queue._execute_job("demo", "down-job"))
    assert store.read_status("demo", "down-job")["error"]["code"] == "engine_unavailable"


def test_execute_job_cancel_heartbeat_and_workspace_lost(env, monkeypatch):
    _reset_queue()
    monkeypatch.setattr(queue.asyncio, "sleep", _NoSleep())
    monkeypatch.setattr(queue, "build_payload", lambda oid, rid, req, resume=False: {
        "run_id": rid, "resume": resume})

    _write_run("demo", "cxl-job", {"status": "queued"})

    def execute_cancel(run_id, payload):
        current = store.read_status("demo", run_id)
        store.write_status("demo", run_id, {**current, "status": "cancelled"})
        return {"started": True}
    monkeypatch.setattr(engine_client, "execute", execute_cancel)
    monkeypatch.setattr(engine_client, "cancel", _engine_down)
    asyncio.run(queue._execute_job("demo", "cxl-job"))
    assert store.read_status("demo", "cxl-job")["status"] == "cancelled"

    _write_run("demo", "lost-job", {"status": "queued"})
    execute_calls = []

    def execute_resume(run_id, payload):
        execute_calls.append(payload.get("resume", False))
        if len(execute_calls) > 1:
            raise UpstreamUnavailableError("引擎", "http://engine")
        return {"started": True}
    monkeypatch.setattr(engine_client, "execute", execute_resume)
    monkeypatch.setattr(engine_client, "events", lambda run_id, after=0: {"events": []})
    monkeypatch.setattr(engine_client, "snapshot", lambda run_id: None)
    asyncio.run(queue._execute_job("demo", "lost-job"))
    lost = store.read_status("demo", "lost-job")
    assert lost["status"] == "failed" and lost["error"]["code"] == "engine_workspace_lost"
    assert execute_calls == [False]

    _write_run("demo", "hb-job", {"status": "queued"})
    hb_execute = []

    def execute_hb(run_id, payload):
        hb_execute.append(payload.get("resume", False))
        if len(hb_execute) > 1:
            raise UpstreamUnavailableError("引擎", "http://engine")
        return {"started": True}
    monkeypatch.setattr(engine_client, "execute", execute_hb)
    monkeypatch.setattr(engine_client, "events", lambda run_id, after=0: {"events": []})
    monkeypatch.setattr(engine_client, "snapshot", _engine_down)
    asyncio.run(queue._execute_job("demo", "hb-job"))
    heartbeat = store.read_status("demo", "hb-job")
    assert heartbeat["status"] == "failed" and heartbeat["error"]["code"] == "engine_unavailable"
    assert hb_execute == [False]

    _write_run("demo", "empty-job", {"status": "queued"})
    snapshots = [
        {"snapshot": {}},
        {"snapshot": {}},
        {"snapshot": {"run_id": "empty-job", "status": "succeeded", "delivery_status": "passed_auto",
                      "last_event_id": 2, "stages": [], "checks": [], "questions": [],
                      "conclusion": "完成", "downloadable": True, "summary": "# 摘要", "artifacts": []},
         "active": False, "last_event_id": 2},
    ]
    monkeypatch.setattr(engine_client, "execute", lambda run_id, payload: {"started": True})
    monkeypatch.setattr(engine_client, "events", lambda run_id, after=0: {"events": []})
    monkeypatch.setattr(engine_client, "snapshot", lambda run_id: snapshots.pop(0))
    monkeypatch.setattr(engine_client, "list_files", lambda run_id: [])
    asyncio.run(queue._execute_job("demo", "empty-job"))
    assert store.read_status("demo", "empty-job")["error"]["code"] == "archive_incomplete"


# ─── 队列生命周期与恢复 ──────────────────────────────────────────────────────


def test_worker_loop_and_lifespan(env, monkeypatch):
    _reset_queue()
    monkeypatch.setattr(queue, "recover", lambda: 0)

    async def run_lifespan():
        async with queue.lifespan(None):
            assert queue._wake is not None and len(queue._tasks) == 1
    asyncio.run(run_lifespan())
    assert queue._wake is None and queue._tasks == []

    _write_run("demo", "worker-bad", {"status": "running"})
    _write_run("demo", "worker-ok", {"status": "running"})
    processed = []

    async def execute_job(oid, rid):
        processed.append(rid)
        if rid == "worker-bad":
            raise RuntimeError("协调异常")
    monkeypatch.setattr(queue, "_execute_job", execute_job)

    async def run_worker():
        queue._wake = asyncio.Event()
        queue._pending.extend([("demo", "worker-bad"), ("demo", "worker-ok")])
        task = asyncio.create_task(queue._worker())
        queue._wake.set()
        for _ in range(200):
            if not queue._pending and queue._current is None:
                break
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run_worker())
    assert processed == ["worker-bad", "worker-ok"]
    assert store.read_status("demo", "worker-bad")["error"]["code"] == "queue_failed"

    async def cancel_job(oid, rid):
        raise asyncio.CancelledError()
    monkeypatch.setattr(queue, "_execute_job", cancel_job)

    async def run_cancel():
        queue._wake = asyncio.Event()
        queue._pending.append(("demo", "worker-cancel"))
        task = asyncio.create_task(queue._worker())
        queue._wake.set()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run_cancel())
    _reset_queue()


def test_recover_swallows_scan_errors(monkeypatch):
    _reset_queue()
    from services import ontology_registry

    def boom(**_kwargs):
        raise RuntimeError("注册表不可用")
    monkeypatch.setattr(ontology_registry, "list_all_ontologies", boom)
    assert queue.recover() == 0

    monkeypatch.setattr(ontology_registry, "list_all_ontologies",
                        lambda **kw: [{"id": "demo"}])
    monkeypatch.setattr(store, "read_index", lambda oid: (_ for _ in ()).throw(
        RuntimeError("索引损坏")))
    assert queue.recover() == 0
    _reset_queue()


def test_resume_only_after_stale_snapshot(env, monkeypatch):
    _reset_queue()
    _write_run("demo", "stale", {"status": "running", "started_at": "t"})
    monkeypatch.setattr(queue.asyncio, "sleep", _NoSleep())
    monkeypatch.setattr(queue, "build_payload", lambda *a, **kw: {"resume": kw["resume"]})
    monkeypatch.setattr(engine_client, "events", lambda *a: {"events": []})
    attempts = []
    monkeypatch.setattr(engine_client, "execute", lambda rid, data: attempts.append(data["resume"]))
    monkeypatch.setattr(engine_client, "snapshot", lambda rid: {
        "snapshot": {"run_id": rid, "status": "running"}, "active": False})
    asyncio.run(queue._execute_job("demo", "stale"))
    assert attempts == [True, True]
    assert store.read_status("demo", "stale")["error"]["code"] == "engine_resume_failed"


def test_model_drift_prevents_dispatch(env, monkeypatch):
    _write_run("demo", "drift", {"status": "queued"})
    monkeypatch.setattr(queue, "build_payload", lambda *a, **kw: {"model": "changed"})
    monkeypatch.setattr(engine_client, "execute", lambda *a: pytest.fail("不应派发"))
    asyncio.run(queue._execute_job("demo", "drift"))
    assert store.read_status("demo", "drift")["error"]["code"] == "model_changed"


def test_parallel_create_same_key(env):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    barrier = Barrier(4)

    def submit(_):
        barrier.wait(timeout=5)
        return ai_draft.create_run("demo", {"cqs_text": "设备？", "idempotency_key": "same"})

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(submit, range(4)))
    assert len({row["run_id"] for row in rows}) == 1
    assert len(store.read_index("demo")) == 1
    assert sum(bool(row.get("duplicate")) for row in rows) == 3
