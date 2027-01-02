"""AI 初稿 core 服务与接口测试（正常/异常/边界；测试与存量后端测试树一致存于 tests/）。"""
import asyncio
import hashlib
import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from errors import (
    InvalidInputError, NotFoundError, PayloadTooLargeError, ResourceConflictError,
    UnprocessableError,
)
from routers.ai_draft import router
from services import (
    ai_draft, ai_draft_queue as queue, draft_engine_client as engine_client,
    draft_inputs, draft_model, draft_store as store,
)
from services.draft_contract import contract


@pytest.fixture()
def env(tmp_path, monkeypatch):
    root = tmp_path / "market" / "demo"
    monkeypatch.setattr(store, "ontology_root", lambda s, o: tmp_path / "market" / o)
    monkeypatch.setattr(store.ontology_registry, "scenario_and_ontology_of",
                        lambda oid, **kw: ("s", oid) if oid == "demo" else None)
    monkeypatch.setattr(store.ontology_registry, "list_all_ontologies",
                        lambda **kw: [{"id": "demo", "scenario_name": "s"}])
    monkeypatch.setattr(draft_model, "public_model_config",
                        lambda provider: {"provider": provider, "model": "mock-model"})
    monkeypatch.setattr(draft_model, "availability_status", lambda: {
        "online": {"available": True, "model": "mock-model", "detail": ""},
        "ollama": {"available": False, "model": "", "detail": "未配置"},
        "providers": ["online", "ollama"], "labels": contract.PROVIDER_LABELS,
    })
    monkeypatch.setattr(draft_model, "available", lambda: {"online": "mock-model"})
    queue._pending.clear()
    yield root
    queue._pending.clear()


@pytest.fixture()
def client():
    from errors import DomainError
    from fastapi.responses import JSONResponse
    app = FastAPI()

    @app.exception_handler(DomainError)
    async def _handle(_request, exc: DomainError):
        return JSONResponse(status_code=exc.status_code,
                            content={"code": exc.status_code, "message": str(exc.detail),
                                     "detail": str(exc.detail)})
    app.include_router(router)
    return TestClient(app)


BASE = "/api/ontologies/demo/ai-draft"


# ─── 输入解析与预检 ──────────────────────────────────────────────────────────


def test_parse_question_formats():
    questions, warnings = draft_inputs.parse_questions_text("# 注释\n订单可以排产吗？\n设备故障有什么影响？\n订单可以排产吗？")
    assert [q["id"] for q in questions] == ["CQ1", "CQ2"]
    assert questions[0]["line"] == 2 and warnings and "重复" in warnings[0]
    raw = json.dumps([{"id": "Q1", "value": "订单有哪些状态？"}, {"cq": "客户如何下单？"}]).encode()
    parsed, _ = draft_inputs.parse_question_file("qs.json", raw)
    assert [q["id"] for q in parsed] == ["Q1", "CQ2"]
    assert parsed[0]["original_id"] == "Q1"
    edited, _ = draft_inputs.parse_questions_text("[CQ:Q1] 订单有哪些状态？\nERP：交期如何定义？")
    assert edited[0] == parsed[0]
    assert edited[1]["text"] == "ERP：交期如何定义？"
    body = "id,value\n1,订单可以排产吗？\n2,客户有哪些？\n".encode()
    parsed, _ = draft_inputs.parse_question_file("qs.csv", body)
    assert [q["original_id"] for q in parsed] == ["1", "2"]
    assert parsed[0]["id"] == "CQ1"  # 非 ASCII 开头 → 生成内部 ID
    with pytest.raises(UnprocessableError):
        draft_inputs.parse_question_file("qs.xlsx", b"x")
    with pytest.raises(UnprocessableError):
        draft_inputs.parse_question_file("qs.json", b"{")
    with pytest.raises(UnprocessableError):
        draft_inputs.parse_questions_text("x" * 1001)
    with pytest.raises(UnprocessableError):
        draft_inputs.parse_questions_text("\n".join(f"问题{i}" for i in range(101)))


def test_limits_and_reference():
    with pytest.raises(PayloadTooLargeError):
        draft_inputs.build_inputs({"cqs_text": "订单？", "aux_files": [
            {"category": "doc", "filename": f"{i}.txt", "bytes": b"x"} for i in range(9)]})
    with pytest.raises(PayloadTooLargeError):
        draft_inputs.build_inputs({"cqs_text": "订单？", "aux_files": [
            {"category": "doc", "filename": "big.txt", "bytes": b"x" * (contract.MAX_FILE_BYTES + 1)}]})
    with pytest.raises(UnprocessableError):
        draft_inputs.build_inputs({"cqs_text": "订单？", "cqs_file": ("a.txt", b"x")})
    with pytest.raises(UnprocessableError):
        draft_inputs.build_inputs({})
    with pytest.raises(UnprocessableError):
        draft_inputs.build_inputs({"cqs_text": "订单？", "aux_files": [
            {"category": "glossary", "filename": "a.xlsx", "bytes": b"x"}]})
    rdf = b'''<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
      xmlns:owl="http://www.w3.org/2002/07/owl#" xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#">
      <owl:Class rdf:about="http://example.org/Order"><rdfs:label>\xe8\xae\xa2\xe5\x8d\x95</rdfs:label></owl:Class>
    </rdf:RDF>'''
    parsed = draft_inputs.build_inputs({"cqs_text": "订单？", "aux_files": [
        {"category": "reference", "filename": "ref.owl", "bytes": rdf}]})
    assert "Order" in parsed["aux"]["reference"]
    with pytest.raises(UnprocessableError):
        draft_inputs.parse_aux_file("reference", "bad.owl", b"<rdf:RDF><broken>")
    with pytest.raises(UnprocessableError, match="建模约束"):
        draft_inputs.build_inputs({"cqs_text": "订单？", "aux_files": [
            {"category": "constraints", "filename": "rules.txt", "bytes": b"x" * 7000}]})
    truncated = draft_inputs.build_inputs({"cqs_text": "订单？", "aux_files": [
        {"category": "doc", "filename": "d.txt", "bytes": b"a" * 17000}]})
    assert len(truncated["aux"]["doc"]) == contract.MAX_AUX_CHARS
    assert any("截断" in w for w in truncated["warnings"])
    with pytest.raises(UnprocessableError):
        draft_inputs.validate_base_uri("ftp://bad")


def test_precheck_endpoint(client, env):
    response = client.post(f"{BASE}/precheck", data={
        "cqs_text": "订单可以排产吗？\n设备故障有什么影响？", "base_uri": "https://example.org/o#"})
    assert response.status_code == 200
    data = response.json()
    assert [q["id"] for q in data["questions"]] == ["CQ1", "CQ2"]
    assert data["input_fingerprint"] and data["sendable"]["questions"][0]["text"].startswith("订单")
    assert "不会外发" in data["sendable"]["note"]
    files = {"cqs": ("q.txt", "订单可以排产吗？".encode(), "text/plain")}
    pre = client.post(f"{BASE}/precheck", files=files)
    assert pre.status_code == 200 and pre.json()["questions"][0]["id"] == "CQ1"
    bad = client.post(f"{BASE}/precheck", data={"cqs_text": "订单？"}, files={
        "aux_doc": ("a.exe", b"x", "application/octet-stream")})
    assert bad.status_code == 422
    assert client.post(f"{BASE}/precheck", data={"cqs_text": ""}).status_code == 422
    assert client.post("/api/ontologies/other/ai-draft/precheck", data={"cqs_text": "x"}).status_code == 404


# ─── 提交、历史、快照与幂等 ──────────────────────────────────────────────────


def test_submit_snapshot_cancel_delete_flow(client, env):
    files = {"cqs_text": "订单可以产生哪些排产任务？", "provider": "online"}
    created = client.post(f"{BASE}/runs", data=files, headers={"Idempotency-Key": "k1"})
    assert created.status_code == 202
    body = created.json()
    rid = body["run_id"]
    assert body["queue_position"] == 1
    snap = client.get(f"{BASE}/runs/{rid}").json()
    assert snap["status"] == "queued" and snap["delivery_status"] is None
    assert snap["queue_position"] == 1 and snap["artifact_status"]["allowed"] == []
    history = client.get(f"{BASE}/runs").json()
    assert history["runs"][0]["run_id"] == rid and history["runs"][0]["topic"].startswith("订单")
    assert "queue" not in history and "modes" not in history
    assert client.delete(f"{BASE}/runs/{rid}").status_code == 409
    editable = client.get(f"{BASE}/runs/{rid}/editable-input").json()
    assert editable["questions"][0]["text"].startswith("订单")
    assert editable["attachments"][0]["category"] == "questions"
    assert client.get(f"{BASE}/runs/{rid}/files/report.md").status_code == 404
    cancelled = client.post(f"{BASE}/runs/{rid}/cancel").json()
    assert cancelled["status"] == "cancelled"
    assert client.post(f"{BASE}/runs/{rid}/cancel").json()["status"] == "cancelled"
    assert client.get(f"{BASE}/runs/{rid}/files/report.md").status_code == 404
    assert client.get(f"{BASE}/runs/{rid}/download").status_code == 400
    assert client.delete(f"{BASE}/runs/{rid}").json()["deleted"] is True
    assert client.get(f"{BASE}/runs/{rid}").status_code == 404
    assert client.get(f"{BASE}/runs").json()["runs"] == []


def test_idempotency_and_fingerprint(client, env):
    data = {"cqs_text": "订单可以排产吗？", "idempotency_key": "same-key"}
    first = client.post(f"{BASE}/runs", data=data).json()
    second = client.post(f"{BASE}/runs", data=data).json()
    assert first["run_id"] == second["run_id"] and second.get("duplicate")
    conflict = client.post(f"{BASE}/runs", data={"cqs_text": "设备故障有什么影响？",
                                                 "idempotency_key": "same-key"})
    assert conflict.status_code == 409
    pre = client.post(f"{BASE}/precheck", data={"cqs_text": "订单可以排产吗？"}).json()
    changed = client.post(f"{BASE}/runs", data={
        "cqs_text": "订单可以排产吗？", "input_fingerprint": "tampered"})
    assert changed.status_code == 422
    ok = client.post(f"{BASE}/runs", data={
        "cqs_text": "订单可以排产吗？", "input_fingerprint": pre["input_fingerprint"]})
    assert ok.status_code == 202 and ok.json()["run_id"] == first["run_id"]  # 同输入活动任务去重
    assert client.post(f"{BASE}/runs", data={"cqs_text": "订单？", "provider": "x"}).status_code == 422
    assert client.post(f"{BASE}/runs", data={"cqs_text": "订单？", "mode": "x"}).status_code == 422
    assert client.post(f"{BASE}/runs", data={"cqs_text": "订单？", "options": "not-json"}).status_code == 422
    assert client.post(f"{BASE}/runs", data={"cqs_text": "订单？", "options": '{"bad": true}'}).status_code == 422
    assert client.post(f"{BASE}/runs", data={"cqs_text": "订单？", "decisions": "not-json"}).status_code == 422


def test_model_not_configured(client, env, monkeypatch):
    def fail(provider):
        raise draft_model.NotConfiguredError("在线模型尚未配置")
    monkeypatch.setattr(draft_model, "public_model_config", fail)
    response = client.post(f"{BASE}/runs", data={"cqs_text": "订单？"})
    assert response.status_code == 503


def test_decisions_and_options_validation():
    assert draft_inputs and contract
    for bad in ([{"choice": "optional"}], [{"rule_id": "r", "question_id": "CQ1",
                "question_fingerprint": "f", "choice": "bad"}],
                [{"rule_id": "r", "question_id": "CQ1", "question_fingerprint": "f", "choice": "optional"},
                 {"rule_id": "r", "question_id": "CQ1", "question_fingerprint": "f", "choice": "required"}]):
        with pytest.raises(UnprocessableError):
            ai_draft.parse_decisions(bad)
    good = ai_draft.parse_decisions('[{"rule_id":"r","question_id":"CQ1","question_fingerprint":"f",'
                                   '"choice":"required","supplement":"每张订单至少一个"}]')
    assert good[0]["supplement"] == "每张订单至少一个"
    assert ai_draft._parse_options("", "fast")["tests"] is False
    custom = ai_draft._parse_options('{"atomic": false}', "custom")
    assert custom["atomic"] is False and custom["tests"] is True
    legacy = ai_draft._parse_options('{"axioms": false, "tests": false}', "custom")
    assert "axioms" not in legacy and legacy["tests"] is False
    standard = ai_draft._parse_options('{"tests": false}', "standard")
    assert standard["tests"] is True  # 非 custom 模式忽略 options


def test_claro_lang_validation_and_payload(client, env, monkeypatch):
    from services import ai_draft_payload
    assert ai_draft._parse_claro_lang(None) == "zh"
    assert ai_draft._parse_claro_lang("EN") == "en"
    with pytest.raises(UnprocessableError):
        ai_draft._parse_claro_lang("fr")
    assert client.post(f"{BASE}/runs", data={"cqs_text": "订单？", "claro_lang": "fr"}).status_code == 422
    assert client.post(f"{BASE}/runs", data={
        "cqs_text": "订单可以排产吗？", "claro_lang": "zh"}).status_code == 202
    en_created = client.post(f"{BASE}/runs", data={
        "cqs_text": "订单可以排产吗？", "claro_lang": "en"})
    assert en_created.status_code == 202
    zh_runs = ai_draft.history("demo")["runs"]
    assert len(zh_runs) == 2  # 中英文模板语言是不同请求参数，不按同请求去重
    en_rid = en_created.json()["run_id"]
    en_request = store.read_request("demo", en_rid)
    assert en_request["claro_lang"] == "en"
    monkeypatch.setattr(draft_model, "resolve_provider",
                        lambda provider: {"model": "m", "base_url": "http://x", "api_key": ""})
    payload = ai_draft_payload.build_payload("demo", en_rid, en_request, resume=False)
    assert payload["claro_lang"] == "en"
    default_payload = ai_draft_payload.build_payload(
        "demo", en_rid, {**en_request, "claro_lang": None}, resume=False)
    assert default_payload["claro_lang"] == "zh"


# ─── 文件白名单、下载与事件流 ────────────────────────────────────────────────


def _write_run(oid, rid, status, files=None):
    request = {"run_id": rid, "ontology_id": oid, "created_at": store.now_iso(),
               "timestamp": 1.0, "topic": "订单", "provider": "online", "model": "m",
               "mode": "standard", "options": contract.DEFAULT_OPTIONS,
               "base_uri": "https://example.org/o#", "input_fingerprint": "fp",
               "questions": [{"id": "CQ1", "text": "订单？", "fingerprint": "f"}],
               "aux": {}, "files": [], "decisions": []}
    if not (store.run_dir(oid, rid) / "request.json").exists():
        store.write_request(oid, rid, request)
    store.write_status(oid, rid, {"run_id": rid, "ontology_id": oid, "provider": "online",
                                  "model": "m", "mode": "standard",
                                  "created_at": request["created_at"], "timestamp": 1.0,
                                  "questions": [], "stages": [], "checks": [], **status})
    store.refresh_index_entry(oid, rid)
    for name, content in (files or {}).items():
        from repositories import fs_store as fs
        fs.write_text(store.run_dir(oid, rid) / name, content)


@pytest.mark.parametrize("delivery,allowed,zip_ok", [
    ("passed_auto", {"draft.owl", "draft.ttl"}, True),
    ("pending_review", {"draft.owl", "draft.ttl"}, True),
    ("partial_checks", {"draft.owl", "draft.ttl"}, True),
    ("not_compliant", set(), False),
    ("needs_clarification", set(), False),
])
def test_download_whitelist_by_delivery(client, env, delivery, allowed, zip_ok):
    rid = "run-" + delivery
    _write_run("demo", rid, {"status": "succeeded", "delivery_status": delivery},
               {"draft.owl": "<owl/>", "draft.ttl": "@prefix", "report.md": "# 报告",
                "provenance.json": "{}", "inputs/a.txt": "secret", "events.jsonl": "{}"})
    snap = client.get(f"{BASE}/runs/{rid}").json()
    assert set(snap["artifact_status"]["present"]) == allowed
    assert {item["name"] for item in snap["artifacts"]} == allowed
    for name in ("report.md", "provenance.json"):
        assert client.get(f"{BASE}/runs/{rid}/files/{name}").status_code == 404
    assert client.get(f"{BASE}/runs/{rid}/files/inputs/a.txt").status_code == 404
    assert client.get(f"{BASE}/runs/{rid}/files/events.jsonl").status_code == 404
    assert client.get(f"{BASE}/runs/{rid}/files/evil.txt").status_code == 404
    zip_resp = client.get(f"{BASE}/runs/{rid}/download")
    if zip_ok:
        assert zip_resp.status_code == 200
        assert set(ZipFile(BytesIO(zip_resp.content)).namelist()) == {"draft.owl", "draft.ttl"}
    else:
        assert zip_resp.status_code == 400
        assert client.get(f"{BASE}/runs/{rid}/files/report.md").status_code == 404


def test_failed_run_keeps_diagnostics_private(client, env):
    _write_run("demo", "run-fail", {"status": "failed", "delivery_status": None},
               {"report.md": "# 诊断", "draft.owl": "<owl/>"})
    snap = client.get(f"{BASE}/runs/run-fail").json()
    assert snap["artifact_status"]["allowed"] == []
    assert client.get(f"{BASE}/runs/run-fail/files/draft.owl").status_code == 404
    assert client.get(f"{BASE}/runs/run-fail/files/report.md").status_code == 404


def test_sse_replay_and_cursor(client, env):
    rid = "run-sse"
    _write_run("demo", rid, {"status": "running", "last_event_id": 2})
    store.append_events("demo", rid, [
        {"seq": 1, "type": "run.started", "message": "开始"},
        {"seq": 2, "type": "stage.started", "message": "输入解析"},
    ])
    # 终态后事件发完即结束流（避免测试客户端等待实时流关闭）
    store.write_status("demo", rid, {**store.read_status("demo", rid), "status": "succeeded"})
    with client.stream("GET", f"{BASE}/runs/{rid}/events") as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        lines = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
        assert [e["seq"] for e in lines] == [1, 2]
    # Last-Event-ID 游标补发：只返回后续事件
    store.append_events("demo", rid, [{"seq": 3, "type": "run.finished", "message": "完成"}])
    with client.stream("GET", f"{BASE}/runs/{rid}/events", headers={"Last-Event-ID": "2"}) as resp:
        assert resp.status_code == 200
        rows = [json.loads(line[6:]) for line in resp.iter_lines() if line.startswith("data: ")]
        assert [e["seq"] for e in rows] == [3]


def test_legacy_history_readable(client, env):
    from repositories import fs_store as fs
    legacy = {"ontology_id": "demo", "run_id": "old1", "provider": "online", "model": "m",
              "timestamp": 5, "created": "2026-01-01T00:00:00Z", "questions": ["订单？"],
              "status": "succeeded", "report": {"HermiT": "通过"}, "downloadable": False}
    fs.write_json(env / "ai_drafts" / "old1.json", legacy)
    runs = client.get(f"{BASE}/runs").json()["runs"]
    assert any(r["run_id"] == "old1" and r["legacy"] for r in runs)
    snap = client.get(f"{BASE}/runs/old1").json()
    assert snap["legacy"] and snap["questions"][0]["text"] == "订单？"
    assert client.get(f"{BASE}/runs/old1/editable-input").status_code == 422


# ─── 健康检查与队列执行 ──────────────────────────────────────────────────────


def test_health_endpoint(client, env, monkeypatch):
    monkeypatch.setattr(engine_client, "health", lambda: {
        "ok": True, "configured": True,
        "tools": {key: {"available": True, "detail": ""} for key in contract.TOOL_KEYS}})
    data = client.get(f"{BASE}/health").json()
    assert data["ready"] is True and len(data["tools"]) == 6
    assert data["queue"]["max_active"] == 1
    assert "offline_note" not in data
    monkeypatch.setattr(engine_client, "health", lambda: {"ok": False, "configured": False, "detail": "未配置"})
    down = client.get(f"{BASE}/health").json()
    assert down["ready"] is False and all(not t["available"] for t in down["tools"])


def test_queue_execute_mirrors_engine(env, monkeypatch):
    monkeypatch.setattr(draft_model, "resolve_provider", lambda provider: {
        "model": "mock-model", "base_url": "http://mock", "api_key": ""})
    payload = {"cqs_text": "订单可以排产吗？", "idempotency_key": "job1"}
    created = ai_draft.create_run("demo", payload)
    rid = created["run_id"]
    snapshots = [
        {"snapshot": {"run_id": rid, "status": "running", "stage": "terms", "last_event_id": 2,
                      "stages": [], "checks": [], "questions": [], "delivery_status": None},
         "active": True, "last_event_id": 2},
        {"snapshot": {"run_id": rid, "status": "succeeded", "stage": None, "last_event_id": 4,
                      "stages": [], "checks": [{"tool": "syntax_check", "kind": "pass"}],
                      "questions": [], "delivery_status": "passed_auto",
                      "conclusion": "已通过自动检查，建议业务复核", "downloadable": True,
                      "summary": "# 摘要", "artifacts": []},
         "active": False, "last_event_id": 4},
    ]
    monkeypatch.setattr(engine_client, "execute", lambda run_id, data: {"started": True})
    monkeypatch.setattr(engine_client, "events", lambda run_id, after=0: {
        "events": [{"seq": s, "type": "t", "message": "m"} for s in range(after + 1, 5)]})
    calls = {"n": 0}

    def snapshot(run_id):
        index = min(calls["n"], len(snapshots) - 1)
        calls["n"] += 1
        return snapshots[index]
    monkeypatch.setattr(engine_client, "snapshot", snapshot)
    files = {"draft.owl": "owl", "draft.ttl": "ttl", "report.md": "报告"}
    files["provenance.json"] = json.dumps({
        "run_id": rid, "delivery_status": "passed_auto",
        "final_files": {k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()},
    })
    monkeypatch.setattr(engine_client, "list_files", lambda run_id: [
        {"name": k, "size": len(v.encode())} for k, v in files.items()])
    reads = []

    def read_file(run_id, name):
        reads.append(name)
        if name == "draft.ttl" and reads.count(name) == 1:
            return "bad"
        return files[name]

    monkeypatch.setattr(engine_client, "read_file", read_file)
    asyncio.run(queue._execute_job("demo", rid))
    snap = ai_draft.get_run("demo", rid)
    assert reads.count("draft.ttl") == 2
    assert snap["status"] == "succeeded" and snap["delivery_status"] == "passed_auto"
    assert snap["queue_position"] is None
    assert (store.run_dir("demo", rid) / "draft.owl").exists()
    assert not (store.run_dir("demo", rid) / "events.jsonl").exists() or (
        store.run_dir("demo", rid) / "events.jsonl").read_text(encoding="utf-8")
    assert store.last_event_seq("demo", rid) == 4
    history = ai_draft.history("demo")["runs"]
    assert history[0]["status"] == "succeeded" and history[0]["delivery_status"] == "passed_auto"


def test_queue_execute_engine_unavailable(env, monkeypatch):
    monkeypatch.setattr(draft_model, "resolve_provider", lambda provider: {
        "model": "mock-model", "base_url": "http://mock", "api_key": ""})
    created = ai_draft.create_run("demo", {"cqs_text": "订单？"})
    rid = created["run_id"]
    monkeypatch.setattr(engine_client, "execute", lambda *a: (_ for _ in ()).throw(
        draft_engine_client_error("AI 初稿引擎服务不可用")))
    monkeypatch.setattr(queue.asyncio, "sleep", _noop_sleep)
    asyncio.run(queue._execute_job("demo", rid))
    snap = ai_draft.get_run("demo", rid)
    assert snap["status"] == "failed" and "引擎服务不可用" in snap["error"]["message"]
    assert snap["artifact_status"]["allowed"] == []


def draft_engine_client_error(message):
    from errors import UpstreamUnavailableError
    return UpstreamUnavailableError(message, "http://engine")


async def _noop_sleep(_seconds):
    return None


def test_rerun_and_guard(env, monkeypatch):
    created = ai_draft.create_run("demo", {"cqs_text": "订单可以排产吗？", "mode": "fast"})
    rid = created["run_id"]
    _write_run("demo", rid, {"status": "succeeded", "delivery_status": "pending_review"},
               {"report.md": "# 报告"})
    with pytest.raises(UnprocessableError):
        ai_draft.create_run("demo", {"cqs_text": "订单？", "parent_run_id": rid,
                                     "decisions": "bad"})
    new = ai_draft.rerun("demo", rid, {})
    assert new["run_id"] != rid
    request = store.read_request("demo", new["run_id"])
    assert request["mode"] == "fast" and request["rerun_of"] == rid
    assert request["questions"][0]["text"] == "订单可以排产吗？"
    # 原任务运行中时禁止重跑
    active = ai_draft.create_run("demo", {"cqs_text": "设备故障有什么影响？"})
    with pytest.raises(ResourceConflictError):
        ai_draft.rerun("demo", active["run_id"], {})
    with pytest.raises(ResourceConflictError):
        ai_draft.guard_ontology_active("demo")
    ai_draft_queue_pending_cleanup(active["run_id"])
    assert ai_draft.create_run("demo", {"cqs_text": "订单？"})["run_id"]


def ai_draft_queue_pending_cleanup(run_id):
    queue.drop_pending("demo", run_id)


def test_parent_revision_reuses_inputs(env):
    parent = ai_draft.create_run("demo", {"cqs_text": "订单可以产生哪些排产任务？"})
    prun = parent["run_id"]
    _write_run("demo", prun, {"status": "succeeded", "delivery_status": "pending_review",
                              "questions": [{"id": "CQ1", "text": "订单可以产生哪些排产任务？",
                                             "rules": [{"rule_id": "r1"}]}]})
    # 模拟父任务 inputs 留存
    manifest = store.read_input_manifest("demo", prun)
    assert manifest.get("files")
    rev = ai_draft.create_run("demo", {
        "parent_run_id": prun,
        "decisions": json.dumps([{"rule_id": "r1", "question_id": "CQ1",
                                  "question_fingerprint": contract.question_fingerprint("订单可以产生哪些排产任务？"),
                                  "choice": "required"}])})
    req = store.read_request("demo", rev["run_id"])
    assert req["parent_run_id"] == prun and req["decisions"][0]["choice"] == "required"
    assert req["questions"][0]["text"] == "订单可以产生哪些排产任务？"
    with pytest.raises(NotFoundError):
        ai_draft.create_run("demo", {"cqs_text": "x", "parent_run_id": "missing"})


def test_recover_enqueues_active_runs(env):
    _write_run("demo", "run-q", {"status": "queued"})
    _write_run("demo", "run-done", {"status": "succeeded", "delivery_status": "passed_auto"})
    assert queue.recover() == 1
    assert queue.queue_position("demo", "run-q") == 1


def test_history_single_resolution_and_lazy_log(client, env, monkeypatch):
    rid = "history-demo"
    _write_run("demo", rid, {"status": "succeeded", "delivery_status": "passed_auto"},
               {"draft.ttl": "# test", "draft.owl": "owl", "report.md": "报告"})
    store.append_events("demo", rid, [{"seq": 1, "type": "run.finished"}])
    calls = []
    def resolve(oid, **kwargs):
        calls.append(oid)
        return "s", oid
    monkeypatch.setattr(store.ontology_registry, "scenario_and_ontology_of", resolve)
    url = f"{BASE}/runs/{rid}"
    data = client.get(url).json()
    assert calls == ["demo"]
    assert data["input_summary"]["questions"][0]["text"] == "订单？"
    assert "events" not in data
    assert client.get(url + "/log").json()[0]["type"] == "run.finished"
    assert calls == ["demo", "demo"]
    assert client.get(f"{BASE}/runs/missing/log").status_code == 404


def test_contextual_review_choices_and_fingerprint():
    from services.ai_draft_payload import _review_context
    from errors import UnprocessableError
    q = {"id":"CQ1", "text":"发货地址", "fingerprint":"fp", "rules":[
        {"kind":"clarification","rule_id":"r","question":"发货地址属于订单还是客户？"}]}
    def bind(**kwargs):
        answer = dict(rule_id="r", question_id="CQ1", question_fingerprint="fp", choice="left", supplement="")
        return ai_draft._bind_reviews({"questions":[q]}, [{**answer, **kwargs}], [])
    bound = bind()
    assert "订单" in _review_context({"decisions":bound})["CQ1"][0]
    assert not _review_context({"decisions":bind(choice="uncertain")})
    for bad in ({"choice":"deny"},{"choice":"explain"},{"question_fingerprint":"old"},{"rule_id":"other"}):
        with pytest.raises(UnprocessableError):
            bind(**bad)
    assert ai_draft._bind_reviews({"questions":[q]}, [], bound) == bound

def test_prepared_inputs_incremental_and_scoped(client, env, monkeypatch):
    from services import draft_snapshots
    headers = {"X-Draft-Session": "tab1"}
    first = client.post(f"{BASE}/precheck", headers=headers, data={"snapshot": "1"}, files={
        "cqs": ("q.txt", "ERP？\nERP?\nerp?".encode()),
        "aux_doc": ("a.txt", b"a" * 8000),
    }).json()
    assert len(first["questions"]) == 2 and len(first["warnings"]) == 2
    assert first["aux"]["doc"]["prompt_omitted_chars"] > 0
    assert "questions" not in first["sendable"] and "aux" not in first["sendable"]
    assert not client.get(f"{BASE}/runs").json()["runs"]
    monkeypatch.setattr(draft_inputs, "parse_question_file", lambda *_: pytest.fail("重复解析问题文件"))
    parse_aux = draft_inputs.parse_aux_file
    calls = []

    def track(category, name, raw):
        calls.append(name)
        return parse_aux(category, name, raw)

    monkeypatch.setattr(draft_inputs, "parse_aux_file", track)
    fields = {"snapshot": "1", "previous_input_id": first["input_id"], "cqs": "0", "aux_doc": "1"}
    assert client.post(f"{BASE}/precheck", data=fields).status_code == 422
    next_input = client.post(f"{BASE}/precheck", data=fields, headers=headers,
                             files={"aux_glossary": ("b.txt", b"b")}).json()
    assert calls == ["b.txt"] and next_input["questions"] == first["questions"]
    fields = {"snapshot": "1", "previous_input_id": next_input["input_id"], "cqs": "0", "aux_glossary": "1"}
    final = client.post(f"{BASE}/precheck", data=fields, headers=headers).json()
    assert list(final["aux"]) == ["glossary"] and calls == ["b.txt"]
    data = {k: final[k] for k in ("input_id", "input_fingerprint")}
    for extra in ({"input_fingerprint": "bad"}, {"base_uri": "https://other/"}, {"cqs_text": "x"}):
        assert client.post(f"{BASE}/runs", data={**data, **extra}, headers=headers).status_code == 422
    monkeypatch.setattr(draft_inputs, "build_inputs", lambda *_: pytest.fail("重复解析输入"))
    created = client.post(f"{BASE}/runs", data=data, headers=headers)
    assert created.status_code == 202
    rid = created.json()["run_id"]
    assert store.read_request("demo", rid)["questions"] == final["questions"]
    assert [f["filename"] for f in store.read_input_manifest("demo", rid)["files"]] == ["q.txt", "b.txt"]
    with pytest.raises(UnprocessableError):
        draft_snapshots.restore("other", {**data, "session": "tab1"}, final["base_uri"])
    monkeypatch.setattr(draft_snapshots, "time", type("Clock", (), {"monotonic": lambda: float("inf")}))
    assert client.post(f"{BASE}/runs", data=data, headers=headers).status_code == 422


def test_snapshot_input_limits(client, env):
    fields = {"snapshot": "1", "cqs_text": "订单？"}
    assert client.post(f"{BASE}/precheck", data={**fields, "base_uri": "ftp://bad"}).status_code == 422
    assert client.post(f"{BASE}/precheck", data=fields, files={
        "aux_constraints": ("rules.txt", b"x" * 6001)}).status_code == 422


def test_reuse_paste_when_uri_changes(client, env, monkeypatch):
    first = client.post(f"{BASE}/precheck", data={"snapshot": "1", "cqs_text": "订单？"}).json()
    monkeypatch.setattr(draft_inputs, "parse_questions_text", lambda *_: pytest.fail("重复解析粘贴问题"))
    second = client.post(f"{BASE}/precheck", data={
        "snapshot": "1", "previous_input_id": first["input_id"], "reuse_text": "1",
        "base_uri": "https://example.org/new#",
    }).json()
    assert second["questions"] == first["questions"]
    assert second["input_fingerprint"] != first["input_fingerprint"]


# ─── 事后修改：人工排除（017）───────────────────────────────────────────────

_REUSE_FILES = ("atoms.json", "cq_terms.json", "cq_identified_terms.json",
                "cq_refined_terms.json", "axiom.json", "answer.json", "tests.json")
_CANDIDATE = {
    "signature": "sig-1", "axiom_id": "ax-1", "kind": "restriction",
    "text": "订单 ⊑ ∀产生.排产任务（至多一个）", "sources": ["CQ1"],
    "locked": True, "origin": "user_question",
}
_RULE_NON_CONTEXT = {
    "rule_id": "r1", "kind": "cardinality", "question": "每张订单可以产生多个排产任务吗？",
    "answer_type": "upper", "priority": "required", "choices": ["one", "many", "review"],
    "choice_labels": {"one": "最多一种", "many": "允许多种", "review": "暂不确定"},
    "status": "pending",
}
_RULE_SEMANTIC = {
    "rule_id": "r2", "kind": "clarification", "question": "客户与订单是否为同一概念？",
    "answer_type": "semantic", "priority": "recommended",
    "choices": ["left", "right", "explain", "uncertain"],
    "choice_labels": {"left": "视为同一概念", "right": "区分为不同概念",
                      "explain": "其他，请说明", "uncertain": "暂不确定"},
    "status": "pending",
}
_QUESTION_TEXT = "订单可以排产吗？"


def _question_with(*rules):
    return [{"id": "CQ1", "text": _QUESTION_TEXT,
             "fingerprint": contract.question_fingerprint(_QUESTION_TEXT),
             "rules": list(rules)}]


def _decision(rule, choice, supplement=""):
    return {"rule_id": rule["rule_id"], "question_id": "CQ1",
            "question_fingerprint": contract.question_fingerprint(_QUESTION_TEXT),
            "choice": choice, "supplement": supplement}


def _make_parent(monkeypatch, *, rules=(), conflict="default", status="succeeded"):
    from services import draft_model
    monkeypatch.setattr(draft_model, "resolve_provider", lambda provider: {
        "provider": provider, "model": "mock-model", "base_url": "http://mock", "api_key": ""})
    parent = ai_draft.create_run("demo", {"cqs_text": _QUESTION_TEXT})
    rid = parent["run_id"]
    queue.drop_pending("demo", rid)
    if conflict == "default":
        conflict = ({"code": "inconsistent", "complete": True, "detail": "",
                     "candidates": [dict(_CANDIDATE)], "groups": []}
                    if status == "succeeded" else None)
    files = {name: "{}" for name in _REUSE_FILES}
    files.update({"report.md": "# 报告", "draft.owl": "<owl/>"})
    _write_run("demo", rid, {"status": status,
                             "delivery_status": "not_compliant" if status == "succeeded" else None,
                             "questions": _question_with(*rules), "conflict": conflict}, files)
    return rid


def test_exclusion_revision_end_to_end_payload_binding_and_rerun(client, env, monkeypatch):
    from services import ai_draft_payload
    parent = _make_parent(monkeypatch)
    forged = [{"signature": "sig-1", "reason": "other", "note": "业务不再要求",
               "text": "伪造文本", "locked": False, "sources": ["X"], "origin": "ai_inferred"}]
    created = client.post(f"{BASE}/runs", data={
        "parent_run_id": parent, "exclusions": json.dumps(forged, ensure_ascii=False),
        "idempotency_key": "excl-1"})
    assert created.status_code == 202, created.text
    rid = created.json()["run_id"]
    request = store.read_request("demo", rid)
    row = request["exclusions"][0]
    assert row["signature"] == "sig-1" and row["reason"] == "other"
    assert row["note"] == "业务不再要求" and row["locked"] is True
    assert row["text"] == _CANDIDATE["text"] and row["sources"] == ["CQ1"]
    assert row["origin"] == "user_question" and row["source_run_id"] == rid
    payload = ai_draft_payload.build_payload("demo", rid, request, resume=False)
    assert [item["signature"] for item in payload["exclusions"]] == ["sig-1"]
    assert payload["revision"] == {"kind": "exclusions", "source_run_id": parent}
    assert set(payload["reuse"]["files"]) == set(_REUSE_FILES)
    same = client.post(f"{BASE}/runs", data={
        "parent_run_id": parent, "exclusions": json.dumps(forged, ensure_ascii=False),
        "idempotency_key": "excl-1"})
    assert same.status_code == 202 and same.json()["duplicate"]
    assert same.json()["run_id"] == rid
    other = client.post(f"{BASE}/runs", data={
        "parent_run_id": parent,
        "exclusions": json.dumps([{"signature": "sig-1", "reason": "wrong_source"}]),
        "idempotency_key": "excl-1"})
    assert other.status_code == 409
    # JSON 提交分支同样读取 exclusions
    as_json = client.post(f"{BASE}/runs", json={
        "parent_run_id": parent,
        "exclusions": [{"signature": "sig-1", "reason": "modeling_error"}]})
    assert as_json.status_code == 202
    json_row = store.read_request("demo", as_json.json()["run_id"])["exclusions"][0]
    assert json_row["reason"] == "modeling_error" and json_row["source_run_id"] == as_json.json()["run_id"]
    # rerun 沿用排除记录与来源
    _write_run("demo", rid, {"status": "succeeded", "delivery_status": "not_compliant"},
               {"report.md": "# 子稿"})
    rerun = ai_draft.rerun("demo", rid, {})
    rerun_exclusions = store.read_request("demo", rerun["run_id"])["exclusions"]
    assert [item["signature"] for item in rerun_exclusions] == ["sig-1"]
    assert rerun_exclusions[0]["source_run_id"] == rid
    assert rerun_exclusions[0]["reason"] == "other"


def test_exclusion_inheritance_and_revision_determinism(env, monkeypatch):
    from services import ai_draft_payload
    parent = _make_parent(monkeypatch, rules=[_RULE_NON_CONTEXT, _RULE_SEMANTIC])
    # 仅排除 + 不改变上下文的规则决策 → 仍为确定性修订
    b = ai_draft.create_run("demo", {
        "parent_run_id": parent,
        "exclusions": [{"signature": "sig-1", "reason": "business_changed"}],
        "decisions": [_decision(_RULE_NON_CONTEXT, "one")]})
    b_request = store.read_request("demo", b["run_id"])
    b_payload = ai_draft_payload.build_payload("demo", b["run_id"], b_request, resume=False)
    assert b_request["decisions"][0]["choice"] == "one"
    assert b_payload["revision"] == {"kind": "exclusions", "source_run_id": parent}
    assert set(b_payload["reuse"]["files"]) == set(_REUSE_FILES)
    # 子稿 B 完成后，C 继承排除且不再新增签名 → revision=None，来源保持 B
    _write_run("demo", b["run_id"], {
        "status": "succeeded", "delivery_status": "not_compliant",
        "questions": _question_with(_RULE_NON_CONTEXT, _RULE_SEMANTIC)},
        {name: "{}" for name in _REUSE_FILES})
    c = ai_draft.create_run("demo", {
        "parent_run_id": b["run_id"],
        "decisions": [_decision(_RULE_NON_CONTEXT, "many")]})
    c_request = store.read_request("demo", c["run_id"])
    c_payload = ai_draft_payload.build_payload("demo", c["run_id"], c_request, resume=False)
    assert [item["signature"] for item in c_request["exclusions"]] == ["sig-1"]
    assert c_request["exclusions"][0]["source_run_id"] == b["run_id"]
    assert [item["signature"] for item in c_payload["exclusions"]] == ["sig-1"]
    assert c_payload["revision"] is None
    assert c_payload["reuse"]["source_run_id"] == b["run_id"]
    # 改变上下文的语义决策 + 排除 → 复用不成立，revision=None 且排除仍随载荷下发
    semantic = ai_draft.create_run("demo", {
        "parent_run_id": parent,
        "exclusions": [{"signature": "sig-1", "reason": "modeling_error"}],
        "decisions": [_decision(_RULE_SEMANTIC, "left")]})
    semantic_request = store.read_request("demo", semantic["run_id"])
    semantic_payload = ai_draft_payload.build_payload(
        "demo", semantic["run_id"], semantic_request, resume=False)
    assert semantic_payload["reuse"] == {}
    assert semantic_payload["revision"] is None
    assert [item["signature"] for item in semantic_payload["exclusions"]] == ["sig-1"]
    assert semantic_payload["decisions"][0]["choice"] == "left"


def test_exclusion_rejections_and_no_side_effects(client, env, monkeypatch):
    from repositories import fs_store as fs
    parent = _make_parent(monkeypatch)
    queued = _make_parent(monkeypatch, status="queued", conflict=None)
    running = _make_parent(monkeypatch, status="running", conflict=None)
    child = ai_draft.create_run("demo", {
        "parent_run_id": parent,
        "exclusions": [{"signature": "sig-1", "reason": "wrong_source"}]})
    legacy = {"ontology_id": "demo", "run_id": "old-excl", "provider": "online", "model": "m",
              "timestamp": 5, "created": "2026-01-01T00:00:00Z", "questions": ["订单？"],
              "status": "succeeded", "report": {}}
    fs.write_json(env / "ai_drafts" / "old-excl.json", legacy)
    before_index = {row["run_id"] for row in store.read_index("demo")}
    before_requests = set((store.drafts_root("demo")).glob("*/request.json"))
    before_queue = list(queue._pending)
    unknown = json.dumps([{"signature": "sig-unknown", "reason": "wrong_source"}])
    cases = [
        ({"parent_run_id": parent, "exclusions": unknown}, 422,
         "待排除公理不在当前稿的冲突定位结果中，请重新打开初稿"),
        ({"parent_run_id": queued, "exclusions": unknown.replace("sig-unknown", "sig-1")}, 422,
         "待排除公理不在当前稿的冲突定位结果中，请重新打开初稿"),
        ({"parent_run_id": running, "exclusions": unknown.replace("sig-unknown", "sig-1")}, 422,
         "待排除公理不在当前稿的冲突定位结果中，请重新打开初稿"),
        ({"parent_run_id": child["run_id"], "exclusions": json.dumps(
            [{"signature": "sig-1", "reason": "wrong_source"}])}, 422, "同一公理不能重复排除"),
        ({"exclusions": json.dumps([{"signature": "sig-1", "reason": "wrong_source"}])}, 422,
         "排除公理需基于原稿生成新稿"),
        ({"parent_run_id": parent, "cqs_text": "订单？", "exclusions": json.dumps(
            [{"signature": "sig-1", "reason": "wrong_source"}])}, 422,
         "排除公理需基于原稿生成新稿；修改问题后请重新生成"),
        ({"parent_run_id": "missing-parent", "exclusions": json.dumps(
            [{"signature": "sig-1", "reason": "wrong_source"}])}, 404, "父任务不存在"),
        ({"parent_run_id": "old-excl", "exclusions": json.dumps(
            [{"signature": "sig-1", "reason": "wrong_source"}])}, 422,
         "旧版任务不支持作为修改稿来源"),
        ({"parent_run_id": parent, "exclusions": json.dumps(
            [{"signature": "sig-1", "reason": "bad"}])}, 422, "exclusions 第 1 项排除原因不支持"),
        ({"parent_run_id": parent, "exclusions": json.dumps(
            [{"signature": "sig-1", "reason": "other"}])}, 422,
         "排除原因为「其他」时请填写说明"),
        ({"parent_run_id": parent, "exclusions": json.dumps(
            [{"signature": "sig-1", "reason": "other", "note": "x" * 501}])}, 422,
         "exclusions 第 1 项说明超过 500 字符"),
        ({"parent_run_id": parent, "exclusions": json.dumps(
            [{"signature": f"s{i}", "reason": "wrong_source"} for i in range(21)])}, 422,
         "单次最多排除 20 条公理"),
        ({"parent_run_id": parent, "exclusions": json.dumps([
            {"signature": "sig-1", "reason": "wrong_source"},
            {"signature": "sig-1", "reason": "business_changed"}])}, 422, "同一公理不能重复排除"),
        ({"parent_run_id": parent, "exclusions": "{bad"}, 422, "exclusions 必须是有效 JSON 数组"),
    ]
    for payload, status, message in cases:
        response = client.post(f"{BASE}/runs", data=payload)
        assert response.status_code == status, (payload, response.text)
        assert response.json()["message"] == message
    assert {row["run_id"] for row in store.read_index("demo")} == before_index
    assert set((store.drafts_root("demo")).glob("*/request.json")) == before_requests
    assert list(queue._pending) == before_queue


def test_parent_files_unchanged_and_editable_input_has_no_exclusions(client, env, monkeypatch):
    parent = _make_parent(monkeypatch)
    names = ("status.json", "draft.owl", "report.md", "request.json")

    def hashes():
        return {name: hashlib.sha256(
            (store.run_dir("demo", parent) / name).read_bytes()).hexdigest() for name in names}
    initial = hashes()
    child = ai_draft.create_run("demo", {
        "parent_run_id": parent,
        "exclusions": [{"signature": "sig-1", "reason": "wrong_source"}]})
    assert hashes() == initial
    _write_run("demo", child["run_id"], {"status": "succeeded", "delivery_status": "pending_review"},
               {"report.md": "# 子稿", "draft.owl": "<owl/>"})
    assert hashes() == initial
    editable = client.get(f"{BASE}/runs/{child['run_id']}/editable-input")
    assert editable.status_code == 200
    body = editable.json()
    assert "exclusions" not in body and body["parent_run_id"] == parent
    # 改题（新输入）不继承排除，新的独立任务 exclusions 为空
    edited = ai_draft.create_run("demo", {"cqs_text": "设备故障有什么影响？"})
    assert store.read_request("demo", edited["run_id"])["exclusions"] == []


def test_snapshot_conflict_passthrough_and_legacy_compat(client, env, monkeypatch):
    from repositories import fs_store as fs
    parent = _make_parent(monkeypatch)
    snap = client.get(f"{BASE}/runs/{parent}").json()
    assert snap["conflict"]["candidates"][0]["signature"] == "sig-1"
    assert snap["conflict"]["complete"] is True
    legacy = {"ontology_id": "demo", "run_id": "old-compat", "provider": "online", "model": "m",
              "timestamp": 5, "created": "2026-01-01T00:00:00Z", "questions": ["订单？"],
              "status": "succeeded", "delivery_status": "pending_review", "report": {}}
    fs.write_json(env / "ai_drafts" / "old-compat.json", legacy)
    legacy_snap = client.get(f"{BASE}/runs/old-compat")
    assert legacy_snap.status_code == 200
    old_body = legacy_snap.json()
    assert old_body["legacy"] is True
    for key in ("conflict", "exclusions", "actions", "revision"):
        assert key not in old_body
    request = store.read_request("demo", parent)
    request.pop("exclusions", None)
    store.write_request("demo", parent, request)  # 模拟旧请求无 exclusions 字段
    assert "exclusions" not in store.read_request("demo", parent)
    _write_run("demo", parent, {"status": "succeeded", "delivery_status": "pending_review"},
               {"report.md": "# 报告", "draft.owl": "<owl/>"})
    rerun = ai_draft.rerun("demo", parent, {})
    assert store.read_request("demo", rerun["run_id"])["exclusions"] == []
    history = client.get(f"{BASE}/runs").json()["runs"]
    assert all("exclusions" not in row for row in history)
