"""工作流集成测试：假模型 + 假离线工具，覆盖八阶段、交付矩阵、校验闭环、恢复与取消。"""
import asyncio
import json

import pytest

import contract
from app import agents, config, main, tools
from app.context import RunContext
from app.llm import ModelError
from app.workflow import run_workflow
from app.workspace import Workspace

BASE = "https://example.org/optonto/demo#"
QUESTION = "每张订单必须至少产生一个排产任务"


class FakeClient:
    AGENTS = ("CQAtomization", "TermExtraction", "TermIdentification", "TermRefinement",
              "AxiomGeneration", "TestGeneration", "OntoGeneration", "OntoCorrection")

    def __init__(self, handlers):
        self.handlers = dict(handlers)
        self.calls: list[str] = []
        self.systems: list[str] = []

    async def chat_json(self, system, user, max_tokens=None):
        agent = next((name for name in self.AGENTS if name in system), "unknown")
        self.calls.append(agent)
        self.systems.append(system)
        if agent not in self.handlers:
            raise ModelError("model_failed", f"no fake response for {agent}")
        handler = self.handlers[agent]
        return handler(user, agent) if callable(handler) else handler


class ToolRecorder:
    def __init__(self):
        self.calls: list[str] = []

    def patch(self, monkeypatch, overrides=None):
        overrides = overrides or {}
        for name, impl in overrides.items():
            def wrapper(*args, _impl=impl, _name=name, **kwargs):
                self.calls.append(_name)
                return _impl(*args, **kwargs)
            monkeypatch.setattr(tools, name, wrapper)
        for name in ("oops_scan", "hermit_consistency", "themis_test"):
            if name in overrides:
                continue

            def wrapper(*args, _name=name, **kwargs):
                self.calls.append(_name)
                if _name == "themis_test":
                    return _themis_pass(*args, **kwargs)
                return tools.check(_name, "pass", "passed", f"{_name} 通过")
            monkeypatch.setattr(tools, name, wrapper)


def _themis_pass(xml, tests=None, *args, **kwargs):
    tests = tests or []
    if not tests:
        return tools.check("themis_test", "skipped", "skipped_no_valid_tests", "无有效测试（未验证）",
                           data={"results": [], "passed": 0, "total": 0, "effective": 0})
    results = [{
        "test_id": t.get("test_id"), "question_id": t.get("question_id"),
        "expression": t.get("expression", ""), "executed": True, "verdict": "Passed",
        "outcome": "passed", "reason": "",
    } for t in tests]
    return tools.check("themis_test", "pass", "passed",
                       f"Themis：{len(results)}/{len(results)} 条测试通过",
                       data={"results": results, "passed": len(results),
                             "total": len(results), "effective": len(results)})


def _question(text=QUESTION):
    return {"id": "CQ1", "original_id": "CQ1", "line": 1, "text": text,
            "fingerprint": contract.question_fingerprint(text)}


def _payload(text=QUESTION, **over):
    base = {
        "run_id": "run-1", "base_uri": BASE, "mode": "standard", "options": {},
        "provider": "online", "model": "mock-model",
        "model_config": {"base_url": "http://127.0.0.1:9", "api_key": ""},
        "questions": [_question(text)], "aux": {}, "aux_files": [], "decisions": [],
        "parent_run_id": None, "reuse": {}, "resume": False, "input_fingerprint": "fp",
    }
    base.update(over)
    return base


def _happy_handlers():
    return {
        "CQAtomization": {
            "atoms": [{"text": "每张订单必须至少产生一个排产任务吗？", "claRO": "42",
                       "question_type": "domain"}],
        },
        "TermExtraction": {
            "candidates": [
                {"name": "订单", "kind": "class", "from": "CQ1_a"},
                {"name": "排产任务", "kind": "class", "from": "CQ1_a"},
                {"name": "产生", "kind": "object_property", "from": "CQ1_a"},
            ],
            "named_mentions": [],
        },
        "TermIdentification": {
            "terms": [
                {"name": "订单", "kind": "class", "from": "CQ1_a"},
                {"name": "排产任务", "kind": "class", "from": "CQ1_a"},
                {"name": "产生", "kind": "object_property", "from": "CQ1_a",
                 "domain": "订单", "range": "排产任务"},
            ],
            "dropped": [],
        },
        "TermRefinement": {
            "classes": [
                {"local_name": "Order", "label": "订单", "aliases": ["订单"], "sources": ["CQ1_a"]},
                {"local_name": "ScheduleTask", "label": "排产任务", "aliases": ["排产任务"],
                 "sources": ["CQ1_a"]},
            ],
            "object_properties": [
                {"local_name": "produces", "label": "产生", "domain": "Order",
                 "range": "ScheduleTask", "sources": ["CQ1_a"], "description": ""},
            ],
            "data_properties": [], "merges": [], "pruned": [],
        },
        "AxiomGeneration": {
            "axioms": [
                {"kind": "object_property", "subject": "Order", "predicate": "produces",
                 "object": "ScheduleTask", "sources": ["CQ1_a"], "rationale": "原题明确要求"},
            ],
            "candidates": [], "clarifications": [],
        },
        "TestGeneration": {
            "tests": [
                {"question_id": "CQ1", "covers": "CQ1_a", "expression": "Order type Class",
                 "rationale": "订单是类"},
                {"question_id": "CQ1", "covers": "CQ1_a",
                 "expression": "Order subClassOf produces min 1 ScheduleTask",
                 "rationale": "最低数量"},
            ],
        },
        "OntoGeneration": {"classes": [], "object_properties": [],
                           "data_properties": [], "subclasses": []},
    }


def _empty_handlers():
    return {
        "CQAtomization": {"atoms": []},
        "TermExtraction": {"candidates": [], "named_mentions": []},
        "TermIdentification": {"terms": [], "dropped": []},
        "TermRefinement": {"classes": [], "object_properties": [], "data_properties": [],
                           "merges": [], "pruned": []},
        "AxiomGeneration": {"axioms": [], "candidates": [], "clarifications": []},
        "OntoGeneration": {"classes": [], "object_properties": [],
                           "data_properties": [], "subclasses": []},
    }


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKSPACE_ROOT", tmp_path / "ws")
    monkeypatch.setattr(config, "THEMIS_ENABLED", True)
    monkeypatch.setattr(config, "LLM_ATTEMPTS", 2)
    monkeypatch.setattr(config, "LOOP_ROUNDS", 2)
    monkeypatch.setattr(config, "TOOL_RETRIES", 2)
    return tmp_path / "ws"


def _start(env, handlers, *, run_id="run-1", payload=None, workspace=None, client=None):
    ws = workspace or Workspace(run_id)
    client = client or FakeClient(handlers)
    ctx = RunContext(payload or _payload(run_id=run_id), ws, client=client)
    asyncio.run(run_workflow(ctx))
    return ws, client


def _events(ws: Workspace) -> list[dict]:
    raw = ws.read_text("events.jsonl") or ""
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


def test_timeout_never_replays_unknown_request(env):
    def timeout(*_):
        raise ModelError("timeout", "超时")

    ws, client = _start(env, {"CQAtomization": timeout})
    assert client.calls == ["CQAtomization"]
    assert ws.read_status()["status"] == "failed"
    assert ws.read_status()["error"]["code"] == "timeout"


def test_cancel_during_last_check(env, monkeypatch):
    from app import package
    recorder = ToolRecorder()
    recorder.patch(monkeypatch)
    ws = Workspace("run-1")
    original = package._run_tool_sync

    def cancel_at_end(tool, *args):
        result = original(tool, *args)
        if tool == contract.MANDATORY_TOOLS[-1]:
            ws.request_cancel()
        return result

    monkeypatch.setattr(package, "_run_tool_sync", cancel_at_end)
    _start(env, _happy_handlers(), workspace=ws)
    assert ws.read_status()["status"] == "cancelled"
    assert ws.read_status()["downloadable"] is False


def test_workflow_happy_path_passed_auto(env, monkeypatch):
    recorder = ToolRecorder()
    recorder.patch(monkeypatch)
    ws, client = _start(env, _happy_handlers())
    status = ws.read_status()
    assert status["status"] == "succeeded"
    assert status["delivery_status"] == "passed_auto" and status["flags"] == []
    assert status["downloadable"] is True
    assert all(s["status"] in ("finish", "skip") for s in status["stages"])
    assert [c["key"] for c in status["term_calls"]] == [
        "TermExtraction", "TermIdentification", "TermRefinement"]
    assert all(c["status"] == "finish" for c in status["term_calls"])
    assert status["stats"]["corrections"] == 0
    assert client.calls == ["CQAtomization", "TermExtraction", "TermIdentification",
                            "TermRefinement", "AxiomGeneration", "TestGeneration", "OntoGeneration"]
    assert not any(c["phase"] == "verify" for c in status["checks"])
    final_tools = [c["tool"] for c in status["checks"] if c["phase"] == "final"]
    assert final_tools == list(contract.MANDATORY_TOOLS)
    artifacts = {a["name"]: a for a in status["artifacts"]}
    assert set(artifacts) == {"draft.owl", "draft.ttl", "report.md", "provenance.json"}
    assert {name for name, a in artifacts.items() if a["deliverable"] or a["available"]} == {"draft.owl", "draft.ttl"}
    assert ws.exists("draft.owl") and ws.exists("draft.ttl")
    report = ws.read_text("report.md")
    assert "# AI 初稿报告" in report and "已通过自动检查" in report and QUESTION in report
    assert status["summary"]
    provenance = ws.read_json("provenance.json")
    assert provenance["delivery_status"] == "passed_auto"
    assert provenance["questions"][0]["id"] == "CQ1"
    item = provenance["questions"][0]
    assert item["atoms"] and item["coverage"]["state"] == "covered"
    assert item["statuses"]["pending_confirmation"] is False
    assert item["rules"] == [] and item["axioms_written"]
    assert sorted(provenance["final_files"]) == ["draft.owl", "draft.ttl"]
    assert all(len(digest) == 64 for digest in provenance["final_files"].values())
    assert len(provenance["evidence_notes"]) == 2
    assert any(e["type"] == "run.finished" for e in _events(ws))


def test_workflow_needs_clarification_without_effective_content(env, monkeypatch):
    recorder = ToolRecorder()
    recorder.patch(monkeypatch)
    ws, _ = _start(env, _empty_handlers(), payload=_payload(text="今天天气怎么样？"))
    status = ws.read_status()
    assert status["status"] == "succeeded"
    assert status["delivery_status"] == "needs_clarification"
    assert status["flags"] == ["needs_clarification"] and status["downloadable"] is False
    rules = status["questions"][0]["rules"]
    assert any(r["kind"] == "clarification" and r["status"] == "pending" for r in rules)
    artifacts = {a["name"]: a for a in status["artifacts"]}
    assert artifacts["report.md"]["deliverable"] is False
    assert artifacts["draft.owl"]["deliverable"] is False
    report = ws.read_text("report.md")
    assert "需要澄清" in report
    assert ws.read_json("tests.json")["skipped_reason"] == "skipped_no_valid_tests"


def test_workflow_not_compliant_when_mandatory_tool_fails(env, monkeypatch):
    recorder = ToolRecorder()
    recorder.patch(monkeypatch, {
        "hermit_consistency": lambda *a, **k: tools.check(
            "hermit_consistency", "fail", "inconsistent",
            "HermiT 检查未通过：本体逻辑不一致", "引擎状态：inconsistent"),
    })
    ws, _ = _start(env, _happy_handlers())
    status = ws.read_status()
    assert status["status"] == "succeeded"
    assert status["delivery_status"] == "not_compliant"
    assert status["downloadable"] is False
    assert "not_compliant" in status["flags"] and "failed:hermit_consistency" in status["flags"]
    artifacts = {a["name"]: a for a in status["artifacts"]}
    assert artifacts["report.md"]["deliverable"] is False
    assert artifacts["draft.owl"]["deliverable"] is False
    assert "未生成合规文件" in ws.read_text("report.md")


def test_validate_correction_applies_and_runs_full_verify(env, monkeypatch):
    recorder = ToolRecorder()
    state = {"tbox_calls": 0}

    def flaky_tbox(xml, ttl):
        state["tbox_calls"] += 1
        if state["tbox_calls"] == 1:
            return tools.check("tbox_guard", "fail", "axiom_not_allowed", "TBox 闸门未通过", "示例缺陷")
        return tools.check("tbox_guard", "pass", "passed", "TBox 闸门通过")

    handlers = _happy_handlers()
    handlers["OntoCorrection"] = {"classes": [], "subclasses": [
        {"sub": "Order", "sup": "ScheduleTask", "sources": ["CQ1"]}]}
    recorder.patch(monkeypatch, {"tbox_guard": flaky_tbox})
    ws, client = _start(env, handlers)
    status = ws.read_status()
    assert status["status"] == "succeeded"
    assert status["stats"]["corrections"] == 1
    assert "OntoCorrection" in client.calls
    validate = next(s for s in status["stages"] if s["key"] == "validate")
    assert "修正 1 次" in validate["detail"] and "verify 通过" in validate["detail"]
    verify_tools = [c["tool"] for c in status["checks"] if c["phase"] == "verify"]
    assert verify_tools == list(contract.VALIDATION_ORDER)
    assert state["tbox_calls"] >= 3
    events = _events(ws)
    assert any(e["type"] == "correction.applied" for e in events)
    assert any(e["type"] == "loop.round" and "verify" in e["message"] for e in events)
    provenance = ws.read_json("provenance.json")
    assert provenance["corrections"][0]["tool"] == "tbox_guard"
    corrected = next(a for a in provenance["axioms"] if a["origin"] == "ai_corrected")
    assert corrected["question_ids"] == ["CQ1"]
    written = status["questions"][0]["axioms_written"]
    assert any(a["axiom_id"] == corrected["axiom_id"] and a["origin_label"] == "自动修正" for a in written)
    assert written == provenance["questions"][0]["axioms_written"]
    assert "依据：自动修正" in ws.read_text("report.md")
    changes = provenance["corrections"][0]["changes"]
    assert any("新增继承 Order ⊑ ScheduleTask" in item for item in changes)
    assert ws.read_json("answer.json")["subclasses"][0]["sub"] == "Order"


def test_constraints_kept_blocks_locked_relation_removal_or_weak_atomic_change():
    before = [("Order", "produces", "ScheduleTask", "required")]
    kept = {"classes": [], "subclasses": [], "relations": [{
        "subject": "Order", "predicate": "produces", "object": "ScheduleTask",
        "cardinality": "required", "origin": "user_question", "locked": True}]}
    assert agents.constraints_preserved(before, kept, []) is True
    weaker = {"classes": [], "subclasses": [], "relations": [{
        "subject": "Order", "predicate": "produces", "object": "ScheduleTask",
        "cardinality": "optional", "origin": "user_question", "locked": True}]}
    assert agents.constraints_preserved(before, weaker, []) is False
    dropped = {"classes": [], "subclasses": [], "relations": []}
    assert agents.constraints_preserved(before, dropped, []) is False


def test_fast_mode_skips_tests_and_themis(env, monkeypatch):
    recorder = ToolRecorder()
    recorder.patch(monkeypatch)
    ws, client = _start(env, _happy_handlers(), payload=_payload(mode="fast"))
    status = ws.read_status()
    assert "TestGeneration" not in client.calls
    assert ws.read_json("tests.json")["skipped_reason"] == "skipped_fast"
    tests_stage = next(s for s in status["stages"] if s["key"] == "tests")
    assert tests_stage["status"] == "skip"
    assert "themis_test" not in recorder.calls
    assert status["delivery_status"] == "partial_checks"
    assert "no_valid_tests" in status["flags"]
    assert "not_executed:themis_test" in status["flags"]
    assert status["downloadable"] is True
    assert status["stats"]["checks_total"] == 5


def test_custom_options_disable_term_subcalls_and_tests(env, monkeypatch):
    recorder = ToolRecorder()
    recorder.patch(monkeypatch)
    happy = _happy_handlers()
    handlers = {
        "CQAtomization": happy["CQAtomization"],
        "TermExtraction": happy["TermExtraction"],
        "TermIdentification": happy["TermIdentification"],
        "AxiomGeneration": {"axioms": [], "candidates": [], "clarifications": []},
        "OntoGeneration": {"classes": [], "object_properties": [],
                           "data_properties": [], "subclasses": []},
    }
    ws, client = _start(env, handlers, payload=_payload(
        mode="custom", options={"refinement": False, "tests": False}))
    status = ws.read_status()
    assert "TermIdentification" in client.calls and "TermRefinement" not in client.calls
    assert "TestGeneration" not in client.calls
    assert ws.read_json("tests.json")["skipped_reason"] == "skipped_option"
    terms = ws.read_json("cq_refined_terms.json")
    assert terms["classes"][0]["local_name"] == "Class1"
    assert terms["object_properties"][0]["local_name"] == "Prop1"
    calls = {c["key"]: c for c in status["term_calls"]}
    assert calls["TermIdentification"]["status"] == "finish"
    assert calls["TermRefinement"]["status"] == "skip"
    assert status["status"] == "succeeded"


def test_custom_disable_atomic_passes_question_through(env, monkeypatch):
    recorder = ToolRecorder()
    recorder.patch(monkeypatch)
    handlers = _happy_handlers()
    handlers.pop("CQAtomization")
    ws, client = _start(env, handlers, payload=_payload(
        mode="custom", options={"atomic": False}))
    status = ws.read_status()
    assert "CQAtomization" not in client.calls
    atoms = ws.read_json("atoms.json")["atoms"]
    assert len(atoms) == 1 and atoms[0]["text"] == QUESTION
    assert atoms[0]["claRO"] == "T0" and atoms[0]["claRO_reason"] == "atomic_disabled"
    assert "claRO_text" not in atoms[0] and "claRO_lang" not in atoms[0]
    assert status["status"] == "succeeded"
    assert "已关闭 CQ 原子化" in next(s for s in status["stages"] if s["key"] == "atomize")["detail"]


def test_claro_language_en_injected_into_atomize_prompt(env, monkeypatch):
    recorder = ToolRecorder()
    recorder.patch(monkeypatch)
    ws, client = _start(env, _happy_handlers(), payload=_payload(claro_lang="en"))
    assert "What are the main types of [EC1]" in client.systems[0]
    assert "有哪些主要类型" not in client.systems[0]
    atoms = ws.read_json("atoms.json")["atoms"]
    assert atoms[0]["claRO"] == "42" and "claRO_lang" not in atoms[0]
    assert ws.read_status()["questions"][0]["atoms"][0]["claRO_text"] == "What are the main types of [EC1]"
    manifest = ws.read_json("manifest.json")
    assert manifest["claro_lang"] == "en"
    provenance = ws.read_json("provenance.json")
    assert provenance["claro_lang"] == "en"


def _degrade_to_before_validate(ws: Workspace, inflight_key: str) -> None:
    status = ws.read_status()
    stage_map = {s["key"]: s for s in status["stages"]}
    for name in ("validate", "package"):
        stage_map[name] = {
            "key": name, "status": "wait", "started_at": None, "finished_at": None,
            "duration_ms": None, "detail": "", "warnings": [], "retries": 0,
            "reused_from": None, "outputs": [],
        }
    status.update(
        status="running", finished_at=None, delivery_status=None, flags=[], conclusion="",
        artifacts=[], summary="", checks=[], error=None,
        stages=[stage_map[key] for key in contract.STAGE_KEYS],
        inflight={"stage": "generate", "agent": "OntoGeneration", "key": inflight_key,
                  "started_at": "2026-01-01T00:00:00+00:00"},
    )
    ws.write_json("status.json", status)


def test_resume_reuses_completed_stages_without_model_calls(env, monkeypatch):
    recorder = ToolRecorder()
    recorder.patch(monkeypatch)
    ws, _ = _start(env, _happy_handlers(), run_id="run-r")
    _degrade_to_before_validate(ws, "generate.ontology")
    strict = FakeClient({})
    ctx = RunContext(_payload(run_id="run-r", resume=True), ws, client=strict)
    asyncio.run(run_workflow(ctx))
    status = ws.read_status()
    assert strict.calls == []
    assert status["status"] == "succeeded" and status["inflight"] is None


def test_inflight_without_saved_response_marks_interrupted(env, monkeypatch):
    recorder = ToolRecorder()
    recorder.patch(monkeypatch)
    ws = Workspace("run-i")
    ws.write_json("status.json", {
        "run_id": "run-i", "status": "running",
        "inflight": {"stage": "generate", "agent": "OntoGeneration",
                     "key": "generate.ontology", "started_at": "2026-01-01T00:00:00+00:00"},
        "stages": [{"key": k, "status": "wait", "started_at": None, "finished_at": None,
                    "duration_ms": None, "detail": "", "warnings": [], "retries": 0,
                    "reused_from": None, "outputs": []} for k in contract.STAGE_KEYS],
        "stats": {}, "checks": [], "questions": [],
    })
    asyncio.run(main._execute("run-i", _payload(run_id="run-i", resume=True)))
    status = ws.read_status()
    assert status["status"] == "failed"
    assert status["error"]["code"] == "interrupted_inflight"
    assert status["inflight"] is None and status["downloadable"] is False
    assert not ws.exists("responses/generate.ontology.json")
    assert "诊断" in ws.read_text("report.md")
    assert any((e.get("data") or {}).get("code") == "interrupted_inflight" for e in _events(ws))


def test_resume_rejects_damaged_checkpoint(env, monkeypatch):
    ToolRecorder().patch(monkeypatch)
    ws, _ = _start(env, _happy_handlers(), run_id="damaged")
    _degrade_to_before_validate(ws, "generate.ontology")
    ws.write_json("atoms.json", {"atoms": []})
    asyncio.run(main._execute("damaged", _payload(run_id="damaged", resume=True)))
    assert ws.read_status()["error"]["code"] == "invalid_checkpoint"
    assert not ws.read_status()["downloadable"]


def test_resume_after_saved_inflight_continues_without_rebilling(env, monkeypatch):
    recorder = ToolRecorder()
    recorder.patch(monkeypatch)
    ws, _ = _start(env, _happy_handlers(), run_id="run-s")
    assert ws.exists("responses/generate.ontology.json")
    _degrade_to_before_validate(ws, "generate.ontology")
    asyncio.run(main._execute("run-s", _payload(run_id="run-s", resume=True)))
    status = ws.read_status()
    assert status["status"] == "succeeded" and status["inflight"] is None


def test_cancel_flag_routes_to_cancelled_package(env, monkeypatch):
    recorder = ToolRecorder()
    recorder.patch(monkeypatch)
    ws = Workspace("run-c")
    ws.write_text("cancel.flag", "2026-01-01T00:00:00+00:00")
    client = FakeClient(_happy_handlers())
    ctx = RunContext(_payload(run_id="run-c"), ws, client=client)
    asyncio.run(run_workflow(ctx))
    status = ws.read_status()
    assert status["status"] == "cancelled"
    assert status["delivery_status"] is None and status["downloadable"] is False
    assert status["flags"] == ["cancelled"]
    assert client.calls == []
    report = ws.read_text("report.md")
    assert "AI 初稿报告" in report and "取消" in report
    artifacts = {a["name"]: a for a in status["artifacts"]}
    assert artifacts["report.md"]["deliverable"] is False
    assert artifacts["provenance.json"]["deliverable"] is False


def test_terminology_calls_use_only_previewed_material(env, monkeypatch):
    ToolRecorder().patch(monkeypatch)
    handlers = _happy_handlers()
    seen = {}
    for key in ("TermExtraction", "TermIdentification", "TermRefinement", "AxiomGeneration"):
        def capture(user, agent, response=handlers[key]):
            seen[agent] = json.loads(user)
            return response
        handlers[key] = capture
    aux = dict(constraints="约束内容", glossary="订单别名", reference="参考实体", doc="文档内容")
    ws, _ = _start(env, handlers, payload=_payload(aux=aux))
    assert ws.read_status()["status"] == "succeeded"
    preview = contract.build_aux_context(aux)
    assert seen["AxiomGeneration"]["context"] == preview
    for key in ("TermExtraction", "TermIdentification", "TermRefinement"):
        fragment = seen[key]["terminology_context"]
        assert fragment in preview and "订单别名" in fragment and "参考实体" in fragment
        assert "约束内容" not in fragment and "文档内容" not in fragment
    limited = contract.build_aux_context(aux, limit=18, terminology=True)
    assert "参考实体" not in limited
    assert "订单别名" not in limited


@pytest.mark.parametrize("changed", [False, True])
def test_package_reuses_only_matching_coverage(env, monkeypatch, changed):
    from app import package, workflow

    ToolRecorder().patch(monkeypatch)
    checked = []
    original = package.evaluate_coverage
    original_check = workflow._run_tool_sync

    def capture(*args):
        checked.append(True)
        return original(*args)

    def check(tool, working, base_uri):
        result = original_check(tool, working, base_uri)
        if changed and tool == "cq_coverage":
            result["input_digest"] = "earlier-version"
            result["data"]["coverage"]["questions"]["CQ1"]["state"] = "missing"
        return result

    monkeypatch.setattr(workflow, "_run_tool_sync", check)
    monkeypatch.setattr(package, "evaluate_coverage", capture)
    ws, _ = _start(env, _happy_handlers())
    assert ws.read_status()["questions"][0]["coverage"]["state"] == "covered"
    assert len(checked) == int(changed)

def test_review_context_reaches_model_without_changing_original(env, monkeypatch):
    recorder = ToolRecorder()
    recorder.patch(monkeypatch)
    handlers = _happy_handlers()
    original = handlers["CQAtomization"]
    captured = []
    def record(user, agent):
        captured.append(json.loads(user)["question"])
        return original
    handlers["CQAtomization"] = record
    ws, _ = _start(env, handlers, payload=_payload(review_context={"CQ1":["仅限有效订单"]}))
    assert "仅限有效订单" in captured[0]
    assert ws.read_status()["questions"][0]["text"] == QUESTION


def test_input_keeps_historical_question_ids(env):
    questions = [_question("ERP？"), {**_question("ERP?"), "id": "CQ2"}]
    ctx = RunContext(_payload(questions=questions), Workspace("run-init"), client=FakeClient({}))
    asyncio.run(agents.stage_input(ctx))
    saved = json.loads(ctx.ws.read_text("cqs.json"))
    assert saved["questions"] == questions
    assert ctx.stats["cq_count"] == 2 and not ctx.client.calls
