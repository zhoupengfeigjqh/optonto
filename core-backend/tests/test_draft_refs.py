"""本体草稿参考（方案 B）契约测试：候选、预检、快照定格、提示词注入与压缩预算。"""
from unittest import mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import services as services_pkg
from errors import DomainError
from routers.ontology_refs import router as refs_router
from routers.threads import router as threads_router
from services import context_compactor, draft_refs, draft_store as store, stage_prompt, stage_state, thread_store

TTL = """@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix ex: <https://example.org/optonto/5#> .
ex:Order a owl:Class ; rdfs:label "订单"@zh ;
    rdfs:subClassOf [ a owl:Restriction ; owl:onProperty ex:drives ; owl:someValuesFrom ex:SchedTask ] .
ex:orderNo a owl:DatatypeProperty ; rdfs:label "订单号"@zh ;
    rdfs:domain ex:Order ; rdfs:range xsd:string .
ex:drives a owl:ObjectProperty ; rdfs:label "驱动"@zh ;
    rdfs:domain ex:Order ; rdfs:range ex:SchedTask .
ex:SchedTask a owl:Class ; rdfs:label "排产任务"@zh .
"""


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ontology_root", lambda s, o: tmp_path / "market" / o)
    monkeypatch.setattr(store.ontology_registry, "scenario_and_ontology_of",
                        lambda oid, **kw: ("s", "demo") if str(oid) in ("demo", "5") else None)
    monkeypatch.setattr(services_pkg, "ONTO_MARKET_DIR", tmp_path / "market")
    monkeypatch.setattr(thread_store, "resolve_ids", lambda s, o: ("1", "5"))
    yield


@pytest.fixture()
def client():
    from fastapi.responses import JSONResponse
    app = FastAPI()

    @app.exception_handler(DomainError)
    async def _handle(_request, exc: DomainError):
        return JSONResponse(status_code=exc.status_code,
                            content={"code": exc.status_code, "message": str(exc.detail),
                                     "detail": str(exc.detail)})
    app.include_router(refs_router)
    app.include_router(threads_router)
    return TestClient(app)


def _ready_run(rid: str, ttl: str = TTL, name: str = "订单排程草稿"):
    store.write_request("demo", rid, {
        "run_id": rid, "ontology_id": "demo", "topic": "订单可以产生哪些排产任务？",
        "name": name, "created_at": "2026-12-29T10:00:00+08:00",
        "questions": [
            {"id": "CQ1", "original_id": "Q1", "text": "订单可以产生哪些排产任务？"},
            {"id": "CQ2", "original_id": "CQ2", "text": "排产任务的约束有哪些？"},
        ],
    })
    store.write_status("demo", rid, {
        "run_id": rid, "ontology_id": "demo", "status": "succeeded",
        "delivery_status": "pending_review", "topic": "订单可以产生哪些排产任务？",
        "name": name, "created_at": "2026-12-29T10:00:00+08:00",
    })
    from repositories import fs_store as fs
    fs.write_text(store.run_dir("demo", rid) / "draft.ttl", ttl)
    store.refresh_index_entry("demo", rid)


def test_candidates_and_precheck(client, env):
    _ready_run("run-ok")
    store.write_status("demo", "run-wait", {
        "run_id": "run-wait", "ontology_id": "demo", "status": "queued",
        "delivery_status": None, "topic": "订单？",
    })
    store.refresh_index_entry("demo", "run-wait")

    candidates = client.get("/api/ontology-refs/draft-candidates", params={"ontology_id": "demo"}).json()["candidates"]
    by_id = {c["run_id"]: c for c in candidates}
    assert by_id["run-ok"]["referenceable"] is True
    assert by_id["run-ok"]["display_name"] == "订单排程草稿"
    assert by_id["run-wait"]["referenceable"] is False
    assert by_id["run-wait"]["skip_reason"] == draft_refs.SKIP_NOT_READY

    pre = client.post("/api/ontology-refs/draft-precheck",
                      json={"ontology_id": "demo", "run_id": "run-ok"}).json()
    assert pre["allowed"] is True and pre["token_estimate"] <= pre["max_tokens"]
    assert pre["display_name"] == "订单排程草稿"
    assert pre["counts"]["concepts"] == 2 and pre["counts"]["relations"] == 1
    assert pre["counts"]["cqs"] == 2
    snapshot = draft_refs.build_snapshot("demo", "run-ok")
    text = snapshot["prompt_text"]
    assert draft_refs.SECTION_HEAD in text and draft_refs.SECTION_TAIL in text
    assert "参考建议，非硬约束" in text
    assert "订单" in text and "排产任务" in text and "订单号" in text
    assert "驱动（drives）" in text
    assert "rdfs:subClassOf" not in text  # 继承边不重复列为对象关系
    # 原始 CQ 一并引入，且明确只是草稿建模目标参考、不等于定稿已确认 CQ
    assert "原始 CQ（能力问题，仅作建模目标参考）" in text
    assert "- CQ1（原题号 Q1）：订单可以产生哪些排产任务？" in text
    assert "- CQ2：排产任务的约束有哪些？" in text
    assert "最终 CQ 以人机定稿阶段 0 的确认结果为准" in text
    assert "以其为需求基准逐条覆盖，不得随意发散、增删或改写问题" in text
    assert snapshot["snapshot"]["counts"]["cqs"] == 2


def test_cqs_fall_back_to_status_questions(client, env):
    store.write_request("demo", "run-status-q", {
        "run_id": "run-status-q", "ontology_id": "demo", "topic": "订单有哪些类型？",
        "created_at": "2026-12-29T10:00:00+08:00",
    })
    store.write_status("demo", "run-status-q", {
        "run_id": "run-status-q", "ontology_id": "demo", "status": "succeeded",
        "delivery_status": "pending_review", "topic": "订单有哪些类型？",
        "created_at": "2026-12-29T10:00:00+08:00",
        "questions": [{"id": "CQ1", "original_id": "CQ1", "text": "订单有哪些类型？"}],
    })
    from repositories import fs_store as fs
    fs.write_text(store.run_dir("demo", "run-status-q") / "draft.ttl", TTL)
    store.refresh_index_entry("demo", "run-status-q")
    built = draft_refs.build_snapshot("demo", "run-status-q")
    assert built["allowed"] is True
    assert built["counts"]["cqs"] == 1
    assert "- CQ1：订单有哪些类型？" in built["prompt_text"]


def test_bounds_and_errors(client, env):
    _ready_run("run-ok")
    limited = draft_refs.build_snapshot("demo", "run-ok", max_tokens=1)
    assert limited["allowed"] is False and "超过上限" in limited["reason"]
    assert limited["snapshot"] is None
    assert client.post("/api/ontology-refs/draft-precheck",
                       json={"ontology_id": "demo", "run_id": "not-exist"}).status_code == 404
    assert client.post("/api/ontology-refs/draft-precheck",
                       json={"ontology_id": "demo", "run_id": "run-wait"}).status_code == 404
    store.write_status("demo", "run-wait", {"run_id": "run-wait", "status": "queued"})
    store.refresh_index_entry("demo", "run-wait")
    assert client.post("/api/ontology-refs/draft-precheck",
                       json={"ontology_id": "demo", "run_id": "run-wait"}).status_code == 400
    assert client.post("/api/ontology-refs/draft-precheck",
                       json={"ontology_id": "demo"}).status_code == 400


def test_thread_snapshot_and_prompt_order(client, env):
    _ready_run("run-ok")
    plain = client.post("/api/threads", json={
        "scenario_name": "s", "ontology_name": "demo", "title": "无引用定稿",
    }).json()
    assert "draft_refs" not in plain
    assert thread_store.get_thread(plain["id"])["title"] == "无引用定稿"

    wrong = client.post("/api/threads", json={
        "scenario_name": "s", "ontology_name": "demo",
        "draft_ref": {"ontology_id": "999", "run_id": "run-ok"},
    })
    assert wrong.status_code == 400

    created = client.post("/api/threads", json={
        "scenario_name": "s", "ontology_name": "demo", "title": "引用草稿定稿",
        "draft_ref": {"ontology_id": "5", "run_id": "run-ok"},
    }).json()
    assert "id" in created, created
    thread = thread_store.get_thread(created["id"])
    assert thread["draft_refs"]["display_name"] == "订单排程草稿"
    assert draft_refs.SECTION_HEAD in thread["draft_refs"]["prompt_text"]

    # 草稿删除后快照仍可用，不漂移
    from repositories import fs_store as fs
    fs.delete_tree(store.run_dir("demo", "run-ok"))
    store.remove_from_index("demo", "run-ok")
    assert thread_store.get_thread(created["id"])["draft_refs"]["prompt_text"] == thread["draft_refs"]["prompt_text"]

    state = stage_state.initial_state()
    base = stage_prompt.build_system_prompt({"stage_state": state})
    assert stage_prompt.build_system_prompt(
        {"stage_state": state}, draft_refs_text="",
    ) == base  # 空引用时逐字节一致
    combined = stage_prompt.build_system_prompt(
        {"stage_state": state}, summary_text="可变摘要MARKER",
        ontology_refs_text="存量硬约束MARKER",
        draft_refs_text=thread["draft_refs"]["prompt_text"],
    )
    assert combined.startswith(base)
    assert (combined.index("存量硬约束MARKER") < combined.index(draft_refs.SECTION_HEAD)
            < combined.index("可变摘要MARKER"))


def test_compaction_budget_counts_draft_refs(env):
    messages = []
    for i in range(1, 11):
        messages.append({"role": "user", "content": f"第{i}轮提问"})
        messages.append({"role": "assistant", "content": f"第{i}轮回复"})
    thread = {"messages": messages, "context": {"covered_until": 0, "summary": ""}}
    draft_text = draft_refs.SECTION_HEAD + "\n" + ("参考内容" * 80) + "\n" + draft_refs.SECTION_TAIL
    # 固定触发条件为轮数规则，保证 tokens_before 的差值只来自草稿段
    with mock.patch.object(stage_prompt, "estimate_system_prompt_tokens", return_value=100), \
         mock.patch.object(context_compactor, "CONTEXT_TRIGGER_ROUNDS", 5), \
         mock.patch.object(context_compactor, "CONTEXT_KEEP_ROUNDS", 8):
        plan_plain = context_compactor.plan_compaction(thread)
        plan_draft = context_compactor.plan_compaction({**thread, "draft_refs": {"prompt_text": draft_text}})
    assert plan_plain and plan_draft
    assert plan_draft["tokens_before"] - plan_plain["tokens_before"] == context_compactor.estimate_tokens(draft_text)
