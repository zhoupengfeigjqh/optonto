"""跨阶段来源、候选隔离和恢复边界回归。"""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from app import agents, axioms, config, normalizers, rules
from app.answer import normalize_answer
from app.context import RunContext, validate_response
from app.workspace import StageError, Workspace


def test_source_binding_and_candidate_removal():
    questions = [{"id": q, "text": "订单关联客户", "fingerprint": q} for q in ("Q1", "Q2")]
    atoms = [{"id": q["id"] + "_a", "cq_id": q["id"]} for q in questions]
    rows = [{"name": name, "kind": kind, "from": atom["id"], "domain": "订单", "range": "客户"}
            for atom in atoms for name, kind in (("订单", "class"), ("客户", "class"),
                                                ("关联", "object_property"))]
    terms = rules.build_binding_terms({"terms": rows}, atoms)
    for item in terms["classes"] + terms["object_properties"]:
        assert item["question_ids"] == ["Q1", "Q2"]
    relation = {"kind": "object_property", "subject": "订单", "predicate": "关联", "object": "客户"}
    raw = {"axioms": [dict(relation, sources=[a["id"]]) for a in atoms]}
    result = axioms.derive_axioms(raw, terms, atoms, questions)
    assert len(result["axioms"]) == 1
    assert result["axioms"][0]["question_ids"] == ["Q1", "Q2"]
    # 公理阶段不再产出候选关系：raw 中的 candidates 被忽略，也不写入关系
    raw = {"candidates": [dict(relation, sources=["Q2_a"])]}
    result = axioms.derive_axioms(raw, terms, atoms, questions)
    assert "candidates" not in result and not result["axioms"]
    assert not normalize_answer(None, terms, result, questions)["relations"]
    bad = {"tests": [{"question_id": "Q1", "covers": "Q2_a", "expression": "Order type Class"}]}
    assert not normalizers.normalize_tests(bad, questions, atoms)["tests"]
    ambiguous = {"terms": [{"name": "订单", "kind": "class"}]}
    assert not normalizers.normalize_identification(ambiguous, rows, ["Q1_a", "Q2_a"])["terms"]


def test_partial_revision_resumes_only_missing_questions(tmp_path):
    ws = Workspace("partial", tmp_path)
    ws.write_json("atoms.json", {"atoms": [{"id": "Q1_a", "cq_id": "Q1", "text": "设备？"}], "warnings": []})
    questions = [{"id": "Q1", "text": "设备？"}, {"id": "Q2", "text": "订单？"}]
    ctx = RunContext({"parent_run_id": "parent", "resume": True, "questions": questions}, ws)
    ctx.client.chat_json = AsyncMock(return_value={"atoms": [{"text": "订单？"}]})
    asyncio.run(agents.stage_atomize(ctx))
    ctx.client.chat_json.assert_awaited_once()
    saved = ws.read_json("atoms.json")
    assert [a["cq_id"] for a in saved["atoms"]] == ["Q1", "Q2"]
    assert "clarifications" not in saved


def test_corrupt_response_does_not_rebill(tmp_path):
    ws = Workspace("broken", tmp_path)
    ws.write_text("responses/terms.extraction.json", "{")
    ctx = RunContext({}, ws)
    ctx.client.chat_json = AsyncMock()
    with pytest.raises(StageError, match="损坏"):
        asyncio.run(ctx.agent_json("terms", "TermExtraction", "", "", key="terms.extraction"))
    ctx.client.chat_json.assert_not_called()


@pytest.mark.parametrize("bad", [[], {}, {"classes": ["A"]}, {"classes": [{"sources": "Q1_a"}]}])
def test_refinement_rejects_malformed_collections(bad):
    with pytest.raises(StageError):
        validate_response("TermRefinement", bad)


def test_unbound_and_oversized_inputs_are_visible():
    raw = {"object_properties": [{"label": "产生", "domain": "未知", "range": "订单"}]}
    assert rules.normalize_refined_terms(raw, [])["unbound_properties"][0]["label"] == "产生"
    atoms = normalizers.normalize_atoms({"atoms": [{"text": str(i)} for i in range(7)]}, {"id": "Q1", "text": "完整原题"})
    assert [a["text"] for a in atoms["atoms"]] == ["完整原题"]
    assert atoms["warnings"] and "clarifications" not in atoms


def test_minimal_split_and_fallback():
    q = {"id": "Q", "text": "订单类型和优先级是什么？"}
    raw = {"atoms": [{"text": "订单类型？"}, {"text": "订单类型?"}, {"text": "订单优先级？"}]}
    result = normalizers.normalize_atoms(raw, q)
    assert [a["id"] for a in result["atoms"]] == ["Q_a", "Q_b"]
    assert all("recomposition" not in a for a in result["atoms"])
    for response in ({}, {"atoms": [{"text": "改写"}]}):
        atom, = normalizers.normalize_atoms(response, q)["atoms"]
        assert atom["text"] == q["text"]


def test_reuse_one_question_and_glossary(tmp_path):
    questions = [{"id": "Q1", "text": "订单类型？"}, {"id": "Q2", "text": "库存？"}]
    payload = {"questions": questions, "aux": {"glossary": "订单：销售订单\n名称：不相关", "doc": "不要发送"}}
    def run(name, data):
        ctx = RunContext(data, Workspace(name, tmp_path))
        ctx.client.chat_json = AsyncMock(return_value={"atoms": [{"text": "单题"}]})
        asyncio.run(agents.stage_atomize(ctx))
        return ctx.ws.read_json("atoms.json"), ctx.client.chat_json
    first, mock = run("first", payload)
    assert mock.await_count == 2
    sent = str(mock.await_args_list[0])
    assert "销售订单" in sent and "不相关" not in sent and "不要发送" not in sent
    changed = [questions[0], dict(questions[1], text="数量？")]
    second, mock = run("second", dict(payload, questions=changed, previous_atoms=first))
    assert mock.await_count == 1 and "数量" in str(mock.await_args)
    assert second["atoms"][0] == first["atoms"][0]
    _, mock = run("third", dict(payload, previous_atoms=first, review_context={"Q1": ["仅销售"]}))
    assert mock.await_count == 1 and "仅销售" in str(mock.await_args)


def test_atomize_ignores_clarifications(tmp_path):
    question = {"id": "Q1", "text": "交付数量？"}
    ctx = RunContext({"questions": [question]}, Workspace("meaning", tmp_path))
    ctx.client.chat_json = AsyncMock(return_value={"atoms": [], "clarifications": ["计划还是实际？", "计划还是实际?"]})
    asyncio.run(agents.stage_atomize(ctx))
    ctx.client.chat_json.assert_awaited_once()
    saved = ctx.ws.read_json("atoms.json")
    assert "clarifications" not in saved
    assert [a["text"] for a in saved["atoms"]] == ["交付数量？"]


def test_axioms_stage_always_runs_even_if_option_false(tmp_path):
    question = {"id": "Q1", "text": "订单可以产生哪些排产任务？"}
    ws = Workspace("axioms-always", tmp_path)
    ws.write_json("atoms.json", {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1", "text": "订单可以产生哪些排产任务？", "question_type": "domain"}]})
    ws.write_json("cq_refined_terms.json", {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "sources": ["Q1_a"], "question_ids": ["Q1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "sources": ["Q1_a"], "question_ids": ["Q1"], "description": ""},
        ],
        "data_properties": [], "unbound_properties": [], "merges": [], "pruned": [], "named_mentions": [],
    })
    ctx = RunContext({"questions": [question], "mode": "custom", "options": {"axioms": False}}, ws)
    ctx.client.chat_json = AsyncMock(return_value={"axioms": [
        {"kind": "object_property", "subject": "订单", "predicate": "产生", "object": "排产任务",
         "sources": ["Q1_a"], "rationale": "关系"}], "candidates": [], "clarifications": []})
    asyncio.run(agents.stage_axioms(ctx))
    ctx.client.chat_json.assert_awaited_once()
    saved = ws.read_json("axiom.json")
    assert [a["kind"] for a in saved["axioms"]] == ["object_property"]


def test_axioms_without_atoms_finishes_with_fallback_clarification(tmp_path):
    question = {"id": "Q1", "text": "交付数量？"}
    ws = Workspace("axioms-empty", tmp_path)
    ws.write_json("atoms.json", {"atoms": []})
    ctx = RunContext({"questions": [question]}, ws)
    asyncio.run(agents.stage_axioms(ctx))
    saved = ws.read_json("axiom.json")
    assert [r["kind"] for r in saved["rules"]] == ["clarification"]
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "axioms")
    assert stage["status"] == "finish"


def test_axioms_reruns_when_previous_record_was_skipped(tmp_path):
    question = {"id": "Q1", "text": "订单可以产生哪些排产任务？"}
    ws = Workspace("axioms-legacy-skip", tmp_path)
    ws.patch_status(stages=[{"key": "axioms", "status": "skip"}])
    ws.write_json("atoms.json", {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1", "text": "订单可以产生哪些排产任务？", "question_type": "domain"}]})
    ws.write_json("cq_refined_terms.json", {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "sources": ["Q1_a"], "question_ids": ["Q1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "sources": ["Q1_a"], "question_ids": ["Q1"], "description": ""},
        ],
        "data_properties": [], "unbound_properties": [], "merges": [], "pruned": [], "named_mentions": [],
    })
    ws.write_json("axiom.json", {"raw": {}})
    ctx = RunContext({"questions": [question], "resume": True}, ws)
    assert not ctx.stage_done("axioms")
    ctx.client.chat_json = AsyncMock(return_value={"axioms": [
        {"kind": "object_property", "subject": "订单", "predicate": "产生", "object": "排产任务",
         "sources": ["Q1_a"], "rationale": "关系"}], "candidates": [], "clarifications": []})
    asyncio.run(agents.stage_axioms(ctx))
    ctx.client.chat_json.assert_awaited_once()
    saved = ws.read_json("axiom.json")
    assert [a["kind"] for a in saved["axioms"]] == ["object_property"]


def test_specification_atom_blocks_run_and_logs_suggestion(tmp_path):
    question = {"id": "Q1", "text": "如何在本体中表达订单状态？"}
    ctx = RunContext({"questions": [question]}, Workspace("spec-block", tmp_path))
    ctx.client.chat_json = AsyncMock(return_value={"atoms": [
        {"text": "订单状态在本体中用哪个属性表示？", "question_type": "specification"}]})
    with pytest.raises(StageError) as caught:
        asyncio.run(agents.stage_atomize(ctx))
    error = caught.value
    assert error.code == "specification_cq" and "Q1" in error.message
    assert error.details[0]["cq_id"] == "Q1"
    assert "请改写为领域问题" in error.details[0]["suggestion"]
    saved = ctx.ws.read_json("atoms.json")
    assert saved["atoms"][0]["question_type"] == "specification"
    events = [json.loads(line) for line in (ctx.ws.read_text("events.jsonl") or "").splitlines() if line.strip()]
    blocked = [event for event in events if event.get("type") == "specification.blocked"]
    assert blocked and "Q1" in blocked[0]["detail"] and "修改建议" in blocked[0]["detail"]


def test_reused_specification_atoms_also_block(tmp_path):
    ws = Workspace("reused-spec", tmp_path)
    ws.write_json("atoms.json", {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1", "text": "如何导出？", "question_type": "specification"}]})
    ctx = RunContext({"reuse": {"source_run_id": "parent"},
                      "questions": [{"id": "Q1", "text": "如何导出？"}]}, ws)
    with pytest.raises(StageError) as caught:
        asyncio.run(agents.stage_atomize(ctx))
    assert caught.value.code == "specification_cq"
    assert caught.value.details[0]["atoms"][0]["text"] == "如何导出？"


def test_oversized_atoms_keep_specification_for_block():
    raw = {"atoms": [{"text": str(i)} for i in range(6)] + [
        {"text": "建模表达", "question_type": "specification"}]}
    result = normalizers.normalize_atoms(raw, {"id": "Q1", "text": "完整原题"})
    assert [a["text"] for a in result["atoms"]] == ["建模表达"]
    assert result["atoms"][0]["question_type"] == "specification"
    assert any("specification" in warning for warning in result["warnings"])


def test_report_lists_blocked_specification_details():
    from app import report
    md = report.build_report_markdown(
        run_id="r1", status="failed", delivery=None,
        error={"code": "specification_cq", "message": "存在 specification 问题（Q1）",
               "details": [{"cq_id": "Q1", "question": "如何表达？",
                            "atoms": [{"id": "Q1_a", "text": "用哪个属性？"}],
                            "suggestion": "请改写为领域问题"}]},
        stages=[], question_items=[], checks=[], derived={}, corrections=[],
        provider="online", model="m", mode="standard", base_uri="https://example.org/o#",
        aux=None,
    )
    assert "存在 specification 的 CQ（已阻断）" in md
    assert "Q1_a" in md and "修改建议：请改写为领域问题" in md


def test_numbered_question_keeps_model_rewrite():
    q = {"id": "CQ1", "text": "CQ1：一个订单明细包含哪些货品？"}
    raw = {"atoms": [{"text": "订单明细包含哪些货品？", "claRO": "39"}]}
    result = normalizers.normalize_atoms(raw, q)
    atom, = result["atoms"]
    assert atom["text"] == raw["atoms"][0]["text"] and atom["claRO"] == "39"
    assert atom["cq_id"] == "CQ1" and not result["warnings"]


def test_duplicate_clarification():
    q = {"id": "Q1", "text": "交付数量是多少？"}
    result = normalizers.normalize_atoms({"atoms": [{"text": q["text"]}]}, q)
    raw = {"clarifications": [
        {"question": "实际数还是计划数？", "sources": ["Q1_a"]},
        {"question": "实际数还是计划数?", "sources": ["Q1_a"]},
    ]}
    derived = axioms.derive_axioms(raw, {}, result["atoms"], [q])
    assert len(derived["rules"]) == 1


def test_failed_split_retains_confirmed_facts(tmp_path):
    payload = {"questions": [{"id": "Q1", "text": "交付数量？"}], "review_context": {"Q1": ["实际数量"]}}
    ctx = RunContext(payload, Workspace("fallback", tmp_path))
    ctx.agent_json = AsyncMock(side_effect=StageError("invalid_response", "格式错误"))
    asyncio.run(agents.stage_atomize(ctx))
    saved = ctx.ws.read_json("atoms.json")
    assert saved["warnings"] and not saved["input_keys"]
    assert saved["atoms"][0]["text"] == "交付数量？"
    assert "实际数量" in agents._domain_questions(ctx)[0]["text"]


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_full_claro_in_one_call(tmp_path, lang):
    from app import claro
    question = {"id": "Q1", "text": "订单主要分哪几类？"}
    ctx = RunContext({"questions": [question], "claro_lang": lang}, Workspace("full", tmp_path))
    ctx.client.chat_json = AsyncMock(return_value={"atoms": [{"text": "订单有哪些主要类型？", "claRO": 42}]})
    asyncio.run(agents.stage_atomize(ctx))
    ctx.client.chat_json.assert_awaited_once()
    prompt = ctx.client.chat_json.await_args.args[0]
    assert claro.atomic_block(lang) in prompt and len(claro.atomic_templates(lang)) == 67
    atom, = ctx.ws.read_json("atoms.json")["atoms"]
    assert atom["claRO"] == "42" and atom["text"] == "订单有哪些主要类型？"
    assert ctx.questions[0]["text"] == "订单主要分哪几类？"
    assert agents._model_atoms([atom])[0]["text"] == atom["text"]


def test_term_input_carries_original_question_and_template(tmp_path):
    ctx = RunContext({"questions": [{"id": "Q1", "text": "订单有哪些类型？"}], "claro_lang": "zh"},
                     Workspace("term-input", tmp_path))
    atoms = [{"id": "Q1_a", "cq_id": "Q1", "text": "订单有哪些主要类型？",
              "claRO": "42", "question_type": "domain"}]
    groups = agents._term_questions(ctx, atoms)
    assert groups == [{
        "cq_id": "Q1", "question": "订单有哪些类型？",
        "atoms": [{"id": "Q1_a", "question": "订单有哪些主要类型？",
                   "claRO": "42", "template": "[EC1] 有哪些主要类型？"}],
    }]
    candidates = [{"name": "订单", "kind": "class", "from": "Q1_a"}]
    assert agents._term_questions(ctx, atoms, candidates=candidates)[0]["atoms"][0]["candidates"] == candidates


def test_term_stage_without_atoms_skips(tmp_path):
    ws = Workspace("term-empty", tmp_path)
    ws.write_json("atoms.json", {"atoms": []})
    ctx = RunContext({"questions": []}, ws)
    asyncio.run(agents.stage_terms(ctx))
    assert ws.read_json("cq_terms.json") == {"candidates": [], "named_mentions": []}
    assert ws.read_json("cq_identified_terms.json") == {"terms": [], "dropped": []}
    assert ws.read_json("cq_refined_terms.json")["classes"] == []


def test_axioms_stage_logs_discarded_items(tmp_path):
    question = {"id": "Q1", "text": "订单可以产生哪些排产任务？"}
    ws = Workspace("axioms-discarded", tmp_path)
    ws.write_json("atoms.json", {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1", "text": "订单可以产生哪些排产任务？", "question_type": "domain"}]})
    ws.write_json("cq_refined_terms.json", {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "sources": ["Q1_a"], "question_ids": ["Q1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "sources": ["Q1_a"], "question_ids": ["Q1"], "description": ""},
        ],
        "data_properties": [], "unbound_properties": [], "merges": [], "pruned": [], "named_mentions": [],
    })
    ctx = RunContext({"questions": [question], "mode": "custom"}, ws)
    ctx.client.chat_json = AsyncMock(return_value={"axioms": [
        {"kind": "object_property", "subject": "订单", "predicate": "产生", "object": "排产任务",
         "sources": ["Q1_a"]},
        {"kind": "subproperty", "subject": "produces", "object": "newGeneral", "sources": ["Q1_a"]},
        {"kind": "unknown", "sources": ["Q1_a"]},
    ], "clarifications": []})
    asyncio.run(agents.stage_axioms(ctx))
    saved = ws.read_json("axiom.json")
    assert len(saved["discarded"]) == 2
    events = [json.loads(line) for line in (ws.read_text("events.jsonl") or "").splitlines() if line.strip()]
    discarded = [event for event in events if event.get("type") == "axiom.discarded"]
    assert len(discarded) == 1
    assert discarded[0]["status"] == "warn"
    assert discarded[0]["data"] == {"count": 2, "by_reason": {"missing_property": 1, "unknown_kind": 1}}
    call = next(event for event in events
                if event.get("type") == "agent.call" and event.get("actor") == "AxiomGeneration")
    assert "2 条丢弃" in call["message"] and call["data"]["discarded"] == 2


def test_report_summarizes_discarded_items():
    from app import report
    md = report.build_report_markdown(
        run_id="r1", status="finish", delivery=None, error=None, stages=[], question_items=[],
        checks=[], derived={"discarded": [
            {"reason": "missing_property"}, {"reason": "missing_property"}, {"reason": "unknown_kind"}]},
        corrections=[], provider="online", model="m", mode="standard", base_uri="https://example.org/o#",
        aux=None,
    )
    assert "已丢弃未通过校验的公理/澄清：3 条（missing_property 2 条、unknown_kind 1 条），明细见 axiom.json" in md


def test_axioms_reuse_recomputes_and_logs_discarded(tmp_path):
    question = {"id": "Q1", "text": "订单可以产生哪些排产任务？"}
    ws = Workspace("axioms-reuse-discard", tmp_path)
    ws.write_json("atoms.json", {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1", "text": "订单可以产生哪些排产任务？", "question_type": "domain"}]})
    ws.write_json("cq_refined_terms.json", {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "sources": ["Q1_a"], "question_ids": ["Q1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "sources": ["Q1_a"], "question_ids": ["Q1"], "description": ""},
        ],
        "data_properties": [], "unbound_properties": [], "merges": [], "pruned": [], "named_mentions": [],
    })
    ws.write_json("axiom.json", {"raw": {"axioms": [
        {"kind": "subproperty", "subject": "produces", "object": "newGeneral", "sources": ["Q1_a"]},
    ]}})
    ctx = RunContext({"questions": [question], "resume": True}, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_axioms(ctx))
    ctx.client.chat_json.assert_not_awaited()
    saved = ws.read_json("axiom.json")
    assert [row["reason"] for row in saved["discarded"]] == ["missing_property"]
    events = [json.loads(line) for line in (ws.read_text("events.jsonl") or "").splitlines() if line.strip()]
    discarded = [event for event in events if event.get("type") == "axiom.discarded"]
    assert len(discarded) == 1 and discarded[0]["data"]["by_reason"] == {"missing_property": 1}
    assert saved["repair"] == {"triggered": False, "skipped": "reuse"}
    assert not [event for event in events if event.get("type") == "axiom.retry"]
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "axioms")
    assert "丢弃 1 条未通过校验项" in stage["detail"]


# ─── 公理修复重试 ────────────────────────────────────────────────────────────

_REPAIR_BAD = {"axioms": [
    {"kind": "subproperty", "subject": "produces", "object": "newGeneral", "sources": ["Q1_a"]},
], "clarifications": []}
_REPAIR_GOOD = {"axioms": [
    {"kind": "object_property", "subject": "订单", "predicate": "产生", "object": "排产任务",
     "sources": ["Q1_a"]},
], "clarifications": []}


def _repair_ctx(tmp_path, name, *, decisions=None):
    question = {"id": "Q1", "text": "订单可以产生哪些排产任务？"}
    ws = Workspace(name, tmp_path)
    ws.write_json("atoms.json", {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1", "text": "订单可以产生哪些排产任务？", "question_type": "domain"}]})
    ws.write_json("cq_refined_terms.json", {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "sources": ["Q1_a"], "question_ids": ["Q1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "sources": ["Q1_a"], "question_ids": ["Q1"], "description": ""},
        ],
        "data_properties": [], "unbound_properties": [], "merges": [], "pruned": [], "named_mentions": [],
    })
    payload = {"questions": [question], "mode": "custom"}
    if decisions is not None:
        payload["decisions"] = decisions
    return ws, RunContext(payload, ws)


def _events(ws):
    return [json.loads(line) for line in (ws.read_text("events.jsonl") or "").splitlines() if line.strip()]


def test_axioms_repair_retries_until_valid(tmp_path):
    ws, ctx = _repair_ctx(tmp_path, "axioms-repair-ok")
    ctx.client.chat_json = AsyncMock(side_effect=[
        _REPAIR_BAD, _REPAIR_BAD, _REPAIR_BAD, _REPAIR_GOOD])
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 4
    saved = ws.read_json("axiom.json")
    assert [a["kind"] for a in saved["axioms"]] == ["object_property"]
    repair = saved["repair"]
    assert repair["triggered"] is True and repair["rounds"] == 3
    assert repair["remaining_issues"] == 0 and repair["repaired"] is True
    assert repair["kept_attempt"] == "round-3"
    assert repair["reasons"] == {"missing_property": 1}
    events = _events(ws)
    assert len([e for e in events if e.get("type") == "axiom.retry"]) == 3
    assert len([e for e in events if e.get("type") == "axiom.repaired"]) == 1
    assert not [e for e in events if e.get("type") == "axiom.repair.failed"]
    prompt = ctx.client.chat_json.await_args_list[1].args[1]
    assert "validation_feedback" in prompt and "allowed_sources" in prompt
    assert "previous_attempt" in prompt and "修复模式" in ctx.client.chat_json.await_args_list[1].args[0]
    for round_no in (1, 2, 3):
        assert ws.exists(f"responses/axioms.repair.{round_no}.json")


def test_axioms_repair_stops_after_limit(tmp_path):
    ws, ctx = _repair_ctx(tmp_path, "axioms-repair-limit")
    ctx.client.chat_json = AsyncMock(side_effect=[_REPAIR_BAD] * 4)
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 4
    saved = ws.read_json("axiom.json")
    assert saved["repair"]["rounds"] == 3
    assert saved["repair"]["remaining_issues"] == 1
    assert saved["repair"]["repaired"] is False
    assert saved["repair"]["kept_attempt"] == "initial"
    assert [row["reason"] for row in saved["discarded"]] == ["missing_property"]
    events = _events(ws)
    assert len([e for e in events if e.get("type") == "axiom.retry"]) == 3
    failed = [e for e in events if e.get("type") == "axiom.repair.failed"]
    assert len(failed) == 1 and failed[0]["data"]["remaining"] == 1


def test_axioms_repair_keeps_best_attempt(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AXIOM_REPAIR_ROUNDS", 2)
    ws, ctx = _repair_ctx(tmp_path, "axioms-repair-best")
    initial = {"axioms": [
        {"kind": "subproperty", "subject": "produces", "object": "newGeneral", "sources": ["Q1_a"]},
        {"kind": "unknown", "sources": ["Q1_a"]},
    ]}
    better = _REPAIR_BAD
    worse = {"axioms": [
        {"kind": "unknown", "sources": ["Q1_a"]},
        {"kind": "subclass", "subject": "Order", "object": "Order", "sources": ["Q1_a"]},
        {"kind": "characteristic", "subject": "Ghost", "object": "FunctionalProperty", "sources": ["Q1_a"]},
    ]}
    ctx.client.chat_json = AsyncMock(side_effect=[initial, better, worse])
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 3
    saved = ws.read_json("axiom.json")
    assert saved["repair"]["kept_attempt"] == "round-1"
    assert saved["repair"]["remaining_issues"] == 1
    assert [row["reason"] for row in saved["discarded"]] == ["missing_property"]


def test_axioms_repair_failure_falls_back_without_transport_retry(tmp_path):
    from app.llm import ModelError
    ws, ctx = _repair_ctx(tmp_path, "axioms-repair-fallback")
    ctx.client.chat_json = AsyncMock(side_effect=[
        _REPAIR_BAD, ModelError("upstream_error", "HTTP 500")])
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 2
    saved = ws.read_json("axiom.json")
    assert saved["repair"]["triggered"] is True
    assert saved["repair"]["fallback"] is True
    assert saved["repair"]["rounds"] == 1
    assert saved["repair"]["repaired"] is False
    assert [row["reason"] for row in saved["discarded"]] == ["missing_property"]
    assert not ws.exists("responses/axioms.repair.1.json")
    events = _events(ws)
    failed = [e for e in events if e.get("type") == "axiom.repair.failed"]
    assert len(failed) == 1 and failed[0]["data"]["code"] == "upstream_error"


def test_axioms_repair_skipped_when_decisions_present(tmp_path):
    decisions = [{"rule_id": "unknown", "question_id": "Q1",
                  "question_fingerprint": "x", "choice": "confirm"}]
    ws, ctx = _repair_ctx(tmp_path, "axioms-repair-decisions", decisions=decisions)
    ctx.client.chat_json = AsyncMock(return_value=_REPAIR_BAD)
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 1
    saved = ws.read_json("axiom.json")
    assert saved["repair"]["triggered"] is False
    assert saved["repair"]["skipped"] == "decisions"
    assert not [e for e in _events(ws) if e.get("type") == "axiom.retry"]


def test_axioms_repair_reuses_cached_response(tmp_path):
    ws, ctx = _repair_ctx(tmp_path, "axioms-repair-cache")
    ws.write_json("responses/axioms.repair.1.json", _REPAIR_GOOD)
    ctx.client.chat_json = AsyncMock(return_value=_REPAIR_BAD)
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 1
    saved = ws.read_json("axiom.json")
    assert saved["repair"]["rounds"] == 1 and saved["repair"]["repaired"] is True
    assert [a["kind"] for a in saved["axioms"]] == ["object_property"]


def test_report_summarizes_axiom_repair():
    from app import report
    md = report.build_report_markdown(
        run_id="r1", status="finish", delivery=None, error=None, stages=[], question_items=[],
        checks=[], derived={"repair": {
            "triggered": True, "reasons": {"missing_property": 2, "unknown_kind": 1},
            "initial_issues": 3, "rounds": 2, "remaining_issues": 1,
            "fallback": False, "repaired": False,
        }},
        corrections=[], provider="online", model="m", mode="standard", base_uri="https://example.org/o#",
        aux=None,
    )
    assert "公理修复：触发 3 项（missing_property 2 项、unknown_kind 1 项）→ 重试 2 轮后剩余 1 项" in md

    md_fallback = report.build_report_markdown(
        run_id="r1", status="finish", delivery=None, error=None, stages=[], question_items=[],
        checks=[], derived={"repair": {
            "triggered": True, "reasons": {"missing_property": 1},
            "initial_issues": 1, "rounds": 1, "remaining_issues": 1,
            "fallback": True, "repaired": False,
        }},
        corrections=[], provider="online", model="m", mode="standard", base_uri="https://example.org/o#",
        aux=None,
    )
    assert "修复调用失败，已回退到上一版结果" in md_fallback


def test_axioms_stage_skips_model_when_terms_empty(tmp_path):
    question = {"id": "Q1", "text": "订单可以产生哪些排产任务？"}
    ws = Workspace("axioms-empty-terms", tmp_path)
    ws.write_json("atoms.json", {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1", "text": question["text"], "question_type": "domain"}]})
    ws.write_json("cq_refined_terms.json", {
        "classes": [], "object_properties": [], "data_properties": [],
        "unbound_properties": [], "merges": [], "pruned": [], "named_mentions": [],
    })
    ctx = RunContext({"questions": [question]}, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_axioms(ctx))
    ctx.client.chat_json.assert_not_called()
    saved = ws.read_json("axiom.json")
    assert saved["repair"]["skipped"] == "empty_terms" and not saved["repair"]["triggered"]
    assert not saved["axioms"] and [r["kind"] for r in saved["rules"]] == ["clarification"]
    events = [json.loads(line) for line in (ws.read_text("events.jsonl") or "").splitlines() if line.strip()]
    assert any(event.get("type") == "agent.call" and event.get("status") == "warn" for event in events)


def test_exclusion_contract_constants_and_snapshot_shape(tmp_path):
    import contract
    assert contract.EXCLUSION_REASONS == ("business_changed", "wrong_source", "modeling_error", "other")
    assert set(contract.EXCLUSION_REASON_LABELS) == set(contract.EXCLUSION_REASONS)
    assert contract.MAX_EXCLUSIONS == 20 and contract.MAX_EXCLUSION_NOTE == 500
    assert contract.CONFLICT_BUDGET_S == 45
    assert contract.CONFLICT_MAX_PROBES == 16 and contract.CONFLICT_MAX_CANDIDATES == 16
    ws = Workspace("shape-1", tmp_path)
    ws.write_json("status.json", {"run_id": "shape-1", "status": "succeeded"})
    # 终态快照字段形状由 package._final_snapshot 保证；这里校验默认空值契约
    ctx = RunContext({"run_id": "shape-1"}, ws)
    from app.package import _final_snapshot
    snapshot = _final_snapshot(ctx, status="succeeded", delivery=None, question_items=[],
                               artifacts=[], stats={}, error=None, finished_at="t")
    assert snapshot["conflict"] is None and snapshot["exclusions"] == []
    assert snapshot["actions"] == [] and snapshot["revision"] is None
    assert len(snapshot["stages"]) == 8

