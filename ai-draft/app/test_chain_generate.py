"""生成阶段（OntoGeneration + Answer 归一化 + OWL 编译）边界测试。"""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from rdflib import Graph as RDFGraph, Literal, OWL, RDF, RDFS, URIRef, XSD

import contract
from app import agents, compiler, config
from app.answer import normalize_answer
from app.context import RunContext
from app.llm import ModelError
from app.workspace import StageError, Workspace


def _q(qid, text="订单产生排产任务"):
    return {"id": qid, "original_id": qid, "line": 1, "text": text,
            "fingerprint": contract.question_fingerprint(text)}


def _terms():
    return {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": ["采购单"],
             "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [],
             "sources": ["Q1_a"], "question_ids": ["Q1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "sources": ["Q1_a"], "question_ids": ["Q1"]},
        ],
        "data_properties": [],
        "merges": [{"kept": "订单", "merged": ["采购单"]}],
        "pruned": [{"label": "临时类"}],
        "named_mentions": [{"text": "设备A", "from": "Q1_a"}],
    }


def _derived():
    return {
        "raw": {},
        "axioms": [
            {"axiom_id": "ax-1", "kind": "object_property", "subject": "Order",
             "predicate": "produces", "object": "SchedTask", "sources": ["Q1_a"],
             "question_ids": ["Q1"], "cardinality": "optional"}],
        "rules": [],
        "changes": [],
        "discarded": [],
    }


def _stage_ws(tmp_path, name, *, atoms=True):
    ws = Workspace(name, tmp_path)
    if atoms:
        ws.write_json("atoms.json", {"atoms": [
            {"id": "Q1_a", "cq_id": "Q1", "text": "订单产生排产任务", "claRO": "42",
             "question_type": "domain"}]})
    ws.write_json("cq_refined_terms.json", _terms())
    ws.write_json("axiom.json", _derived())
    return ws


def _events(ws):
    return [json.loads(line) for line in (ws.read_text("events.jsonl") or "").splitlines()
            if line.strip()]


def test_stage_generate_empty_terms_writes_clarification_without_model(tmp_path):
    ws = Workspace("gen-empty-terms", tmp_path)
    ws.write_json("cq_refined_terms.json", {
        "classes": [], "object_properties": [], "data_properties": []})
    ws.write_json("axiom.json", {
        "raw": {}, "axioms": [],
        "rules": [{"rule_id": "r1", "kind": "clarification",
                   "question": "请补充领域信息？", "status": "pending"}],
        "changes": [], "discarded": [],
    })
    ctx = RunContext({"questions": [_q("Q1")], "base_uri": "https://example.org/o#"}, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_generate(ctx))
    ctx.client.chat_json.assert_not_called()
    answer = ws.read_json("answer.json")
    assert answer["classes"] == [] and answer["object_properties"] == []
    assert answer["data_properties"] == []
    assert ws.exists("draft_initial.owl") and ws.exists("draft.owl") and ws.exists("draft.ttl")
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "generate")
    assert stage["status"] == "finish" and "无有效领域内容" in stage["detail"]
    assert any(e["type"] == "artifact.ready" for e in _events(ws))


def test_stage_generate_reuses_existing_answer_without_model(tmp_path):
    ws = _stage_ws(tmp_path, "gen-reuse")
    ws.write_json("answer.json", {
        "classes": [{"local_name": "Order", "label": "订单", "aliases": ["旧别名"],
                     "comment": "旧注释", "sources": ["Q1"]}],
        "object_properties": [{"local_name": "produces", "label": "产生", "aliases": [],
                               "domain": "Order", "range": "SchedTask",
                               "rationale": "旧依据", "sources": ["Q1"]}],
        "data_properties": [],
    })
    ctx = RunContext({"questions": [_q("Q1")], "resume": True,
                      "base_uri": "https://example.org/o#"}, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_generate(ctx))
    ctx.client.chat_json.assert_not_called()
    saved = ws.read_json("answer.json")
    order = next(c for c in saved["classes"] if c["local_name"] == "Order")
    assert order["comment"] == "旧注释"
    assert "旧别名" in order["aliases"] and "采购单" in order["aliases"]
    produces = next(p for p in saved["object_properties"] if p["local_name"] == "produces")
    assert produces["rationale"] == "旧依据"
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "generate")
    assert stage["status"] == "finish" and "重建 TBox" in stage["detail"]
    assert any(e["type"] == "artifact.ready" and "沿用来源任务" in e["message"]
               for e in _events(ws))


def test_stage_generate_compile_failure_raises_compile_failed(tmp_path):
    ws = _stage_ws(tmp_path, "gen-compile-fail")
    ctx = RunContext({"questions": [_q("Q1")], "base_uri": ""}, ws)
    ctx.client.chat_json = AsyncMock(return_value={"classes": []})
    with pytest.raises(StageError) as caught:
        asyncio.run(agents.stage_generate(ctx))
    assert caught.value.code == "compile_failed"
    assert "Base URI" in caught.value.message
    assert ws.exists("answer.json") and not ws.exists("draft_initial.owl")


def test_stage_generate_handles_missing_or_malformed_atoms_and_tests(tmp_path):
    ws = Workspace("gen-no-atoms-tests", tmp_path)
    ws.write_json("cq_refined_terms.json", _terms())
    ws.write_json("axiom.json", _derived())
    ctx = RunContext({"questions": [_q("Q1")], "base_uri": "https://example.org/o#"}, ws)
    ctx.client.chat_json = AsyncMock(return_value={"classes": []})
    asyncio.run(agents.stage_generate(ctx))
    payload = json.loads(ctx.client.chat_json.await_args.args[1])
    assert payload["atoms"] == [] and payload["tests"] == []
    assert payload["questions"] == [{"id": "Q1", "text": "订单产生排产任务"}]

    ws2 = Workspace("gen-bad-tests", tmp_path)
    ws2.write_json("atoms.json", {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1", "text": "订单产生排产任务", "claRO": "42"}]})
    ws2.write_json("cq_refined_terms.json", _terms())
    ws2.write_json("axiom.json", _derived())
    ws2.write_json("tests.json", {"tests": [
        {"expression": "Order type Class", "question_id": "Q1"},
        {"expression": ""}, "bad", 7, {"question_id": "Q1"}]})
    ctx2 = RunContext({"questions": [_q("Q1")], "base_uri": "https://example.org/o#"}, ws2)
    ctx2.client.chat_json = AsyncMock(return_value={"classes": []})
    asyncio.run(agents.stage_generate(ctx2))
    payload2 = json.loads(ctx2.client.chat_json.await_args.args[1])
    assert payload2["tests"] == [{"question_id": "Q1", "covers": None,
                                  "expression": "Order type Class"}]
    assert payload2["atoms"][0]["claRO"] == "42" and payload2["atoms"][0]["template"]

    ws3 = Workspace("gen-bad-tests-shape", tmp_path)
    ws3.write_json("cq_refined_terms.json", _terms())
    ws3.write_json("axiom.json", _derived())
    ws3.write_json("tests.json", {"tests": "not-a-list"})
    ctx3 = RunContext({"questions": [_q("Q1")], "base_uri": "https://example.org/o#"}, ws3)
    ctx3.client.chat_json = AsyncMock(return_value={"classes": []})
    asyncio.run(agents.stage_generate(ctx3))
    payload3 = json.loads(ctx3.client.chat_json.await_args.args[1])
    assert payload3["tests"] == []


@pytest.mark.parametrize("bad", [{}, {"classes": "bad"}, {"classes": ["A"]},
                                 {"classes": [{"sources": "Q1"}]}, [], "text"])
def test_stage_generate_rejects_malformed_model_response(tmp_path, bad):
    ws = _stage_ws(tmp_path, "gen-bad")
    ctx = RunContext({"questions": [_q("Q1")], "base_uri": "https://example.org/o#"}, ws)
    ctx.client.chat_json = AsyncMock(return_value=bad)
    with pytest.raises(StageError) as caught:
        asyncio.run(agents.stage_generate(ctx))
    assert caught.value.code == "invalid_response"
    assert not ws.exists("responses/generate.ontology.json")
    assert not ws.exists("answer.json")


def test_stage_generate_timeout_propagates_without_cache(tmp_path):
    ws = _stage_ws(tmp_path, "gen-timeout")
    ctx = RunContext({"questions": [_q("Q1")], "base_uri": "https://example.org/o#"}, ws)
    ctx.client.chat_json = AsyncMock(side_effect=ModelError("timeout", "超时"))
    with pytest.raises(StageError) as caught:
        asyncio.run(agents.stage_generate(ctx))
    assert caught.value.code == "timeout"
    assert not ws.exists("responses/generate.ontology.json")
    assert not ws.exists("answer.json")


def test_stage_generate_retries_upstream_error_then_succeeds(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LLM_ATTEMPTS", 2)
    ws = _stage_ws(tmp_path, "gen-retry")
    ctx = RunContext({"questions": [_q("Q1")], "base_uri": "https://example.org/o#"}, ws)
    ctx.client.chat_json = AsyncMock(side_effect=[
        ModelError("upstream_error", "HTTP 500"), {"classes": []}])
    asyncio.run(agents.stage_generate(ctx))
    assert ctx.client.chat_json.await_count == 2
    assert ws.exists("responses/generate.ontology.json")
    assert ws.exists("answer.json")
    assert any(e["type"] == "agent.retry" for e in _events(ws))


def test_normalize_answer_filters_sources_aliases_and_rejected_proposals():
    questions = [{"id": "Q1", "text": "订单产生排产任务"}]
    terms = {
        "classes": [
            {"local_name": "Order", "label": "订单",
             "aliases": ["采购单", " 采购单 ", "", "订单"], "question_ids": ["Q1", "bad"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [],
             "question_ids": ["bad"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "question_ids": ["Q1", "bad"]},
            {"local_name": "uses", "label": "使用", "aliases": [], "domain": "Order",
             "range": "SchedTask", "question_ids": ["Q1"]},
            {"local_name": "ships", "label": "发货", "aliases": [], "domain": "Order",
             "range": "SchedTask", "question_ids": ["Q1"]},
        ],
        "data_properties": [],
    }
    derived = {
        "axioms": [
            {"axiom_id": "ax-1", "kind": "object_property", "subject": "Order",
             "predicate": "produces", "object": "SchedTask",
             "question_ids": ["Q1", "bad"], "rationale": "关系"},
            {"axiom_id": "ax-x", "kind": "bogus", "subject": "Order",
             "question_ids": ["Q1"]},
        ],
        "rules": [
            {"kind": "cardinality", "status": "pending", "decision": "reject",
             "proposal": {"kind": "object_property", "subject": "Order",
                          "predicate": "uses", "object": "SchedTask"}},
            {"kind": "cardinality", "status": "decided", "decision": "confirm",
             "proposal": {"kind": "object_property", "subject": "Order",
                          "predicate": "ships", "object": "SchedTask"}},
            {"kind": "cardinality", "status": "pending", "decision": "reject",
             "proposal": {"kind": "restriction", "subject": "Order",
                          "predicate": "produces", "object": "SchedTask"}},
        ],
    }
    answer = normalize_answer(
        {"classes": [{"local_name": "Order", "aliases": ["订单", " 新别名 "],
                      "comment": " 订单说明 "}],
         "object_properties": [], "data_properties": []},
        terms, derived, questions)
    order = next(c for c in answer["classes"] if c["local_name"] == "Order")
    assert order["aliases"] == ["采购单", "新别名"]
    assert order["comment"] == "订单说明"
    assert order["sources"] == ["Q1"]
    task = next(c for c in answer["classes"] if c["local_name"] == "SchedTask")
    assert task["sources"] == []
    names = [p["local_name"] for p in answer["object_properties"]]
    assert names == ["produces", "ships"]
    assert answer["object_properties"][0]["sources"] == ["Q1"]
    assert answer["relations"][0]["sources"] == ["Q1"]


def test_normalize_base_uri_variants():
    with pytest.raises(ValueError, match="Base URI"):
        compiler.normalize_base_uri("  ")
    assert compiler.normalize_base_uri("https://example.org/o") == "https://example.org/o#"
    assert compiler.normalize_base_uri("https://example.org/o/") == "https://example.org/o/"
    assert compiler.normalize_base_uri("https://example.org/o#") == "https://example.org/o#"


def test_compiler_skips_dangling_and_invalid_axioms():
    answer = {
        "classes": [{"local_name": "A", "label": "A", "aliases": [], "comment": "",
                     "sources": ["Q1", "", "Q2"]}],
        "object_properties": [
            {"local_name": "p", "label": "p", "aliases": [], "domain": "A",
             "range": "Missing", "rationale": "", "sources": []},
            {"local_name": "q", "label": "q", "aliases": [], "domain": "Missing",
             "range": "A", "rationale": "", "sources": []},
        ],
        "data_properties": [{"local_name": "d", "label": "d", "aliases": [],
                             "domain": "Missing", "range": "xsd:string",
                             "rationale": "", "sources": []}],
        "subclasses": [{"sub": "A", "sup": "A"}, {"sub": "A", "sup": "Ghost"},
                       {"sub": "Ghost", "sup": "A"}],
        "relations": [{"subject": "A", "predicate": "p", "object": "Missing"},
                      {"subject": "Ghost", "predicate": "p", "object": "A"},
                      {"subject": "A", "predicate": "ghost", "object": "A"}],
        "restrictions": [
            {"subject": "Ghost", "predicate": "p", "object": "A",
             "property_kind": "object_property", "operator": "some"},
            {"subject": "A", "predicate": "d", "object": "string",
             "property_kind": "object_property", "operator": "min", "value": 1},
            {"subject": "A", "predicate": "p", "object": "A",
             "operator": "bogus", "value": 1},
            {"subject": "A", "predicate": "p", "object": "Missing", "operator": "some"},
            {"subject": "A", "predicate": "p", "object": "A",
             "operator": "min", "value": -1},
            {"subject": "A", "predicate": "p", "object": "A",
             "operator": "max", "value": True},
            {"subject": "A", "predicate": "p", "object": None,
             "operator": "exactly", "value": 2},
            {"subject": "A", "predicate": "p", "object": "A",
             "property_kind": "data_property", "operator": "some"},
            {"subject": "A", "predicate": "ghost", "object": "A", "operator": "some"},
        ],
        "disjoints": [{"subject": "A", "object": "Ghost"}, {"subject": "Ghost", "object": "A"}],
        "equivalents": [{"subject": "A", "object": "Ghost"}],
        "subproperties": [{"subject": "p", "object": "Ghost"}, {"subject": "Ghost", "object": "p"}],
        "inverses": [{"subject": "p", "object": "Ghost"}],
        "characteristics": [
            {"subject": "p", "object": "BogusProperty"},
            {"subject": "p", "object": "FunctionalProperty"},
            {"subject": "d", "object": "FunctionalProperty"},
            {"subject": "d", "object": "TransitiveProperty"},
            {"subject": "Ghost", "object": "FunctionalProperty"},
        ],
    }
    base = "https://example.org/o#"
    graph = compiler.compile_graph(answer, base)
    a, p, d = URIRef(base + "A"), URIRef(base + "p"), URIRef(base + "d")
    assert not list(graph.triples((a, RDFS.subClassOf, a)))
    assert not list(graph.triples((p, RDFS.domain, None)))
    assert not list(graph.triples((p, RDFS.range, None)))
    assert not list(graph.triples((d, RDFS.domain, None)))
    assert (d, RDFS.range, XSD.string) in graph
    assert (p, RDF.type, OWL.FunctionalProperty) in graph
    assert (d, RDF.type, OWL.FunctionalProperty) in graph
    assert not list(graph.triples((p, OWL.inverseOf, None)))
    assert any(o == Literal(2, datatype=XSD.nonNegativeInteger)
               for _, _, o in graph.triples((None, OWL.cardinality, None)))
    assert any(o == XSD.string for _, _, o in graph.triples((None, OWL.onDataRange, None)))
    assert len(list(graph.triples((a, None, None)))) >= 1


def test_compile_answer_detects_serialization_mismatch(monkeypatch):
    answer = {"classes": [{"local_name": "A", "label": "A"}],
              "object_properties": [], "data_properties": []}
    real_parse = RDFGraph.parse

    def install(fail_at):
        state = {"calls": 0}

        def fake_parse(self, *args, **kwargs):
            state["calls"] += 1
            if state["calls"] == fail_at:
                return RDFGraph()
            return real_parse(self, *args, **kwargs)

        monkeypatch.setattr(RDFGraph, "parse", fake_parse)

    install(1)
    with pytest.raises(ValueError, match="RDF/XML"):
        compiler.compile_answer(answer, "https://example.org/o#")
    install(2)
    with pytest.raises(ValueError, match="Turtle"):
        compiler.compile_answer(answer, "https://example.org/o#")
