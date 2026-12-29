"""引擎内部接口测试：健康检查、执行、快照、事件、文件、取消、删除与工作区保护。"""
import time

import pytest
from fastapi.testclient import TestClient

import contract
from app import config, main


class FakeTask:
    def done(self):
        return False


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_ROOT", tmp_path / "ws")
    monkeypatch.setattr(config, "THEMIS_ENABLED", True)
    main._active.clear()
    main._locks.clear()
    main._health_cache.update(ts=0.0, data=None)
    with TestClient(main.app) as test_client:
        yield test_client
    main._active.clear()
    main._locks.clear()
    main._health_cache.update(ts=0.0, data=None)


def _wait(client, run_id, predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        data = client.get(f"/internal/runs/{run_id}/snapshot").json()
        if predicate(data):
            return data
        time.sleep(0.02)
    raise AssertionError("等待任务快照超时")


def _payload(run_id="run-a"):
    return {"run_id": run_id, "base_uri": "https://example.org/x#", "mode": "standard",
            "provider": "online", "model": "mock", "questions": [], "options": {},
            "model_config": {"base_url": "http://127.0.0.1:9", "api_key": ""}}


def test_internal_health_reports_six_tools(client, monkeypatch):
    monkeypatch.setattr(main, "_image_available", lambda image: True)
    monkeypatch.setattr(main, "_oops_ready",
                        lambda: {"available": True, "mode": "service", "detail": ""})
    data = client.get("/internal/health").json()
    assert data["ok"] is True and data["engine"] == "ready"
    assert set(data["tools"]) == set(contract.TOOL_KEYS)
    assert all(info["available"] for info in data["tools"].values())
    assert data["tools"]["themis_test"]["available"] is True


def test_internal_health_reports_unavailable_themis(client, monkeypatch):
    monkeypatch.setattr(main, "_image_available", lambda image: False)
    monkeypatch.setattr(main, "_oops_ready",
                        lambda: {"available": False, "mode": "container", "detail": "镜像不可用"})
    data = client.get("/internal/health").json()
    assert data["ok"] is True
    assert data["tools"]["hermit_consistency"]["available"] is False
    assert data["tools"]["themis_test"]["available"] is False
    assert data["tools"]["oops_scan"]["available"] is False
    assert data["tools"]["syntax_check"]["available"] is True


def test_execute_snapshot_events_files_and_delete(client, monkeypatch):
    async def fake_workflow(ctx):
        ws = ctx.ws
        ws.emit("input", "run.started", "test", "running", "started")
        ws.write_text("draft.owl", "<rdf:RDF/>")
        ws.write_text("draft.ttl", "@prefix : <https://example.org/x#> .")
        ws.write_text("report.md", "# report")
        ws.write_json("status.json", {
            "run_id": ctx.run_id, "status": "succeeded", "delivery_status": "passed_auto",
            "last_event_id": ws.last_seq, "summary": "完成",
        })

    monkeypatch.setattr(main, "run_workflow", fake_workflow)
    payload = _payload()
    created = client.post("/internal/runs/run-a/execute", json=payload)
    assert created.status_code == 202
    assert created.json()["started"] is True
    snap = _wait(client, "run-a",
                 lambda d: d["snapshot"].get("status") == "succeeded" and not d["active"])
    assert snap["snapshot"]["delivery_status"] == "passed_auto"
    events = client.get("/internal/runs/run-a/events", params={"after": 0}).json()
    assert events["events"][0]["type"] == "run.started"
    assert events["last_event_id"] >= 1 and events["active"] is False
    files = client.get("/internal/runs/run-a/files").json()["files"]
    assert {f["name"] for f in files} == {"draft.owl", "draft.ttl", "report.md"}
    assert client.get("/internal/runs/run-a/files/draft.owl").text == "<rdf:RDF/>"
    assert client.get("/internal/runs/run-a/files/answer.json").status_code == 404
    again = client.post("/internal/runs/run-a/execute", json=payload).json()
    assert again["started"] is False and again["status"] == "succeeded"
    assert client.delete("/internal/runs/run-a").json()["deleted"] is True
    assert client.get("/internal/runs/run-a/snapshot").status_code == 404
    assert client.post("/internal/runs/bad$id/execute", json=payload).status_code == 400
    assert client.post("/internal/runs/run-z/execute", content=b"not-json",
                       headers={"content-type": "application/json"}).status_code == 422


def test_active_run_blocks_execute_and_delete(client):
    ws = main._workspace("run-x")
    ws.write_json("status.json", {"run_id": "run-x", "status": "running"})
    main._active["run-x"] = FakeTask()
    try:
        again = client.post("/internal/runs/run-x/execute", json=_payload("run-x")).json()
        assert again["started"] is False and again["active"] is True
        blocked = client.delete("/internal/runs/run-x")
        assert blocked.status_code == 409 and blocked.json()["code"] == 409
    finally:
        main._active.pop("run-x", None)


def test_cancel_queued_and_terminal_workspaces(client):
    ws = main._workspace("run-q")
    ws.write_json("status.json", {"run_id": "run-q", "status": "queued",
                                  "stages": [], "questions": []})
    resp = client.post("/internal/runs/run-q/cancel").json()
    assert resp["status"] == "cancelled" and resp["active"] is False
    snap = client.get("/internal/runs/run-q/snapshot").json()["snapshot"]
    assert snap["status"] == "cancelled" and snap["downloadable"] is False
    report = client.get("/internal/runs/run-q/files/report.md")
    assert report.status_code == 200 and "# AI 初稿报告" in report.text
    second = client.post("/internal/runs/run-q/cancel").json()
    assert second["status"] == "cancelled" and second["active"] is False
    assert client.post("/internal/runs/missing/cancel").status_code == 404


def test_cancel_active_run_returns_cancelling(client):
    ws = main._workspace("run-c")
    ws.write_json("status.json", {"run_id": "run-c", "status": "running"})
    main._active["run-c"] = FakeTask()
    try:
        resp = client.post("/internal/runs/run-c/cancel").json()
        assert resp["status"] == "cancelling" and resp["active"] is True
        assert ws.exists("cancel.flag")
    finally:
        main._active.pop("run-c", None)


def test_snapshot_stale_running_workspace_cancels_directly(client):
    ws = main._workspace("run-stale")
    ws.write_json("status.json", {"run_id": "run-stale", "status": "running",
                                  "stages": [], "questions": []})
    resp = client.post("/internal/runs/run-stale/cancel").json()
    assert resp["status"] == "cancelled" and resp["active"] is False
    assert client.get("/internal/runs/run-stale/snapshot").json()["snapshot"]["status"] == "cancelled"
