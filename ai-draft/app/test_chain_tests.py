"""测试生成阶段与 Themis 语法对齐测试：MASEO 分组输出、双格式归一化、阶段输入与决定调整。"""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

import contract
from app import agents, normalizers, tools
from app.context import RunContext
from app.workspace import Workspace


def _q(qid, text="订单产生排产任务"):
    return {"id": qid, "original_id": qid, "line": 1, "text": text,
            "fingerprint": contract.question_fingerprint(text)}


def _atoms():
    return [{"id": "Q1_a", "cq_id": "Q1", "text": "订单产生排产任务", "claRO": "42",
             "question_type": "domain"},
            {"id": "Q2_a", "cq_id": "Q2", "text": "订单使用设备", "claRO": "T0",
             "question_type": "domain"}]


def _terms():
    return {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": ["采购单"],
             "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [],
             "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "Device", "label": "设备", "aliases": [],
             "sources": ["Q2_a"], "question_ids": ["Q2"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "uses", "label": "使用", "aliases": [], "domain": "Order",
             "range": "Device", "sources": ["Q2_a"], "question_ids": ["Q2"]},
        ],
        "data_properties": [],
        "merges": [{"kept": "订单", "merged": ["采购单"]}],
        "pruned": [{"label": "临时类"}],
        "named_mentions": [{"text": "设备A", "from": "Q2_a"}],
    }


@pytest.mark.parametrize("expression", [
    "Order type Class", "produces type Property",
    "Order SubClassOf SchedTask", "Order subClassOf SchedTask",
    "Order SubClassOf SchedTask and Device", "Order subClassOf SchedTask and Device",
    "Order SubClassOf produces some SchedTask",
    "Order SubClassOf produces only SchedTask",
    "Order SubClassOf produces only SchedTask or Device",
    "Order SubClassOf produces min 1 SchedTask",
    "Order SubClassOf produces max 2 SchedTask",
    "Order SubClassOf produces exactly 1 SchedTask",
    "Order disjointWith Device", "Order equivalentTo SchedTask",
    "produces domain Order", "produces range SchedTask", "orderNo range xsd:string",
    "Order produces SchedTask", "Order uses Device", "Order orderNo integer",
    "Order orderNo xsd:dateTime", "produces characteristic symmetricProperty",
])
def test_themis_syntax_accepts_maseo_forms(expression):
    assert contract.themis_syntax_supported(expression)


@pytest.mark.parametrize("expression", [
    "", "   ", "Order", "Order produces", "Order some Task",
    "Order subClassOf produces min x SchedTask",
    "Order subClassOf produces min -1 SchedTask",
    "Order type Foo", "Order characteristic FunctionalProperty",
    "Order produces SchedTask extra",
])
def test_themis_syntax_rejects_invalid_forms(expression):
    assert not contract.themis_syntax_supported(expression)


def test_normalize_tests_accepts_maseo_grouped_and_flat():
    questions = [_q("Q1"), _q("Q2", "订单使用设备")]
    raw = {"tests": [
        {"cq_id": "Q1", "tests": [
            " Order produces SchedTask ", "Order produces SchedTask", "", None, "Order type Class"]},
        {"cq_id": "Q1_a", "tests": "Order SubClassOf produces some SchedTask"},
        {"cq_id": "ghost", "tests": ["Ghost type Class"]},
        {"question_id": "Q2", "covers": "Q2_a", "expression": "Order uses Device",
         "rationale": "关系"},
        "not-an-object", 42,
    ]}
    data = normalizers.normalize_tests(raw, questions, _atoms())
    assert [row["question_id"] for row in data["tests"]] == ["Q1", "Q1", "Q1", "Q2"]
    assert [row["expression"] for row in data["tests"]] == [
        "Order produces SchedTask", "Order type Class",
        "Order SubClassOf produces some SchedTask", "Order uses Device"]
    assert [row["test_id"] for row in data["tests"]] == ["t-1", "t-2", "t-3", "t-4"]
    assert all(row["syntax_supported"] for row in data["tests"])
    assert data["tests"][0]["covers"] == "" and data["tests"][3]["covers"] == "Q2_a"
    assert data["tests"][3]["rationale"] == "关系"
    assert data["skipped_reason"] is None


def test_normalize_tests_grouped_with_unknown_question_or_bad_shape_is_dropped():
    questions = [_q("Q1")]
    data = normalizers.normalize_tests(
        {"tests": [
            {"cq_id": "Q9", "tests": ["Order type Class"]},
            {"cq_id": "Q1", "tests": []},
            {"cq_id": "Q1", "tests": [123, None, {"bad": 1}]},
            {"cq_id": "Q1", "tests": [""]},
            {"question_id": "Q1", "covers": "Q2_a", "expression": "Order type Class"},
            "not-an-object",
        ]},
        questions, _atoms())
    assert data["tests"] == []


def _stage_ws(tmp_path, name):
    ws = Workspace(name, tmp_path)
    ws.write_json("atoms.json", {"atoms": _atoms()})
    ws.write_json("cq_refined_terms.json", _terms())
    ws.write_json("axiom.json", {
        "raw": {}, "axioms": [
            {"axiom_id": "ax-1", "kind": "object_property", "subject": "Order",
             "predicate": "produces", "object": "SchedTask", "sources": ["Q1_a"],
             "question_ids": ["Q1"], "cardinality": "required"}],
        "rules": [{"rule_id": "card-1", "kind": "cardinality", "question_id": "Q1",
                   "question": "每个订单都必须至少关联一个排产任务吗？"}],
        "changes": [], "discarded": [],
    })
    return ws


def test_stage_tests_sends_maseo_input_and_saves_grouped_output(tmp_path):
    ws = _stage_ws(tmp_path, "tests-grouped")
    questions = [_q("Q1"), _q("Q2", "订单使用设备")]
    ctx = RunContext({"questions": questions}, ws)
    grouped = {"tests": [
        {"cq_id": "Q1", "tests": [
            "Order produces SchedTask", "produces domain Order", "produces range SchedTask",
            "Order SubClassOf produces min 1 SchedTask", "Order type Class",
            "SchedTask type Class"]},
        {"cq_id": "Q2", "tests": ["Order uses Device", "uses domain Order", "uses range Device"]},
    ]}
    ctx.client.chat_json = AsyncMock(return_value=grouped)
    asyncio.run(agents.stage_tests(ctx))
    payload = json.loads(ctx.client.chat_json.await_args.args[1])
    assert set(payload) == {"questions", "atoms", "terms"}
    assert "axioms" not in payload and "rules" not in payload
    assert set(payload["terms"]) == {"classes", "object_properties", "data_properties"}
    assert payload["atoms"][0]["claRO"] == "42"
    assert payload["atoms"][0]["template"]
    saved = ws.read_json("tests.json")
    assert len(saved["tests"]) == 9
    assert all(row["syntax_supported"] for row in saved["tests"])
    assert {row["question_id"] for row in saved["tests"]} == {"Q1", "Q2"}
    events = [json.loads(line) for line in (ws.read_text("events.jsonl") or "").splitlines()
              if line.strip()]
    call = next(e for e in events if e["type"] == "agent.call" and e["actor"] == "TestGeneration")
    assert call["data"] == {"tests": 9, "supported": 9}
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "tests")
    assert stage["status"] == "finish" and "9 条 Themis 测试" in stage["detail"]


def test_stage_tests_legacy_flat_output_and_malformed_response(tmp_path):
    ws = _stage_ws(tmp_path, "tests-flat")
    questions = [_q("Q1"), _q("Q2", "订单使用设备")]
    ctx = RunContext({"questions": questions}, ws)
    ctx.client.chat_json = AsyncMock(return_value={"tests": [
        {"question_id": "Q1", "covers": "Q1_a", "expression": "Order type Class"}]})
    asyncio.run(agents.stage_tests(ctx))
    saved = ws.read_json("tests.json")
    assert [row["expression"] for row in saved["tests"]] == ["Order type Class"]
    assert saved["tests"][0]["covers"] == "Q1_a"

    ws = _stage_ws(tmp_path, "tests-malformed")
    ctx = RunContext({"questions": questions}, ws)
    ctx.client.chat_json = AsyncMock(return_value={"tests": [
        {"cq_id": "Q1", "tests": []}, {"question_id": "ghost", "expression": "X"}]})
    asyncio.run(agents.stage_tests(ctx))
    saved = ws.read_json("tests.json")
    assert saved["tests"] == []


def test_adjust_tests_for_decisions_handles_uppercase_subclassof():
    existing = {"tests": [
        {"test_id": "t-1", "question_id": "Q1",
         "expression": "Order SubClassOf uses min 1 Device"},
        {"test_id": "t-2", "question_id": "Q1", "expression": "Order type Class"},
    ]}
    derived = {"rules": [
        {"kind": "cardinality", "status": "decided", "decision": "optional",
         "question_id": "Q1", "subject": "Order", "predicate": "uses", "object": "Device"},
        {"kind": "cardinality", "status": "decided", "decision": "required",
         "question_id": "Q1", "subject": "Order", "predicate": "produces", "object": "SchedTask"},
    ]}
    adjusted = normalizers.adjust_tests_for_decisions(existing, derived)
    expressions = [row["expression"] for row in adjusted["tests"]]
    assert "Order SubClassOf uses min 1 Device" not in expressions
    assert "Order subClassOf produces min 1 SchedTask" in expressions
    assert all(row["syntax_supported"] for row in adjusted["tests"])


def test_themis_test_accepts_maseo_forms_and_passes(monkeypatch):
    tests = [
        {"test_id": "t-1", "question_id": "Q1", "expression": "Order produces SchedTask"},
        {"test_id": "t-2", "question_id": "Q1", "expression": "produces domain Order"},
        {"test_id": "t-3", "question_id": "Q1", "expression": "produces range SchedTask"},
        {"test_id": "t-4", "question_id": "Q1",
         "expression": "Order SubClassOf produces min 1 SchedTask"},
        {"test_id": "t-5", "question_id": "Q1", "expression": "Order type Class"},
        {"test_id": "t-6", "question_id": "Q1", "expression": "produces type Property"},
    ]
    verdicts = {row["expression"]: "Passed" for row in tests}

    class Fake:
        def __init__(self, rc=0, out=b"", err=b""):
            self.returncode, self.stdout, self.stderr = rc, out, err

    def fake_run(image, xml, args, timeout=None):
        rows = [{"Test": item, "Results": [{"Result": verdicts[item]}]} for item in args]
        return Fake(0, json.dumps(rows, ensure_ascii=False).encode(), b"")

    monkeypatch.setattr(tools, "run_offline", fake_run)
    result = tools.themis_test("<rdf/>", tests)
    assert result["kind"] == "pass" and result["code"] == "passed"
    assert result["data"]["passed"] == 6 and result["data"]["effective"] == 6
    assert all(row["outcome"] == "passed" for row in result["data"]["results"])


def test_stage_generate_sends_maseo_input_and_keeps_output_contract(tmp_path):
    ws = _stage_ws(tmp_path, "generate-input")
    ws.write_json("tests.json", {"tests": [
        {"test_id": "t-1", "question_id": "Q1", "covers": "Q1_a",
         "expression": "Order type Class", "rationale": "类型"},
        {"test_id": "t-2", "question_id": "Q1", "covers": "", "expression": ""},
    ]})
    questions = [_q("Q1"), _q("Q2", "订单使用设备")]
    ctx = RunContext({"questions": questions, "base_uri": "https://example.org/onto#"}, ws)
    ctx.client.chat_json = AsyncMock(return_value={
        "classes": [
            {"local_name": "Order", "aliases": ["订单X"], "comment": "订单说明"},
            {"local_name": "Ghost", "aliases": ["幽灵"], "comment": "不应进入结果"},
        ],
        "object_properties": [
            {"local_name": "produces", "aliases": ["产出"], "rationale": "订单产生排产任务"},
        ],
        "data_properties": [],
    })
    asyncio.run(agents.stage_generate(ctx))
    payload = json.loads(ctx.client.chat_json.await_args.args[1])
    assert set(payload) == {"questions", "atoms", "terms", "axioms", "rules", "tests", "base_uri"}
    assert set(payload["terms"]) == {"classes", "object_properties", "data_properties"}
    assert "merges" not in payload["terms"] and "pruned" not in payload["terms"]
    assert payload["atoms"][0]["claRO"] == "42" and payload["atoms"][0]["template"]
    assert payload["tests"] == [{"question_id": "Q1", "covers": "Q1_a",
                                 "expression": "Order type Class"}]
    assert payload["base_uri"] == "https://example.org/onto#"
    assert payload["axioms"][0]["axiom_id"] == "ax-1"
    saved = ws.read_json("answer.json")
    assert {c["local_name"] for c in saved["classes"]} == {"Order", "SchedTask", "Device"}
    order = next(c for c in saved["classes"] if c["local_name"] == "Order")
    assert order["comment"] == "订单说明"
    assert "采购单" in order["aliases"] and "订单X" in order["aliases"]
    produces = next(p for p in saved["object_properties"] if p["local_name"] == "produces")
    assert produces["rationale"] == "订单产生排产任务"
    assert ws.exists("draft_initial.owl") and ws.exists("draft.owl") and ws.exists("draft.ttl")
