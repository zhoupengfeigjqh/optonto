"""AI 初稿边界与异常路径测试（引擎客户端、模型提供方、执行载荷、本地终态、路由兼容输入）。"""
import json

import pytest
import httpx
from fastapi.testclient import TestClient

from errors import (
    DomainError, NotConfiguredError, NotFoundError, ServiceUnavailableError,
    UnprocessableError, UpstreamUnavailableError,
)
from repositories import fs_store as fs
from services import (
    ai_draft, ai_draft_local as local, draft_engine_client as engine_client,
    draft_inputs, draft_model, draft_store as store,
)
from services.ai_draft_payload import build_payload
from services.draft_contract import contract
from tests.test_ai_draft import BASE, _write_run, client, env  # noqa: F401


# ─── 引擎内部客户端（不发起真实网络）────────────────────────────────────────


class _FakeResponse:
    def __init__(self, status_code=200, data=None, text=""):
        self.status_code = status_code
        self._data = data if data is not None else {}
        self.text = text

    def json(self):
        return self._data


class _FakeClient:
    def __init__(self, response=None, error=None):
        self.response = response or _FakeResponse()
        self.error = error
        self.calls = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def request(self, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if self.error is not None:
            raise self.error
        return self.response


def _patch_client(monkeypatch, fake):
    monkeypatch.setattr(engine_client.httpx, "Client", lambda **kwargs: fake)


def test_engine_client_unconfigured(monkeypatch):
    monkeypatch.delenv("AI_DRAFT_URL", raising=False)
    assert engine_client.base_url() == ""
    assert engine_client.configured() is False
    with pytest.raises(NotConfiguredError):
        engine_client._client()
    info = engine_client.health()
    assert info["configured"] is False and info["ok"] is False


def test_engine_client_success_paths(monkeypatch):
    monkeypatch.setenv("AI_DRAFT_URL", "http://engine:8010/")
    assert engine_client.base_url() == "http://engine:8010"
    responses = [
        _FakeResponse(200, {"ok": True, "configured": False}),
        _FakeResponse(200, {"run_id": "r1", "started": True}),
        _FakeResponse(200, {"snapshot": {"status": "running"}, "active": True}),
        _FakeResponse(200, {"events": [], "last_event_id": 0}),
        _FakeResponse(200, {"status": "cancelling"}),
        _FakeResponse(200, {"files": [{"name": "report.md", "size": 1}]}),
        _FakeResponse(200, None, text="draft"),
        _FakeResponse(200, {"deleted": True}),
    ]
    fake = _FakeClient()
    calls = []

    def factory(**kwargs):
        calls.append(kwargs)
        fake.response = responses.pop(0)
        return fake
    monkeypatch.setattr(engine_client.httpx, "Client", factory)
    assert engine_client.health()["configured"] is True
    assert engine_client.execute("r1", {"x": 1})["started"] is True
    assert engine_client.snapshot("r1")["active"] is True
    assert engine_client.events("r1", after=3)["last_event_id"] == 0
    assert engine_client.cancel("r1")["status"] == "cancelling"
    assert engine_client.list_files("r1") == [{"name": "report.md", "size": 1}]
    assert engine_client.read_file("r1", "report.md") == "draft"
    assert engine_client.delete("r1") is True
    methods = [(m, p) for m, p, _ in fake.calls]
    assert ("GET", "/internal/health") in methods
    assert ("DELETE", "/internal/runs/r1") in methods
    events_call = [kwargs for method, path, kwargs in fake.calls if path.endswith("/events")][0]
    assert events_call["params"] == {"after": 3}


def test_engine_client_not_found_and_errors(monkeypatch):
    monkeypatch.setenv("AI_DRAFT_URL", "http://engine:8010")
    _patch_client(monkeypatch, _FakeClient(_FakeResponse(404, {"detail": "缺失"})))
    assert engine_client.snapshot("r1") is None
    assert engine_client.events("r1") is None
    assert engine_client.cancel("r1") is None
    assert engine_client.list_files("r1") == []
    assert engine_client.read_file("r1", "report.md") is None
    assert engine_client.delete("r1") is False

    _patch_client(monkeypatch, _FakeClient(_FakeResponse(500)))
    with pytest.raises(ServiceUnavailableError):
        engine_client.execute("r1", {})
    _patch_client(monkeypatch, _FakeClient(_FakeResponse(409)))
    with pytest.raises(ServiceUnavailableError):
        engine_client.execute("r1", {})
    _patch_client(monkeypatch, _FakeClient(error=httpx.ReadTimeout("t")))
    with pytest.raises(ServiceUnavailableError):
        engine_client.execute("r1", {})
    _patch_client(monkeypatch, _FakeClient(error=httpx.ConnectError("c")))
    with pytest.raises(UpstreamUnavailableError):
        engine_client.execute("r1", {})
    info = engine_client.health()
    assert info["configured"] is True and info["ok"] is False


# ─── 模型提供方解析与状态 ────────────────────────────────────────────────────


def test_draft_model_ollama_status(monkeypatch):
    monkeypatch.delenv("AI_DRAFT_OLLAMA_URL", raising=False)
    monkeypatch.delenv("AI_DRAFT_OLLAMA_MODEL", raising=False)
    assert draft_model.ollama_status()["available"] is False
    assert draft_model._ollama() == ("", "")
    monkeypatch.setenv("AI_DRAFT_OLLAMA_URL", "ftp://bad")
    monkeypatch.setenv("AI_DRAFT_OLLAMA_MODEL", "qwen")
    assert draft_model.ollama_status()["available"] is False
    monkeypatch.setenv("AI_DRAFT_OLLAMA_URL", "http://ollama:11434/")
    assert draft_model.ollama_status() == {"available": True, "model": "qwen", "detail": ""}
    assert draft_model.resolve_provider("ollama") == {
        "provider": "ollama", "model": "qwen", "base_url": "http://ollama:11434", "api_key": ""}
    assert draft_model.public_model_config("ollama") == {"provider": "ollama", "model": "qwen"}


def test_draft_model_online_and_invalid(monkeypatch):
    cfg = draft_model.read_model_config.__globals__["ModelConfig"](
        model="m1", key_env="TEST_AI_DRAFT_KEY", base_url="https://llm.example")
    monkeypatch.setattr(draft_model, "read_model_config", lambda: cfg)
    monkeypatch.delenv("TEST_AI_DRAFT_KEY", raising=False)
    assert draft_model.online_status()["available"] is False
    with pytest.raises(NotConfiguredError):
        draft_model.resolve_provider("online")
    with pytest.raises(NotConfiguredError):
        draft_model.public_model_config("online")
    monkeypatch.setenv("TEST_AI_DRAFT_KEY", "secret")
    assert draft_model.online_status()["available"] is True
    resolved = draft_model.resolve_provider("online")
    assert resolved == {"provider": "online", "model": "m1", "base_url": "https://llm.example",
                        "api_key": "secret"}
    assert draft_model.public_model_config("online") == {"provider": "online", "model": "m1"}
    assert draft_model.available() == {"online": "m1"}

    def broken():
        raise NotConfiguredError("缺少配置")
    monkeypatch.setattr(draft_model, "read_model_config", broken)
    assert draft_model.online_status() == {"available": False, "model": "", "detail": "缺少配置"}
    with pytest.raises(NotConfiguredError):
        draft_model.resolve_provider("unknown")
    monkeypatch.setenv("AI_DRAFT_OLLAMA_URL", "")
    monkeypatch.setenv("AI_DRAFT_OLLAMA_MODEL", "")
    with pytest.raises(NotConfiguredError):
        draft_model.resolve_provider("ollama")
    with pytest.raises(NotConfiguredError):
        draft_model.public_model_config("ollama")
    status = draft_model.availability_status()
    assert status["providers"] == list(contract.PROVIDERS)


# ─── 执行载荷与父任务复用 ────────────────────────────────────────────────────


def test_build_payload_reuses_parent_files(env, monkeypatch):
    monkeypatch.setattr(draft_model, "resolve_provider", lambda provider: {
        "provider": provider, "model": "m", "base_url": "http://llm", "api_key": "k"})
    _write_run("demo", "parent1", {"status": "succeeded", "delivery_status": "pending_review"},
               {"atoms.json": "[]", "cq_terms.json": "{}"})
    request = {
        "provider": "online", "base_uri": "https://example.org/o#", "mode": "fast",
        "options": {"atomic": True}, "questions": [{"id": "CQ1", "text": "订单？"}],
        "aux": {"doc": "说明"}, "files": [{"filename": "a.txt"}],
        "decisions": [{"rule_id": "r1"}], "parent_run_id": "parent1",
        "input_fingerprint": "fp",
    }
    assert not build_payload("demo", "run-x", request, resume=True)["reuse"]
    from services.ai_draft_payload import REUSE_FILES
    files = {name: "{}" for name in REUSE_FILES}
    _write_run("demo", "parent1", {"status": "succeeded"}, files)
    request = {**store.read_request("demo", "parent1"), "parent_run_id": "parent1",
               "aux_info": {"doc": {"files": ["a.txt"]}}}
    changed = dict(request, input_fingerprint="changed")
    assert not build_payload("demo", "run-x", changed, resume=False)["reuse"]
    payload = build_payload("demo", "run-x", request, resume=True)
    assert payload["model_config"] == {"base_url": "http://llm", "api_key": "k"}
    assert payload["aux_info"]["doc"]["files"] == ["a.txt"] and payload["resume"] is True
    assert payload["reuse"]["source_run_id"] == "parent1"
    assert payload["reuse"]["files"] == files
    upgraded = dict(request, atomize_version="claro-full-v2")
    assert not build_payload("demo", "run-new", upgraded, resume=False)["reuse"]
    # 父任务标识非法或无复用产物时不带 reuse 段
    bad = build_payload("demo", "run-y", {"parent_run_id": "../bad"}, resume=False)
    assert bad["reuse"] == {} and bad["provider"] == "online" and bad["mode"] == "standard"
    _write_run("demo", "parent2", {"status": "succeeded"}, {})
    empty = build_payload("demo", "run-z", {"parent_run_id": "parent2"}, resume=False)
    assert empty["reuse"] == {}


# ─── 本地终态落盘与诊断报告 ──────────────────────────────────────────────────


def test_local_stage_and_report():
    assert local.stage_skip({"status": "finish"}, "x")["status"] == "finish"
    skipped = local.stage_skip({"status": "wait"}, "任务已取消")
    assert skipped["status"] == "skip" and skipped["detail"] == "任务已取消"
    snapshot = {
        "run_id": "r1", "status": "failed", "provider": "online", "model": "m", "mode": "fast",
        "questions": [{"id": "CQ1", "text": "订单？"}],
        "stages": [{"key": "input", "status": "finish", "detail": "解析"},
                   {"key": "terms", "status": "wait"}],
    }
    report = local.diagnostic_report(snapshot, "未完成", {"code": "engine_failed", "message": "崩溃"})
    assert "诊断报告" in report and "失败原因：崩溃" in report and "订单？" in report
    assert "输入解析" not in report or "input" not in report
    assert local.default_stages()[0]["key"] == contract.STAGE_KEYS[0]


def test_local_cancel_branches(env):
    _write_run("demo", "rc1", {"status": "running", "stages": [
        {"key": "input", "status": "finish"}, {"key": "terms", "status": "process"}]})
    result = local.finalize_local_cancel("demo", "rc1", {})
    assert result["status"] == "cancelled" and result["delivery_status"] is None
    assert result["stages"][0]["status"] == "finish" and result["stages"][1]["status"] == "skip"
    assert result["artifacts"][0]["name"] == "report.md"
    report = fs.read_text(store.run_dir("demo", "rc1") / "report.md")
    assert result["artifacts"][0]["size"] == len(report.encode("utf-8"))
    again = local.finalize_local_cancel("demo", "rc1", {})
    assert again["status"] == "cancelled" and again["finished_at"] == result["finished_at"]
    _write_run("demo", "rc2", {"status": "succeeded", "delivery_status": "passed_auto"})
    untouched = local.finalize_local_cancel("demo", "rc2", {})
    assert untouched["status"] == "succeeded"
    _write_run("demo", "rc3", {"status": "running"})  # 无阶段列表时补默认阶段
    blank = local.finalize_local_cancel("demo", "rc3", {})
    assert len(blank["stages"]) == len(contract.STAGE_KEYS)


def test_local_failed_branches(env):
    _write_run("demo", "rf1", {"status": "running", "stages": [
        {"key": "input", "status": "finish"}, {"key": "terms", "status": "process"},
        {"key": "axioms", "status": "wait"}]})
    failed = local.finalize_local_failed("demo", "rf1", {}, "queue_failed", "协调异常")
    assert failed["status"] == "failed" and failed["error"]["code"] == "queue_failed"
    assert [s["status"] for s in failed["stages"]] == ["finish", "error", "skip"]
    assert "诊断" in fs.read_text(store.run_dir("demo", "rf1") / "report.md")
    terminal = local.finalize_local_failed("demo", "rf1", {}, "other", "再次失败")
    assert terminal["error"]["code"] == "queue_failed"


# ─── 路由兼容输入与旧接口 ────────────────────────────────────────────────────


def test_router_json_and_form_errors(client, env):
    ok = client.post(f"{BASE}/precheck", json={"cqs_text": "订单？", "context": "背景资料"})
    assert ok.status_code == 200
    assert ok.json()["aux"]["doc"]["files"] == ["context.txt"]
    bad_json = client.post(f"{BASE}/precheck", content=b"{",
                           headers={"Content-Type": "application/json"})
    assert bad_json.status_code == 422
    non_dict = client.post(f"{BASE}/precheck", json=["订单？"])
    assert non_dict.status_code == 422
    bad_form = client.post(f"{BASE}/precheck", content=b"not-a-form",
                           headers={"Content-Type": "multipart/form-data; boundary=bad"})
    assert bad_form.status_code == 422
    empty_files = client.post(f"{BASE}/precheck", data={"cqs_text": "订单？"}, files={
        "cqs": ("empty.txt", b"", "text/plain"),
        "aux_doc": ("empty.txt", b"", "text/plain"),
    })
    assert empty_files.status_code == 200 and empty_files.json()["questions"][0]["text"] == "订单？"


def test_router_rerun_body_variants_and_cursor(client, env):
    rid = ai_draft.create_run("demo", {"cqs_text": "订单可以排产吗？"})["run_id"]
    _write_run("demo", rid, {"status": "succeeded", "delivery_status": "pending_review"},
               {"report.md": "# 报告"})
    first = client.post(f"{BASE}/runs/{rid}/rerun", json={"idempotency_key": "rk-1"})
    assert first.status_code == 202
    again = client.post(f"{BASE}/runs/{rid}/rerun", json={"idempotency_key": "rk-1"})
    assert again.json()["run_id"] == first.json()["run_id"] and again.json().get("duplicate")
    bad_json = client.post(f"{BASE}/runs/{rid}/rerun", content=b"{",
                           headers={"Content-Type": "application/json", "Idempotency-Key": "rk-2"})
    assert bad_json.status_code == 202
    non_dict = client.post(f"{BASE}/runs/{rid}/rerun", json=[1],
                           headers={"Idempotency-Key": "rk-3"})
    assert non_dict.status_code == 202
    listed = client.get(f"{BASE}/runs/{rid}/events", params={"last_event_id": "abc"})
    assert listed.status_code == 200
    # 旧版任务：事件游标直接跳到其已记录的最后序号
    legacy = {"ontology_id": "demo", "run_id": "old-sse", "provider": "online", "model": "m",
              "timestamp": 5, "created": "2026-01-01T00:00:00Z", "questions": ["订单？"],
              "status": "succeeded", "last_event_id": 4, "report": {}}
    fs.write_json(env / "ai_drafts" / "old-sse.json", legacy)
    legacy_events = client.get(f"{BASE}/runs/old-sse/events", headers={"Last-Event-ID": "1"})
    assert legacy_events.status_code == 200 and "data: " not in legacy_events.text


def test_router_preview_input_compat(client, env):
    doc = client.post(f"{BASE}/inputs/doc", files={"file": ("术语.txt", "订单：业务单据".encode(), "text/plain")})
    assert doc.status_code == 200 and "业务单据" in doc.json()["text"]
    questions = client.post(f"{BASE}/inputs/questions",
                            files={"file": ("q.txt", "订单可以排产吗？".encode(), "text/plain")})
    assert questions.status_code == 200 and questions.json()["text"].startswith("订单")
    assert client.post(f"{BASE}/inputs/unknown",
                       files={"file": ("a.txt", b"x", "text/plain")}).status_code == 422
    big = client.post(f"{BASE}/inputs/doc",
                      files={"file": ("big.txt", b"x" * (contract.MAX_FILE_BYTES + 1), "text/plain")})
    assert big.status_code == 422


# ─── 读侧服务边界 ────────────────────────────────────────────────────────────


def test_views_boundaries(client, env):
    with pytest.raises(UnprocessableError):
        ai_draft.preview_aux("demo", "unknown", "a.txt", b"x")
    with pytest.raises(NotFoundError):
        ai_draft.get_run("demo", "../escape")
    originals = ai_draft.stored_originals(
        {"cqs_file": ("q.txt", "订单？".encode()), "aux_files": [
            {"category": "doc", "filename": "d.txt", "bytes": "说明".encode()}]})
    assert [item["category"] for item in originals] == ["questions", "doc"]

    _write_run("demo", "rv1", {"status": "succeeded", "delivery_status": "pending_review",
                               "questions": [{"id": "CQ1", "text": "订单？", "rules": [
                                   {"rule_id": "r1", "question_id": "CQ1", "kind": "cardinality",
                                    "choices": ["optional", "required"], "status": "pending"}]}]},
               {"draft.owl": "<owl/>"})
    # 附件清单中的原件缺失 → need_reupload 列表
    manifest = store.read_input_manifest("demo", "rv1")
    assert manifest == {"files": []}
    store.write_inputs("demo", "rv1", [{"category": "questions", "filename": "q.txt",
                                        "size": 3, "text": "订单？"}], {"run_id": "rv1"})
    fs.delete_file(store.stored_input_path("demo", "rv1", "questions_1_q.txt"))
    editable = ai_draft.editable_input("demo", "rv1")
    assert editable["need_reupload"][0]["filename"] == "q.txt"
    assert editable["rules"][0]["rule_id"] == "r1" and editable["rules"][0]["choice_labels"]
    # 缺少 request 记录 → 不可编辑
    fs.delete_file(store.run_dir("demo", "rv1") / "request.json")
    with pytest.raises(UnprocessableError):
        ai_draft.editable_input("demo", "rv1")
    assert ai_draft.get_run("demo", "rv1")["run_id"] == "rv1"
    with pytest.raises(NotFoundError):
        ai_draft.file_content("demo", "rv1", "draft.ttl")
    fs.delete_file(store.run_dir("demo", "rv1") / "draft.owl")
    with pytest.raises(NotFoundError):
        ai_draft.file_content("demo", "rv1", "draft.owl")
    with pytest.raises(NotFoundError):
        ai_draft.download_zip("demo", "rv1")  # 缺 draft.owl / draft.ttl
    fs.write_json(env / "ai_drafts" / "old-zip.json", {
        "ontology_id": "demo", "run_id": "old-zip", "status": "succeeded", "questions": []})
    with pytest.raises(UnprocessableError):
        ai_draft.download_zip("demo", "old-zip")
    with pytest.raises(NotFoundError):
        ai_draft.get_run("demo", "missing-run")


def test_edited_input_reuses_only_atom_candidates(env, monkeypatch):
    monkeypatch.setattr(draft_model, "resolve_provider", lambda provider: {
        "provider": provider, "model": "m", "base_url": "http://llm", "api_key": "k"})
    _write_run("demo", "source1", {"status": "succeeded"}, {
        "atoms.json": '{"input_keys":{"CQ1":"key"},"atoms":[{"cq_id":"CQ1","text":"order"}]}',
        "cq_terms.json": '{"candidates":["old"]}'})
    payload = build_payload("demo", "new1", {"atom_source_id": "source1"}, resume=False)
    assert payload["previous_atoms"]["input_keys"] == {"CQ1": "key"}
    assert not payload["reuse"] and not payload["parent_run_id"] and not payload["aux"]
