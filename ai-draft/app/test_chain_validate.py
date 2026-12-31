"""validate 本地校验闭环与 MASEO 对齐测试：OOPS 严重度与解析健壮性、交付拦截、修正范围与闭环节奏。"""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

import contract
from app import compiler, config, report, tools, workflow
from app.context import RunContext
from app.normalizers import normalize_correction
from app.workspace import StageError, Workspace

def _q(qid="Q1", text="订单产生排产任务"):
    return {"id": qid, "original_id": qid, "line": 1, "text": text,
            "fingerprint": contract.question_fingerprint(text)}

def _terms():
    return {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "question_ids": ["Q1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "question_ids": ["Q1"]},
            {"local_name": "Device", "label": "设备", "aliases": [], "question_ids": ["Q1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "domain": "Order",
             "range": "SchedTask", "question_ids": ["Q1"]},
            {"local_name": "uses", "label": "使用", "domain": "Order",
             "range": "SchedTask", "question_ids": ["Q1"]},
            {"local_name": "relates", "label": "关联", "domain": "Order",
             "range": "SchedTask", "question_ids": ["Q1"]},
        ],
        "data_properties": [
            {"local_name": "orderNo", "label": "订单号", "domain": "Order",
             "range": "xsd:string", "question_ids": ["Q1"]},
            {"local_name": "code", "label": "编码", "domain": "Order",
             "range": "xsd:string", "question_ids": ["Q1"]},
        ],
    }

def _answer():
    return {
        "classes": [
            {"local_name": c["local_name"], "label": c["label"], "aliases": [], "comment": "",
             "sources": ["Q1"]} for c in _terms()["classes"]
        ],
        "object_properties": [
            {"local_name": p["local_name"], "label": p["label"], "aliases": [],
             "domain": p["domain"], "range": p["range"], "rationale": "", "sources": ["Q1"]}
            for p in _terms()["object_properties"]
        ],
        "data_properties": [
            {"local_name": p["local_name"], "label": p["label"], "aliases": [],
             "domain": p["domain"], "range": p["range"], "rationale": "", "sources": ["Q1"]}
            for p in _terms()["data_properties"]
        ],
        "subclasses": [], "relations": [], "restrictions": [], "disjoints": [],
        "equivalents": [], "subproperties": [], "inverses": [], "characteristics": [],
    }

# ─── OOPS! 严重度与解析健壮性 ────────────────────────────────────────────────

def test_oops_scan_flavored_keys_severity_and_accomp(monkeypatch):
    payload = {
        "checkers": [4, 10, 12, 13], "exceptions": [],
        "pitfalls": {
            "P04": [{"info": {"title": "Wrong pseudo-class", "importance": "CRITICAL",
                              "id": {"numeral": 4}}, "resources": [{"uri": "https://example.org/o#Order"}]}],
            "P10": [{"info": {"title": "Missing disjoint-ness", "importance": "IMPORTANT",
                              "accomp": "There are no owl:disjointWith axioms defined",
                              "id": {"numeral": 10, "flavor": None}}, "resources": []}],
            "P13-N": [{"info": {"title": "Inverse not declared", "importance": "MINOR",
                                "accomp": "No suggestion", "id": {"numeral": 13, "flavor": "N"}},
                       "resources": [{"uri": "https://example.org/o#produces"}]}],
            "P12": [{"info": {"title": "Minor twelve", "importance": "Minor"},
                     "resources": [{"uri": "https://example.org/o/Device"}]}],
        },
    }
    monkeypatch.setattr(tools, "_run_oops", lambda xml, rules: payload)
    result = tools.oops_scan("<rdf:RDF/>", [4, 10, 12, 13])
    assert result["kind"] == "fail" and result["code"] == "oops_pitfalls"
    assert result["data"]["blocking"] == 1 and result["data"]["count"] == 4
    assert "PP" not in result["detail"]
    assert "- P4 [CRITICAL] Wrong pseudo-class" in result["detail"]
    assert "P10" not in result["detail"]  # P10 已降级，不进阻断 detail
    assert "P13-N" not in result["detail"]  # MINOR 只记入 findings，不进阻断 detail
    codes = {f["code"]: f["rule"] for f in result["data"]["findings"]}
    assert codes == {"P4": "4", "P10": "10", "P13-N": "13", "P12": "12"}
    assert "produces" in next(f["resources"] for f in result["data"]["findings"] if f["code"] == "P13-N")

    # 无其他严重陷阱时：P10（Important）按业务域降级为仅提示，不阻断
    payload["pitfalls"] = {k: v for k, v in payload["pitfalls"].items() if k != "P04"}
    advisory_only = tools.oops_scan("<rdf:RDF/>", [4, 10, 12, 13])
    assert advisory_only["kind"] == "pass" and advisory_only["code"] == "oops_findings"
    assert advisory_only["data"]["blocking"] == 0
    assert "- P10 [IMPORTANT→提示] Missing disjoint-ness" in advisory_only["detail"]
    assert "1 项 Important 已按业务域降级" in advisory_only["summary"]

    payload["pitfalls"] = {}
    clean = tools.oops_scan("<rdf:RDF/>", [4, 10, 12, 13])
    assert clean["kind"] == "pass" and clean["code"] == "passed"

@pytest.mark.parametrize("payload", [
    None,
    {"checkers": ["x"], "exceptions": [], "pitfalls": {}},
    {"checkers": [12], "exceptions": [], "pitfalls": {"12": "bad"}},
    {"checkers": [12], "exceptions": [], "pitfalls": {"12": ["bad"]}},
    {"checkers": [12], "exceptions": [], "pitfalls": {"12": [{"info": "bad"}]}},
    {"checkers": [12], "exceptions": ["boom"], "pitfalls": {}},
])
def test_oops_scan_malformed_payload_returns_tool_error_without_raising(monkeypatch, payload):
    monkeypatch.setattr(tools, "_run_oops", lambda xml, rules: payload)
    result = tools.oops_scan("<rdf:RDF/>", [12])
    assert result["kind"] == "error" and result["code"] == "tool_error"

def test_oops_scan_non_dict_entries_resources_still_safe(monkeypatch):
    payload = {"checkers": [12], "exceptions": [], "pitfalls": {
        "P12": [{"info": {"title": "t", "importance": "MINOR"},
                 "resources": ["https://example.org/o#Order", {"uri": ""}]}]}}
    monkeypatch.setattr(tools, "_run_oops", lambda xml, rules: payload)
    result = tools.oops_scan("<rdf:RDF/>", [12])
    assert result["kind"] == "pass" and result["data"]["findings"][0]["resources"] == ["Order"]

# ─── 语法检查、交付拦截与报告 ────────────────────────────────────────────────

def test_syntax_check_rejects_zero_triples_and_bad_inputs(monkeypatch):
    xml = '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"/>'
    result = tools.syntax_check(xml, "")
    assert result["kind"] == "fail" and "三元组数量为 0" in result["summary"]
    assert tools.syntax_check('<owl:Ontology xmlns:owl="http://www.w3.org/2002/07/owl#"/>', "")["summary"] == "RDF/XML 根元素不是 rdf:RDF"
    one_triple = ('<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
                  '<rdf:Description rdf:about="urn:x"><rdf:type rdf:resource="http://www.w3.org/2002/07/owl#Class"/>'
                  '</rdf:Description></rdf:RDF>')
    assert tools.syntax_check(one_triple, "not : turtle :")["summary"] == "Turtle 无法解析"
    rows = [{"question_id": "Q1", "expression": "Order type Class"},
            {"question_id": "Q1", "expression": "Order SubClassOf SchedTask"},
            {"question_id": "Q1", "expression": "bad some"}]
    monkeypatch.setattr(tools, "_themis_verdicts",
                        lambda x, exprs: [{"expression": e, "verdict": None, "error": "boom"} for e in exprs])
    err = tools.themis_test("<r/>", rows)
    assert err["kind"] == "error" and err["code"] == "tool_unavailable"
    monkeypatch.setattr(tools, "_themis_verdicts", lambda x, exprs: [
        {"expression": exprs[0], "verdict": "Passed", "error": None},
        {"expression": exprs[1], "verdict": "Absent", "error": None}])
    failed = tools.themis_test("<r/>", rows)
    assert failed["kind"] == "fail" and "语法不支持（未计通过）" in failed["detail"]

def _pass_checks():
    return [{"tool": t, "kind": "pass"} for t in contract.VALIDATION_ORDER]

def test_delivery_blocks_passed_auto_when_optional_tool_fails():
    question = {"id": "Q1", "text": "订单产生排产任务", "statuses": {"pending_confirmation": False}, "rules": [],
                "coverage": {"state": "covered"},
                "effective_tests": {"count": 1, "state": "passed"}}
    checks = _pass_checks()
    checks[3] = {"tool": "oops_scan", "kind": "fail", "code": "oops_pitfalls", "summary": "1 项严重陷阱",
                 "detail": "- P10 [IMPORTANT] Missing disjoint-ness",
                 "data": {"findings": [{"code": "P13-N", "rule": "13", "importance": "MINOR",
                                        "title": "Inverse", "resources": ["produces"], "accomp": "hint"}]}}
    result = contract.determine_delivery(checks=checks, questions=[question])
    assert result["delivery_status"] == "pending_review"
    assert "failed:oops_scan" in result["flags"] and result["delivery_status"] != "passed_auto"
    assert "OOPS! 陷阱" in contract.scope_text({"checks": checks})

    md = report.build_report_markdown(
        run_id="r1", status="succeeded", delivery=result, error=None,
        stages=[], question_items=[question], checks=checks, derived={}, corrections=[],
        provider="online", model="m", mode="standard", base_uri="https://example.org/o#", aux=None)
    assert "OOPS! 陷阱未通过：1 项严重陷阱" in md and "- 无未决项。" not in md
    assert "P13-N [MINOR] Inverse：produces" in md and "  - - P10" not in md

# ─── normalize_correction 受控扩展公理 ───────────────────────────────────────

def test_normalize_correction_supports_controlled_axiom_additions():
    terms = _terms()
    current = _answer()
    current["restrictions"].append({
        "axiom_id": "old-r", "subject": "Order", "predicate": "produces", "object": "SchedTask",
        "property_kind": "object_property", "operator": "only", "value": None, "sources": ["Q1"]})
    raw = {
        "restrictions": [
            {"subject": "Order", "predicate": "produces", "object": "SchedTask",
             "operator": "some", "sources": ["Q1", "bad"], "rationale": " 存在关系 "},
            {"subject": "Order", "predicate": "produces", "object": "SchedTask", "operator": "some"},
            {"subject": "Order", "predicate": "produces", "object": "SchedTask",
             "operator": "min", "value": 1},
            {"subject": "Order", "predicate": "produces", "object": "Ghost", "operator": "only"},
            {"subject": "Ghost", "predicate": "produces", "object": "SchedTask", "operator": "some"},
            {"subject": "Order", "predicate": "ghostProp", "object": "SchedTask", "operator": "some"},
            {"subject": "Order", "predicate": "orderNo", "object": None, "operator": "only",
             "property_kind": "data_property"},
            {"subject": "Order", "predicate": "orderNo", "object": "xsd:date",
             "operator": "only", "property_kind": "data_property"},
        ],
        "disjoints": [{"subject": "Order", "object": "Device"}, {"subject": "Device", "object": "Order"},
                      {"subject": "Order", "object": "Order"}, {"subject": "Order", "object": "Ghost"}],
        "equivalents": [{"subject": "Order", "object": "SchedTask"}, {"subject": "Device", "object": "Order"}],
        "subproperties": [{"subject": "produces", "object": "relates"}, {"subject": "relates", "object": "produces"},
                          {"subject": "produces", "object": "orderNo"}, {"subject": "orderNo", "object": "code"}],
        "inverses": [{"subject": "produces", "object": "uses"}, {"subject": "uses", "object": "produces"},
                     {"subject": "produces", "object": "orderNo"}, {"subject": "produces", "object": "produces"}],
        "characteristics": [{"subject": "produces", "object": "FunctionalProperty"},
                            {"subject": "produces", "object": "FunctionalProperty"},
                            {"subject": "orderNo", "object": "FunctionalProperty"},
                            {"subject": "orderNo", "object": "TransitiveProperty"},
                            {"subject": "produces", "object": "BogusProperty"},
                            {"subject": "Ghost", "object": "FunctionalProperty"}],
    }
    result = normalize_correction(raw, terms, current, [_q("Q1")])

    assert len(result["restrictions"]) == 3  # 1 条已有 + some + data only
    new_rests = [r for r in result["restrictions"] if r.get("origin") == "ai_corrected"]
    assert {(r["predicate"], r["operator"]) for r in new_rests} == {("produces", "some"), ("orderNo", "only")}
    some_row = next(r for r in new_rests if r["operator"] == "some")
    assert some_row["sources"] == ["Q1"] and some_row["rationale"] == "存在关系"
    only_row = next(r for r in new_rests if r["operator"] == "only")
    assert only_row["object"] == "xsd:string" and only_row["property_kind"] == "data_property"
    assert result["restrictions"][0]["axiom_id"] == "old-r"

    assert [(d["subject"], d["object"]) for d in result["disjoints"]] == [("Order", "Device")]
    assert [(e["subject"], e["object"]) for e in result["equivalents"]] == [("Order", "SchedTask")]
    assert {(s["subject"], s["object"]) for s in result["subproperties"]} == {
        ("produces", "relates"), ("relates", "produces"), ("orderNo", "code")}
    assert [(i["subject"], i["object"]) for i in result["inverses"]] == [("produces", "uses")]
    assert {(c["subject"], c["object"]) for c in result["characteristics"]} == {
        ("produces", "FunctionalProperty"), ("orderNo", "FunctionalProperty")}
    assert compiler.compile_answer(result, "https://example.org/o#") is not None

# ─── OntoCorrection 输入与闭环节奏 ───────────────────────────────────────────

def _ctx(tmp_path, name, monkeypatch=None):
    ws = Workspace(name, tmp_path)
    ws.write_json("atoms.json", {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1", "text": "订单产生排产任务", "claRO": "42",
         "question_type": "domain"}]})
    ws.write_json("tests.json", {"tests": [
        {"question_id": "Q1", "covers": "Q1_a", "expression": "Order produces SchedTask",
         "rationale": "关系"}]})
    ctx = RunContext({"questions": [_q("Q1")], "base_uri": "https://example.org/o#"}, ws)
    return ws, ctx

def test_correct_answer_sends_maseo_context_and_filters_rejected_properties(tmp_path):
    ws, ctx = _ctx(tmp_path, "correct-ctx")
    terms = _terms()
    current = _answer()
    current["object_properties"] = [p for p in current["object_properties"] if p["local_name"] != "uses"]
    terms = {**terms, "object_properties": [
        p for p in terms["object_properties"] if p["local_name"] != "uses"]}
    ctx.client.chat_json = AsyncMock(return_value={
        "relations": [{"subject": "Order", "predicate": "uses", "object": "SchedTask"}],
    })
    failing = {"tool": "themis_test", "code": "themis_failed", "summary": "测试未通过",
               "detail": "Order uses SchedTask -> Absent", "data": {}}
    # 所有候选关系都不在 allowed_terms（uses 不在 current/terms 交集? uses 不在 terms 中被移除）
    candidate = asyncio.run(workflow.correct_answer(ctx, failing, 1, 1, current, {"axioms": []}, terms))
    assert candidate is None  # 无结构变化则拒绝
    payload = json.loads(ctx.client.chat_json.await_args.args[1])
    assert {"questions", "atoms", "terms", "axioms", "tests", "base_uri", "kind",
            "locked_constraints", "answer", "failed_check"} <= set(payload)
    assert payload["kind"] == contract.TOOL_LABELS["themis_test"]
    assert payload["atoms"][0]["claRO"] == "42" and payload["atoms"][0]["template"]
    assert payload["tests"] == [{"question_id": "Q1", "covers": "Q1_a",
                                 "expression": "Order produces SchedTask"}]
    assert payload["base_uri"] == "https://example.org/o#"

    # 使用 terms 中存在但 current 中不存在的属性（模拟用户未接受的提议属性）：不得通过修正引入
    terms2 = _terms()
    current2 = _answer()
    current2["object_properties"] = [p for p in current2["object_properties"]
                                     if p["local_name"] != "uses"]
    ctx2 = RunContext({"questions": [_q("Q1")], "base_uri": "https://example.org/o#"}, ws)
    ctx2.client.chat_json = AsyncMock(return_value={
        "relations": [{"subject": "Order", "predicate": "uses", "object": "SchedTask"}]})
    rejected = asyncio.run(workflow.correct_answer(ctx2, failing, 1, 1, current2, {"axioms": []}, terms2))
    assert rejected is None

def _working():
    answer = _answer()
    xml, ttl = compiler.compile_answer(answer, "https://example.org/o#")
    return {"answer": answer, "xml": xml, "ttl": ttl, "derived": {}, "terms": _terms(),
            "questions": [_q("Q1")], "atoms": [], "identified": {}, "tests_data": {"tests": []}}

def test_check_with_corrections_retry_semantics(tmp_path, monkeypatch):
    ws, ctx = _ctx(tmp_path, "retry-semantics")
    monkeypatch.setattr(ctx, "check_cancel", lambda: None)
    state = {"n": 0}

    def always_fail(tool, working, base_uri):
        state["n"] += 1
        return tools.check(tool, "fail", "themis_failed", "未通过")

    async def fake_correct(ctx, failing, round_no, attempt, current_answer, derived, terms):
        cand = json.loads(json.dumps(current_answer))
        cand["classes"][0]["comment"] = f"修正 {attempt}"
        return cand

    monkeypatch.setattr(workflow, "_run_tool_sync", always_fail)
    monkeypatch.setattr(workflow, "correct_answer", fake_correct)
    corrections = []
    last = asyncio.run(workflow._check_with_corrections(
        ctx, "themis_test", 1, "loop", _working(), corrections, True, 2))
    assert last["kind"] == "fail" and state["n"] == 3
    assert [c["attempt"] for c in ctx.checks] == [1, 2, 3]
    assert len(corrections) == 2

    # 第二次检查通过则停止
    ctx.checks.clear()
    corrections.clear()
    state["n"] = 0

    def fail_once(tool, working, base_uri):
        state["n"] += 1
        if state["n"] == 1:
            return tools.check(tool, "fail", "themis_failed", "未通过")
        return tools.check(tool, "pass", "passed", "通过")

    monkeypatch.setattr(workflow, "_run_tool_sync", fail_once)
    last = asyncio.run(workflow._check_with_corrections(
        ctx, "themis_test", 1, "loop", _working(), corrections, True, 2))
    assert last["kind"] == "pass" and state["n"] == 2 and len(corrections) == 1

    # 禁止修正时只检查一次
    ctx.checks.clear()
    corrections.clear()
    monkeypatch.setattr(workflow, "_run_tool_sync", always_fail)
    state["n"] = 0
    asyncio.run(workflow._check_with_corrections(
        ctx, "themis_test", 1, "verify", _working(), corrections, False, 0))
    assert state["n"] == 1 and corrections == []

def test_stage_validate_all_pass_skips_verify(tmp_path, monkeypatch):
    _, ctx = _ctx(tmp_path, "validate-all-pass")
    calls = []

    def all_pass(tool, working, base_uri):
        calls.append((tool, working))
        return tools.check(tool, "pass", "passed", "通过")

    monkeypatch.setattr(workflow, "_run_tool_sync", all_pass)
    asyncio.run(workflow.stage_validate(ctx))
    assert len(calls) == len(contract.VALIDATION_ORDER)
    assert all(c["phase"] == "loop" for c in ctx.checks)
    assert ctx.corrections == []
    stage = next(s for s in ctx.ws.read_status()["stages"] if s["key"] == "validate")
    assert stage["status"] == "finish" and "verify 通过" in stage["detail"]

def test_stage_validate_round_failed_triggers_verify_even_after_fix(tmp_path, monkeypatch):
    ws, ctx = _ctx(tmp_path, "validate-verify-after-fix")
    ws.write_json("answer.json", _answer())
    monkeypatch.setattr(config, "LOOP_ROUNDS", 2)
    monkeypatch.setattr(config, "TOOL_RETRIES", 2)
    state = {"cov_calls": 0}

    def cov_fail_once(tool, working, base_uri):
        if tool == "cq_coverage":
            state["cov_calls"] += 1
            if state["cov_calls"] == 1:
                return tools.check("cq_coverage", "fail", "coverage_incomplete", "覆盖不足")
        return tools.check(tool, "pass", "passed", "通过")

    async def fake_correct(*args):
        cand = json.loads(json.dumps(args[4]))
        cand["classes"][0]["comment"] = "已修正"
        return cand

    monkeypatch.setattr(workflow, "_run_tool_sync", cov_fail_once)
    monkeypatch.setattr(workflow, "correct_answer", fake_correct)
    asyncio.run(workflow.stage_validate(ctx))
    verify_rows = [c for c in ctx.checks if c["phase"] == "verify"]
    assert len(verify_rows) == len(contract.VALIDATION_ORDER)
    assert len(ctx.corrections) == 1
    assert all(r["kind"] == "pass" for r in verify_rows)
    stage = next(s for s in ctx.ws.read_status()["stages"] if s["key"] == "validate")
    assert "verify 通过" in stage["detail"]

def test_stage_validate_exhausts_rounds_when_unfixable(tmp_path, monkeypatch):
    _, ctx = _ctx(tmp_path, "validate-exhaust")
    monkeypatch.setattr(config, "LOOP_ROUNDS", 2)
    monkeypatch.setattr(config, "TOOL_RETRIES", 1)

    def guard_fails(tool, working, base_uri):
        if tool == "tbox_guard":
            return tools.check(tool, "fail", "axiom_not_allowed", "TBox 闸门未通过")
        return tools.check(tool, "pass", "passed", "通过")

    monkeypatch.setattr(workflow, "_run_tool_sync", guard_fails)
    ctx.client.chat_json = AsyncMock(return_value={})
    asyncio.run(workflow.stage_validate(ctx))
    assert ctx.corrections == []
    assert {c["round"] for c in ctx.checks} == {1, 2}
    assert {c["phase"] for c in ctx.checks} == {"loop", "verify"}
    stage = next(s for s in ctx.ws.read_status()["stages"] if s["key"] == "validate")
    assert "2 轮" in stage["detail"] and "仍有未通过" in stage["detail"]

def test_stage_validate_default_single_round(tmp_path, monkeypatch):
    """默认单轮闭环：出现 fail 只修正一次，再全量 verify 一轮即结束。"""
    assert config.LOOP_ROUNDS == 1 and config.TOOL_RETRIES == 1
    ws, ctx = _ctx(tmp_path, "validate-single-round")
    ws.write_json("answer.json", _answer())
    state = {"calls": 0}

    def guard_fails_once(tool, working, base_uri):
        if tool == "tbox_guard":
            state["calls"] += 1
            if state["calls"] == 1:
                return tools.check(tool, "fail", "axiom_not_allowed", "TBox 闸门未通过")
        return tools.check(tool, "pass", "passed", "通过")

    async def fake_correct(*args):
        cand = json.loads(json.dumps(args[4]))
        cand["classes"][0]["comment"] = "已修正"
        return cand

    monkeypatch.setattr(workflow, "_run_tool_sync", guard_fails_once)
    monkeypatch.setattr(workflow, "correct_answer", fake_correct)
    asyncio.run(workflow.stage_validate(ctx))
    assert len(ctx.corrections) == 1
    assert {c["round"] for c in ctx.checks} == {1}
    assert {c["phase"] for c in ctx.checks} == {"loop", "verify"}
    assert [c["attempt"] for c in ctx.checks if c["tool"] == "tbox_guard"] == [1, 2, 1]
    assert all(c["kind"] == "pass" for c in ctx.checks if c["phase"] == "verify")

def test_oops_scan_edge_shapes_and_truncation(monkeypatch):
    payload = {"checkers": [10, 11], "exceptions": [], "pitfalls": {
        "P13-N": [{"info": {"title": "inv", "importance": "", "id": {"numeral": "bad"}},
                   "resources": [f"https://e.org/o#r{i}" for i in range(15)]}],
        "P11": [{"info": {"id": {"numeral": 11}, "importance": "CRITICAL", "title": f"t{i}"}} for i in range(25)],
    }}
    # checkers 与实际请求不一致 → tool_error
    monkeypatch.setattr(tools, "_run_oops", lambda xml, rules: payload)
    payload["checkers"] = [10]
    assert tools.oops_scan("<r/>", [10, 11])["code"] == "tool_error"
    payload["checkers"] = [10, 11]
    result = tools.oops_scan("<r/>", [10, 11])
    assert result["kind"] == "fail" and result["data"]["count"] == 26
    assert result["data"]["blocking"] == 25
    assert len(result["detail"].splitlines()) == 20  # detail 最多展示 20 条
    codes = {f["code"] for f in result["data"]["findings"]}
    assert "P13-N" in codes  # info.id.numeral 非法时回退解析 key 中的编号与 flavor

def test_normalize_correction_boundary_inputs_and_tbox_guard():
    terms = _terms()
    current = _answer()
    current["classes"] = current["classes"][:2]  # 缺少 Device，应从 terms 恢复
    current["data_properties"] = current["data_properties"][:1]  # 缺少 code，应恢复
    current["disjoints"].append({"subject": "Order", "object": "Device", "axiom_id": "d0"})
    raw = {
        "classes": ["bad", {"local_name": "Order", "comment": " 更新注释 "}],
        "data_properties": [{"local_name": "code", "rationale": "新理由"}],
        "subclasses": ["bad"],
        "relations": ["bad", {"subject": "Order", "predicate": "produces", "object": "Order"}],
        "restrictions": [
            "bad",
            {"subject": "Order", "predicate": "orderNo", "operator": "only"},
            {"subject": "Order", "predicate": "orderNo", "object": "xsd:unsupported", "operator": "some"},
        ],
        "disjoints": ["bad", {"subject": "Order", "object": "Order"}],
        "equivalents": [{"subject": "Order", "object": "Device"}],  # 与已有 disjoint 冲突，拒绝
        "inverses": [{"subject": "produces", "object": "orderNo"}],  # 数据属性不能做 inverse，拒绝
        "characteristics": ["bad", {"subject": "orderNo", "object": "InverseFunctionalProperty"},
                            {"subject": "produces", "object": "BogusChar"}],
    }
    result = normalize_correction(raw, terms, current, [_q("Q1")])
    assert {c["local_name"] for c in result["classes"]} == {"Order", "SchedTask", "Device"}
    assert next(c for c in result["classes"] if c["local_name"] == "Order")["comment"] == "更新注释"
    assert next(d for d in result["data_properties"] if d["local_name"] == "code")["rationale"] == "新理由"
    only_data = [r for r in result["restrictions"] if r["property_kind"] == "data_property"]
    assert len(only_data) == 1 and only_data[0]["object"] == "xsd:string"  # 未给 object 时用属性 range
    assert result["equivalents"] == [] and result["inverses"] == [] and result["characteristics"] == []
    xml, ttl = compiler.compile_answer(result, "https://example.org/o#")
    assert tools.syntax_check(xml, ttl)["kind"] == "pass"
    assert tools.tbox_guard(xml, ttl)["kind"] == "pass"

def test_check_with_corrections_error_guards_and_stage_tool_error(tmp_path, monkeypatch):
    _, ctx = _ctx(tmp_path, "retry-guards")
    monkeypatch.setattr(ctx, "check_cancel", lambda: None)
    monkeypatch.setattr(workflow, "_run_tool_sync",
                        lambda tool, working, base_uri: tools.check(tool, "fail", "x", "失败"))
    working = _working()

    async def raise_err(code):
        raise StageError(code, code)

    monkeypatch.setattr(workflow, "correct_answer", lambda *a: raise_err("timeout"))
    with pytest.raises(StageError):
        asyncio.run(workflow._check_with_corrections(ctx, "oops_scan", 1, "loop", working, [], True, 2))

    # 普通 StageError / None / 编译失败 → 保留原检查，不记修正
    for behavior in ("stage_error", "none", "bad_compile"):
        async def fake(*a, mode=behavior):
            if mode == "stage_error":
                raise StageError("invalid_json", "bad")
            if mode == "none":
                return None
            return _answer()

        monkeypatch.setattr(workflow, "correct_answer", fake)
        if behavior == "bad_compile":
            monkeypatch.setattr(workflow, "compile_answer",
                                lambda *a: (_ for _ in ()).throw(ValueError("cannot compile")))
        corrs = []
        last = asyncio.run(workflow._check_with_corrections(ctx, "oops_scan", 1, "loop", working, corrs, True, 2))
        assert last["kind"] == "fail" and corrs == []
        monkeypatch.setattr(workflow, "compile_answer", compiler.compile_answer)

    # stage_validate 汇总工具不可用（kind=error）
    def tool_error(tool, working, base_uri):
        kind = "error" if tool == "oops_scan" else "pass"
        return tools.check(tool, kind, "tool_unavailable" if kind == "error" else "passed", "不可用" if kind == "error" else "通过")

    monkeypatch.setattr(workflow, "_run_tool_sync", tool_error)
    asyncio.run(workflow.stage_validate(ctx))
    stage = next(s for s in ctx.ws.read_status()["stages"] if s["key"] == "validate")
    assert "工具不可用：" in stage["detail"] and "OOPS!" in stage["detail"]


def _exclusion_sig(kind, item):
    from app import exclusions
    return exclusions.signature_of(kind, item)


def test_exclusions_filter_model_answer_and_correction_paths():
    from app import exclusions
    from app.answer import normalize_answer
    terms = {
        "classes": [{"local_name": "A", "label": "A"}, {"local_name": "B", "label": "B"}],
        "object_properties": [{"local_name": "p", "label": "p", "domain": "A", "range": "B"}],
        "data_properties": [],
    }
    relation = {"subject": "A", "subject_label": "A", "predicate": "p", "predicate_label": "p",
                "object": "B", "object_label": "B", "cardinality": "required", "max_cardinality": None}
    signature = exclusions.signature_of("relation", relation)
    derived = {"axioms": [{**relation, "axiom_id": "ax-1", "kind": "object_property",
                           "sources": ["Q1"], "question_ids": ["Q1"],
                           "origin": "ai_inferred", "locked": False}], "rules": []}
    answer = normalize_answer(None, terms, derived, [], exclusions=[{"signature": signature}])
    assert answer["relations"] == []

    restriction = {"subject": "A", "predicate": "p", "object": "B",
                   "property_kind": "object_property", "operator": "some", "value": None}
    rest_sig = _exclusion_sig("restriction", restriction)
    current = {"classes": [{"local_name": "A", "label": "A", "aliases": [], "comment": "", "sources": []},
                           {"local_name": "B", "label": "B", "aliases": [], "comment": "", "sources": []}],
               "object_properties": [{"local_name": "p", "label": "p", "aliases": [],
                                      "domain": "A", "range": "B", "rationale": "", "sources": []}],
               "data_properties": [], "subclasses": [], "relations": [], "disjoints": [],
               "equivalents": [], "subproperties": [], "inverses": [], "characteristics": [],
               "restrictions": []}
    raw = {"restrictions": [{"subject": "A", "predicate": "p", "object": "B",
                             "operator": "some", "sources": []}]}
    candidate = normalize_correction(raw, terms, current, [], exclusions=[{"signature": rest_sig}])
    assert candidate["restrictions"] == []


def test_exclusions_in_derive_axioms_records_matched_and_marks_rule_excluded():
    from app import axioms, exclusions
    question = {"id": "Q1", "text": "每张订单必须至少产生一个排产任务",
                "fingerprint": contract.question_fingerprint("每张订单必须至少产生一个排产任务")}
    atom = {"id": "Q1_a", "cq_id": "Q1", "text": question["text"], "question_type": "domain"}
    terms = {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": ["订单"], "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "Task", "label": "排产任务", "aliases": ["排产任务"], "sources": ["Q1_a"], "question_ids": ["Q1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": ["产生"], "domain": "Order",
             "range": "Task", "sources": ["Q1_a"], "question_ids": ["Q1"]},
        ],
        "data_properties": [],
    }
    raw = {"axioms": [{"kind": "object_property", "subject": "Order", "predicate": "produces",
                       "object": "Task", "sources": ["Q1_a"]}], "clarifications": []}
    baseline = axioms.derive_axioms(raw, terms, [atom], [question])
    assert baseline["axioms"]
    relation = next(a for a in baseline["axioms"] if a["kind"] == "object_property")
    signature = exclusions.signature_of_axiom(relation)
    filtered = axioms.derive_axioms(raw, terms, [atom], [question], exclusions=[{"signature": signature}])
    assert all(exclusions.signature_of_axiom(a) != signature for a in filtered["axioms"])
    assert signature in filtered["exclusion_notes"]["matched"]
    assert filtered["exclusion_notes"]["unmatched"] == []


def test_correction_restoring_excluded_axiom_is_filtered(tmp_path):
    from app import exclusions
    ws, ctx = _ctx(tmp_path, "correction-exclusion")
    signature = exclusions.signature_of("restriction", {
        "subject": "Order", "predicate": "produces", "object": "SchedTask",
        "property_kind": "object_property", "operator": "some", "value": None})
    ctx.exclusions = [{"signature": signature, "reason": "business_changed", "note": ""}]
    ctx.client.chat_json = AsyncMock(return_value={
        "classes": [{"local_name": "Order", "comment": "修正注释"}],
        "restrictions": [{"subject": "Order", "predicate": "produces",
                          "object": "SchedTask", "operator": "some", "sources": ["Q1"]}],
    })
    failing = {"tool": "oops_scan", "code": "oops_pitfalls", "summary": "未通过", "detail": "", "data": {}}
    candidate = asyncio.run(workflow.correct_answer(
        ctx, failing, 1, 1, _answer(), {"axioms": []}, _terms()))
    assert candidate is not None
    assert candidate["restrictions"] == []
    assert all(exclusions.signature_of("restriction", row) != signature
               for row in candidate["restrictions"])
    assert next(c for c in candidate["classes"] if c["local_name"] == "Order")["comment"] == "修正注释"

