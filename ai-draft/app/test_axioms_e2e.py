"""公理构建端到端测试：真实多题数据、修复闭环、Answer/编译器/报告下游一致性。"""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from rdflib import OWL, RDFS, URIRef

import contract
from app import agents, compiler, config, report
from app.answer import normalize_answer
from app.context import RunContext
from app.llm import ModelError
from app.workspace import StageError, Workspace


def _question(qid, text):
    return {"id": qid, "original_id": qid, "line": 1, "text": text,
            "fingerprint": contract.question_fingerprint(text)}


def _atoms(questions):
    return [{"id": f"{q['id']}_a", "cq_id": q["id"], "text": q["text"],
             "claRO": "T2", "question_type": "domain"} for q in questions]


def _events(ws):
    return [json.loads(line) for line in (ws.read_text("events.jsonl") or "").splitlines() if line.strip()]


def _domain_questions():
    return [
        _question("CQ1", "订单必须产生至少一个排产任务"),
        _question("CQ2", "订单最多只能产生一个排产任务"),
        _question("CQ3", "加急订单属于订单，加急订单与标准订单互斥，生产订单与订单等价"),
        _question("CQ4", "采购单必须至少关联一个任务"),
        _question("CQ5", "订单是否需要记录订单编号？"),
        _question("CQ6", "今天天气怎么样？"),
        _question("CQ7", "订单禁止使用设备"),
        _question("CQ8", "订单产生一个排产任务还是多个排产任务？"),
    ]


def _domain_terms():
    qids = ["CQ1", "CQ2", "CQ3", "CQ4", "CQ5", "CQ7", "CQ8"]
    return {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": ["采购单"], "sources": ["CQ1_a"], "question_ids": qids},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": ["任务"], "sources": ["CQ1_a"], "question_ids": qids},
            {"local_name": "Device", "label": "设备", "aliases": ["装置"], "sources": ["CQ7_a"], "question_ids": qids},
            {"local_name": "UrgentOrder", "label": "加急订单", "aliases": ["急单"], "sources": ["CQ3_a"], "question_ids": ["CQ3"]},
            {"local_name": "StandardOrder", "label": "标准订单", "aliases": [], "sources": ["CQ3_a"], "question_ids": ["CQ3"]},
            {"local_name": "ProductionOrder", "label": "生产订单", "aliases": [], "sources": ["CQ3_a"], "question_ids": ["CQ3"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": ["生产"], "domain": "Order",
             "range": "SchedTask", "sources": ["CQ1_a"], "question_ids": qids, "description": "订单产生排产任务"},
            {"local_name": "uses", "label": "使用", "aliases": ["占用"], "domain": "Order",
             "range": "Device", "sources": ["CQ7_a"], "question_ids": qids, "description": ""},
            {"local_name": "relates", "label": "关联", "aliases": ["联系"], "domain": "Order",
             "range": "SchedTask", "sources": ["CQ4_a"], "question_ids": qids, "description": ""},
            {"local_name": "hasOutput", "label": "有产出", "aliases": [], "domain": "Order",
             "range": "SchedTask", "sources": ["CQ1_a"], "question_ids": ["CQ1"], "description": ""},
            {"local_name": "producedBy", "label": "被产生", "aliases": [], "domain": "SchedTask",
             "range": "Order", "sources": ["CQ1_a"], "question_ids": ["CQ1"], "description": ""},
        ],
        "data_properties": [
            {"local_name": "orderNo", "label": "订单编号", "aliases": ["单号"], "domain": "Order",
             "range": "xsd:string", "sources": ["CQ5_a"], "question_ids": qids, "description": ""},
            {"local_name": "priority", "label": "优先级", "aliases": ["优先等级"], "domain": "Order",
             "range": "xsd:integer", "sources": ["CQ1_a"], "question_ids": qids, "description": ""},
            {"local_name": "createdAt", "label": "创建时间", "aliases": [], "domain": "Order",
             "range": "xsd:dateTime", "sources": ["CQ2_a"], "question_ids": qids, "description": ""},
        ],
        "merges": [], "pruned": [], "named_mentions": [],
    }


def _domain_bad_raw():
    return {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["ghost"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "Ghost", "sources": ["CQ1_a"]},
        {"kind": "subclass", "subject": "UrgentOrder", "object": "Ghost", "sources": ["CQ3_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "relates",
         "object": "Device", "sources": ["CQ4_a"]},
        {"kind": "disjoint", "subject": "UrgentOrder", "object": "UrgentOrder", "sources": ["CQ3_a"]},
        {"kind": "characteristic", "subject": "produces", "object": "Bogus", "sources": ["CQ1_a"]},
        {"kind": "subproperty", "subject": "hasOutput", "object": "newGeneral", "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "operator": "bogus", "sources": ["CQ1_a"]},
    ], "clarifications": [
        {"question": "", "sources": ["CQ1_a"]},
    ]}


def _domain_good_raw():
    return {"axioms": [
        {"kind": "subclass", "subject": "UrgentOrder", "object": "Order", "sources": ["CQ3_a"]},
        {"kind": "disjoint", "subject": "UrgentOrder", "object": "StandardOrder", "sources": ["CQ3_a"]},
        {"kind": "equivalent", "subject": "ProductionOrder", "object": "Order", "sources": ["CQ3_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["CQ2_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["CQ8_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "uses",
         "object": "Device", "sources": ["CQ7_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "relates",
         "object": "SchedTask", "sources": ["CQ4_a"]},
        {"kind": "data_property", "subject": "Order", "predicate": "orderNo",
         "rationale": "订单需要记录订单编号", "sources": ["CQ5_a"]},
        {"kind": "data_property", "subject": "Order", "predicate": "createdAt", "sources": ["CQ2_a"]},
        {"kind": "subproperty", "subject": "hasOutput", "object": "produces", "sources": ["CQ1_a"]},
        {"kind": "inverse", "subject": "produces", "object": "producedBy", "sources": ["CQ1_a"]},
        {"kind": "characteristic", "subject": "produces", "object": "FunctionalProperty", "sources": ["CQ2_a"]},
        {"kind": "characteristic", "subject": "orderNo", "object": "FunctionalProperty", "sources": ["CQ5_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "operator": "min", "value": 1, "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "operator": "max", "value": 1, "sources": ["CQ2_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "relates",
         "object": "SchedTask", "operator": "min", "value": 1, "sources": ["CQ4_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "operator": "some", "sources": ["CQ8_a"]},
    ], "clarifications": [
        {"question": "订单是否需要记录订单编号？", "sources": ["CQ5_a"]},
        {"question": "", "sources": ["CQ1_a"]},
    ]}


def test_domain_axioms_stage_end_to_end_with_repair(tmp_path):
    questions = _domain_questions()
    atoms = _atoms(questions) + [
        {"id": "CQ1_b", "cq_id": "CQ1", "text": "订单产生排产任务", "claRO": "T2", "question_type": "domain"}]
    terms = _domain_terms()
    ws = Workspace("axioms-domain-e2e", tmp_path)
    ws.write_json("atoms.json", {"atoms": atoms, "warnings": []})
    ws.write_json("cq_refined_terms.json", terms)
    ctx = RunContext({"questions": questions, "mode": "custom",
                      "base_uri": "https://example.org/order#"}, ws)
    ctx.client.chat_json = AsyncMock(side_effect=[_domain_bad_raw(), _domain_good_raw()])

    asyncio.run(agents.stage_axioms(ctx))

    assert ctx.client.chat_json.await_count == 2
    repair_system, repair_user = ctx.client.chat_json.await_args_list[1].args
    assert "修复模式" in repair_system
    for token in ("previous_attempt", "validation_feedback", "allowed_sources",
                  "newGeneral", "不在允许", "术语表"):
        assert token in repair_user

    saved = ws.read_json("axiom.json")
    repair = saved["repair"]
    assert repair["triggered"] is True and repair["repaired"] is True
    assert repair["rounds"] == 1 and repair["fallback"] is False
    assert repair["kept_attempt"] == "round-1"
    assert repair["initial_issues"] == 8 and repair["remaining_issues"] == 0
    assert repair["reasons"] == {
        "domain_range_mismatch": 1, "invalid_characteristic": 1, "invalid_restriction": 1,
        "missing_property": 1, "self_reference": 1, "unknown_source": 1, "unresolved_term": 2,
    }
    assert [row["reason"] for row in saved["discarded"]] == ["empty_clarification"]

    kinds = {a["kind"] for a in saved["axioms"]}
    assert kinds == {"subclass", "disjoint", "equivalent", "object_property", "data_property",
                     "subproperty", "inverse", "characteristic", "restriction"}
    relations = [a for a in saved["axioms"] if a["kind"] == "object_property"]
    assert len(relations) == 3
    produces = next(a for a in relations if a["predicate"] == "produces")
    assert (produces["subject"], produces["object"]) == ("Order", "SchedTask")
    assert produces["cardinality"] == "required" and produces.get("max_cardinality") == 1
    assert produces["sources"] == ["CQ1_a", "CQ2_a", "CQ8_a"]
    assert produces["question_ids"] == ["CQ1", "CQ2", "CQ8"]
    assert produces["origin"] == "user_question" and produces["locked"] is True
    assert produces["rule_id"] is None
    uses = next(a for a in relations if a["predicate"] == "uses")
    assert uses["cardinality"] == "forbidden" and uses["locked"] is True
    relates = next(a for a in relations if a["predicate"] == "relates")
    assert relates["cardinality"] == "required" and relates["locked"] is True

    restrictions = [a for a in saved["axioms"] if a["kind"] == "restriction"]
    assert len(restrictions) == 3
    assert all(a["origin"] == "user_question" and a["locked"] for a in restrictions)
    assert {(a["predicate"], a["operator"], a["value"]) for a in restrictions} == {
        ("produces", "min", 1), ("produces", "max", 1), ("relates", "min", 1)}
    assert not any(r["kind"] == "cardinality" for r in saved["rules"])
    pending_restriction = next(r for r in saved["rules"]
                               if r.get("proposal") and r["proposal"].get("kind") == "restriction")
    assert pending_restriction["question_id"] == "CQ8"
    assert pending_restriction["operator"] == "some" and pending_restriction["status"] == "pending"
    fallback = next(r for r in saved["rules"] if r.get("rationale") == "未提取到有效领域内容")
    assert fallback["question_id"] == "CQ6"
    assert any(r["question_id"] == "CQ5" and r["question"] == "订单是否需要记录订单编号？"
               for r in saved["rules"])

    events = _events(ws)
    by_type = {}
    for event in events:
        by_type.setdefault(event["type"], []).append(event)
    assert len(by_type["axiom.retry"]) == 1
    assert by_type["axiom.retry"][0]["data"]["round"] == 1
    assert by_type["axiom.retry"][0]["data"]["by_reason"]["unresolved_term"] == 2
    assert len(by_type["axiom.repaired"]) == 1
    assert "axiom.repair.failed" not in by_type
    assert by_type["axiom.discarded"][0]["data"] == {
        "count": 1, "by_reason": {"empty_clarification": 1}}
    call = by_type["agent.call"][0]
    assert "修复 1 轮" in call["message"] and call["data"]["repair_rounds"] == 1
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "axioms")
    assert "公理修复 1 轮后剩余 0 项问题" in stage["detail"]

    answer = normalize_answer(None, terms, saved, questions)
    assert len(answer["relations"]) == 3
    answer_produces = next(r for r in answer["relations"] if r["predicate"] == "produces")
    assert answer_produces["cardinality"] == "required"
    assert answer_produces["max_cardinality"] == 1
    assert answer_produces["sources"] == ["CQ1", "CQ2", "CQ8"]
    assert len(answer["restrictions"]) == 3
    assert len(answer["subclasses"]) == len(answer["disjoints"]) == len(answer["equivalents"]) == 1
    assert len(answer["subproperties"]) == len(answer["inverses"]) == 1
    assert len(answer["characteristics"]) == 2
    order_no = next(p for p in answer["data_properties"] if p["local_name"] == "orderNo")
    assert order_no["rationale"] == "订单需要记录订单编号"
    assert {p["local_name"] for p in answer["object_properties"]} == {
        "produces", "uses", "relates", "hasOutput", "producedBy"}

    xml, ttl = compiler.compile_answer(answer, "https://example.org/order#")
    assert "<rdf:RDF" in xml and "Order" in ttl
    graph = compiler.compile_graph(answer, "https://example.org/order#")
    order_iri = URIRef("https://example.org/order#Order")
    assert any(graph.objects(order_iri, RDFS.subClassOf))
    assert any(graph.objects(None, OWL.someValuesFrom))
    assert any(graph.objects(None, OWL.maxCardinality))
    assert any(graph.objects(None, OWL.inverseOf))
    assert any(graph.objects(None, OWL.disjointWith))

    question_items = report.build_questions(
        questions=questions, atoms=atoms, terms=terms, derived=saved,
        tests_data={"tests": []}, themis_check=None, coverage_result=None, answer=answer)
    cq6 = next(q for q in question_items if q["id"] == "CQ6")
    assert any("未从本题提取到有效的领域概念" in item for item in cq6["pending_items"])
    cq8 = next(q for q in question_items if q["id"] == "CQ8")
    assert any("最多只能关联" in item or "关联" in item for item in cq8["pending_items"])
    md = report.build_report_markdown(
        run_id="r-e2e", status="succeeded", delivery=None, error=None, stages=[],
        question_items=question_items, checks=[], derived=saved, corrections=[],
        provider="online", model="m", mode="custom", base_uri="https://example.org/order#", aux=None)
    assert "公理修复：触发 8 项" in md and "重试 1 轮后剩余 0 项" in md
    assert "已丢弃未通过校验的公理/澄清：1 条（empty_clarification 1 条）" in md
    assert "未从本题提取到有效的领域概念" in md


# ─── 修复闭环边界 ────────────────────────────────────────────────────────────

_BAD_ONE = {"axioms": [
    {"kind": "subproperty", "subject": "produces", "object": "newGeneral", "sources": ["Q1_a"]}],
    "clarifications": []}
_BAD_TWO = {"axioms": [
    {"kind": "subproperty", "subject": "produces", "object": "newGeneral", "sources": ["Q1_a"]},
    {"kind": "unknown", "sources": ["Q1_a"]}], "clarifications": []}
_GOOD = {"axioms": [
    {"kind": "object_property", "subject": "订单", "predicate": "产生", "object": "排产任务",
     "sources": ["Q1_a"]}], "clarifications": []}


def _repair_ctx(tmp_path, name):
    question = _question("Q1", "订单可以产生哪些排产任务？")
    ws = Workspace(name, tmp_path)
    ws.write_json("atoms.json", {"atoms": _atoms([question])})
    ws.write_json("cq_refined_terms.json", {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "sources": ["Q1_a"], "question_ids": ["Q1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "sources": ["Q1_a"], "question_ids": ["Q1"], "description": ""}],
        "data_properties": [], "merges": [], "pruned": [], "named_mentions": [],
    })
    return ws, RunContext({"questions": [question], "mode": "custom"}, ws)


def test_stage_repair_skips_when_only_non_repairable_issues(tmp_path):
    ws, ctx = _repair_ctx(tmp_path, "repair-non-repairable")
    raw = {"axioms": [], "clarifications": [{"question": "", "sources": ["Q1_a"]}]}
    ctx.client.chat_json = AsyncMock(return_value=raw)
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 1
    saved = ws.read_json("axiom.json")
    assert saved["repair"]["triggered"] is False
    assert saved["repair"]["initial_issues"] == 0 and saved["repair"]["rounds"] == 0
    assert [row["reason"] for row in saved["discarded"]] == ["empty_clarification"]
    assert not [e for e in _events(ws) if e.get("type") == "axiom.retry"]


def test_stage_repair_disabled_by_zero_rounds(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AXIOM_REPAIR_ROUNDS", 0)
    ws, ctx = _repair_ctx(tmp_path, "repair-disabled")
    ctx.client.chat_json = AsyncMock(return_value=_BAD_ONE)
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 1
    saved = ws.read_json("axiom.json")
    assert saved["repair"]["triggered"] is False
    assert saved["repair"]["initial_issues"] == 1 and saved["repair"]["remaining_issues"] == 1
    assert [row["reason"] for row in saved["discarded"]] == ["missing_property"]


def test_stage_initial_call_failure_propagates_without_artifact(tmp_path):
    ws, ctx = _repair_ctx(tmp_path, "axioms-initial-fail")
    ctx.client.chat_json = AsyncMock(side_effect=ModelError("timeout", "超时"))
    with pytest.raises(StageError) as info:
        asyncio.run(agents.stage_axioms(ctx))
    assert info.value.code == "timeout"
    assert not ws.exists("axiom.json")
    assert ctx.client.chat_json.await_count == 1


def test_stage_repair_invalid_shape_falls_back(tmp_path):
    ws, ctx = _repair_ctx(tmp_path, "repair-invalid-shape")
    ctx.client.chat_json = AsyncMock(side_effect=[_BAD_ONE, {"unexpected": []}])
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 2
    saved = ws.read_json("axiom.json")
    assert saved["repair"]["fallback"] is True
    assert saved["repair"]["fallback_error"] == "invalid_response"
    assert saved["repair"]["rounds"] == 1 and saved["repair"]["repaired"] is False
    assert [row["reason"] for row in saved["discarded"]] == ["missing_property"]
    assert not ws.exists("responses/axioms.repair.1.json")
    failed = [e for e in _events(ws) if e.get("type") == "axiom.repair.failed"]
    assert len(failed) == 1 and failed[0]["data"]["code"] == "invalid_response"


def test_stage_repair_keeps_best_then_falls_back_on_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AXIOM_REPAIR_ROUNDS", 3)
    ws, ctx = _repair_ctx(tmp_path, "repair-best-fallback")
    ctx.client.chat_json = AsyncMock(side_effect=[
        _BAD_TWO, _BAD_ONE, ModelError("timeout", "超时")])
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 3
    saved = ws.read_json("axiom.json")
    assert saved["repair"]["kept_attempt"] == "round-1"
    assert saved["repair"]["fallback"] is True
    assert saved["repair"]["rounds"] == 2
    assert saved["repair"]["remaining_issues"] == 1
    assert [row["reason"] for row in saved["discarded"]] == ["missing_property"]
    failed = [e for e in _events(ws) if e.get("type") == "axiom.repair.failed"]
    assert len(failed) == 1 and failed[0]["data"]["code"] == "timeout"
    assert failed[0]["data"]["remaining"] == 1


def test_report_lists_discarded_and_repair_fallback():
    derived = {
        "discarded": [{"reason": "ambiguous_source"}],
        "repair": {"triggered": True, "reasons": {"unknown_source": 1},
                   "initial_issues": 1, "rounds": 1, "remaining_issues": 1,
                   "fallback": True, "repaired": False},
    }
    md = report.build_report_markdown(
        run_id="r", status="finish", delivery=None, error=None, stages=[], question_items=[],
        checks=[], derived=derived, corrections=[], provider="online", model="m",
        mode="standard", base_uri="https://example.org/o#", aux=None)
    assert "冲突公理已隔离" not in md
    assert "已丢弃未通过校验的公理/澄清：1 条（ambiguous_source 1 条）" in md
    assert "公理修复：触发 1 项（unknown_source 1 项）→ 重试 1 轮后剩余 1 项" in md
    assert "修复调用失败，已回退到上一版结果" in md
