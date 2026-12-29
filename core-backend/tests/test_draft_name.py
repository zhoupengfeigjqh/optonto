"""AI 初稿草稿名（方案 B）契约测试：默认/显式命名、重命名、指纹隔离与重跑继承。"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from errors import DomainError
from repositories import fs_store as fs
from routers.ai_draft import router
from services import ai_draft, ai_draft_queue as queue, draft_model, draft_store as store
from services.draft_contract import contract


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ontology_root", lambda s, o: tmp_path / "market" / o)
    monkeypatch.setattr(store.ontology_registry, "scenario_and_ontology_of",
                        lambda oid, **kw: ("s", oid) if oid == "demo" else None)
    monkeypatch.setattr(store.ontology_registry, "list_all_ontologies",
                        lambda **kw: [{"id": "demo", "scenario_name": "s"}])
    monkeypatch.setattr(draft_model, "public_model_config",
                        lambda provider: {"provider": provider, "model": "mock-model"})
    queue._pending.clear()
    yield
    queue._pending.clear()


@pytest.fixture()
def client():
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


def _finalize(oid, rid):
    store.write_status(oid, rid, {
        **store.read_status(oid, rid), "status": "succeeded",
        "delivery_status": "pending_review",
    })
    store.refresh_index_entry(oid, rid)


def test_default_and_explicit_name(client, env):
    auto = client.post(f"{BASE}/runs", data={"cqs_text": "订单可以产生哪些排产任务？"}).json()["run_id"]
    named = client.post(f"{BASE}/runs", data={"cqs_text": "设备故障有什么影响？",
                                              "name": "订单排程-BOM约束稿"}).json()["run_id"]
    auto_req = store.read_request("demo", auto)
    assert auto_req["name"] == store.derived_draft_name(
        auto_req["topic"], auto_req["created_at"], auto)
    assert "#" + auto[-4:] in auto_req["name"]

    named_req = store.read_request("demo", named)
    assert named_req["name"] == "订单排程-BOM约束稿"
    snap = client.get(f"{BASE}/runs/{named}").json()
    assert snap["name"] == "订单排程-BOM约束稿"
    assert snap["display_name"] == "订单排程-BOM约束稿"
    index = {r["run_id"]: r for r in client.get(f"{BASE}/runs").json()["runs"]}
    assert index[auto]["display_name"] == auto_req["name"]
    assert index[named]["display_name"] == "订单排程-BOM约束稿"


def test_name_validation(client, env):
    # 创建时留白 = 自动命名；显式超长才拒绝
    blank = client.post(f"{BASE}/runs", data={"cqs_text": "订单可以排产吗？", "name": " "}).json()["run_id"]
    assert store.read_request("demo", blank)["name"].startswith("订单可以排产吗？")
    assert client.post(f"{BASE}/runs", data={"cqs_text": "订单？",
                                             "name": "名" * (store.DRAFT_NAME_MAX + 1)}).status_code == 400
    cleaned = client.post(f"{BASE}/runs",
                          data={"cqs_text": "排产任务有哪些类型？", "name": "  订单\r\n排程  "}).json()["run_id"]
    assert store.read_request("demo", cleaned)["name"] == "订单 排程"


def test_rename_terminal_only(client, env):
    rid = client.post(f"{BASE}/runs", data={"cqs_text": "订单可以排产吗？"}).json()["run_id"]
    assert client.put(f"{BASE}/runs/{rid}", json={"name": "运行中改名"}).status_code == 409
    _finalize("demo", rid)
    resp = client.put(f"{BASE}/runs/{rid}", json={"name": "定稿草稿 A"})
    assert resp.status_code == 200 and resp.json()["display_name"] == "定稿草稿 A"
    assert store.read_request("demo", rid)["name"] == "定稿草稿 A"
    assert store.read_status("demo", rid)["name"] == "定稿草稿 A"
    entry = next(r for r in client.get(f"{BASE}/runs").json()["runs"] if r["run_id"] == rid)
    assert entry["name"] == "定稿草稿 A"
    assert entry["display_name"] == "定稿草稿 A"

    assert client.put(f"{BASE}/runs/{rid}", json={"name": " "}).status_code == 400
    assert client.put(f"{BASE}/runs/missing-id", json={"name": "X"}).status_code == 404
    # 旧版平铺任务只读，不允许改名
    fs.write_json(store.legacy_file("demo", "legacy-1"),
                     {"run_id": "legacy-1", "ontology_id": "demo",
                      "questions": ["订单？"], "status": "succeeded"})
    store.rebuild_index("demo")
    assert client.put(f"{BASE}/runs/legacy-1", json={"name": "X"}).status_code == 422


def test_name_isolated_from_fingerprints_and_rerun_inherits(env):
    first = ai_draft.create_run("demo", {"cqs_text": "订单可以排产吗？", "name": "草稿 A"})
    second = ai_draft.create_run("demo", {"cqs_text": "订单可以排产吗？", "name": "草稿 B"})
    assert first["run_id"] == second["run_id"]  # 名称不同不影响去重与 request_fingerprint
    rid = first["run_id"]
    assert store.read_request("demo", rid)["name"] == "草稿 A"
    _finalize("demo", rid)
    rerun = ai_draft.rerun("demo", rid)
    rerun_name = store.read_request("demo", rerun["run_id"])["name"]
    assert rerun_name == "草稿 A · 修改稿"
    assert len(rerun_name) <= store.DRAFT_NAME_MAX
    assert contract.ACTIVE_STATUSES
