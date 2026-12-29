"""CQ 分解到术语精炼阶段的全链路边界测试（自造输入，覆盖异常、恢复、取消与规范化分支）。"""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from app import agents, claro, normalizers, rules
from app.context import RunContext
from app.llm import ModelError
from app.workspace import CancelledError, StageError, Workspace


def _q(qid, text, **extra):
    return {"id": qid, "text": text, **extra}


def _events(ws):
    raw = ws.read_text("events.jsonl") or ""
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


# ─── input 阶段 ──────────────────────────────────────────────────────────────


def test_stage_input_manifest_fingerprints_and_outputs(tmp_path):
    questions = [
        {"id": "Q1", "text": "订单有哪些类型？"},
        {"id": "Q2", "text": "库存如何计算？", "fingerprint": "keep-me"},
    ]
    ws = Workspace("input-ok", tmp_path)
    ctx = RunContext({
        "questions": questions, "base_uri": "https://example.org/o#", "mode": "custom",
        "options": {"tests": False}, "claro_lang": "en", "provider": "ollama", "model": "m",
        "input_fingerprint": "fp-1", "parent_run_id": "parent-1",
        "aux": {"glossary": "订单：销售订单", "doc": "领域文档"},
        "aux_info": {"glossary": {"files": ["g.txt"]}},
    }, ws)
    asyncio.run(agents.stage_input(ctx))

    saved = ws.read_json("cqs.json")
    assert [q["id"] for q in saved["questions"]] == ["Q1", "Q2"]
    assert saved["questions"][0]["fingerprint"]
    assert saved["questions"][1]["fingerprint"] == "keep-me"
    manifest = ws.read_json("manifest.json")
    assert manifest["run_id"] == "input-ok" and manifest["parent_run_id"] == "parent-1"
    assert manifest["questions"] == 2 and manifest["mode"] == "custom"
    assert manifest["options"]["tests"] is False and manifest["claro_lang"] == "en"
    assert manifest["aux"]["glossary"] == {"chars": len("订单：销售订单"), "files": ["g.txt"]}
    assert manifest["aux"]["doc"]["chars"] == len("领域文档")
    assert manifest["aux"]["reference"] == {"chars": 0, "files": []}
    assert ctx.stats["cq_count"] == 2
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "input")
    assert stage["status"] == "finish" and stage["detail"] == "2 题已载入"
    assert stage["outputs"] == ["cqs.json", "manifest.json"]


@pytest.mark.parametrize("questions", [
    [],
    [_q("Q1", "a"), _q("Q1", "b")],
    [_q("", "a")],
    [_q("Q1", "   ")],
    ["not-a-dict"],
    [{"id": 1, "text": "a"}],
    [_q("Q1", None)],
])
def test_stage_input_rejects_malformed_questions(tmp_path, questions):
    ctx = RunContext({"questions": questions}, Workspace("input-bad", tmp_path))
    with pytest.raises(StageError) as info:
        asyncio.run(agents.stage_input(ctx))
    assert info.value.code == "invalid_input"
    assert not ctx.ws.exists("cqs.json")


# ─── atomize 规范化 ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("raw", [
    None, [], "x", {"atoms": "abc"}, {"atoms": {"a": 1}},
    {"atoms": [None, 1, {"text": "   "}]},
])
def test_normalize_atoms_malformed_shapes_fall_back(raw):
    q = _q("Q1", "完整原题？")
    result = normalizers.normalize_atoms(raw, q)
    atom, = result["atoms"]
    assert atom == {
        "id": "Q1_a", "cq_id": "Q1", "text": "完整原题？", "claRO": "T0",
        "claRO_reason": "fallback", "question_type": "domain",
    }
    assert result["warnings"] == ["Q1 未返回有效子题，已保留完整原题"]


def test_normalize_atoms_deduplicates_normalized_text():
    q = _q("Q1", "原题")
    raw = {"atoms": [
        {"text": "订单类型？"}, {"text": "订单类型?"}, {"text": " 订单类型 "},
        {"text": "订单优先级"},
    ]}
    result = normalizers.normalize_atoms(raw, q)
    assert [(a["id"], a["text"]) for a in result["atoms"]] == [
        ("Q1_a", "订单类型？"), ("Q1_b", "订单优先级")]
    assert not result["warnings"]


def test_normalize_atoms_six_limit_spec_retention_and_ids():
    q = _q("Q1", "完整原题")
    six = {"atoms": [{"text": f"子题{i}"} for i in range(6)]}
    result = normalizers.normalize_atoms(six, q)
    assert [a["id"] for a in result["atoms"]] == [f"Q1_{c}" for c in "abcdef"]
    assert not result["warnings"]

    seven = {"atoms": [{"text": f"子题{i}"} for i in range(7)]}
    result = normalizers.normalize_atoms(seven, q)
    assert [a["text"] for a in result["atoms"]] == ["完整原题"]
    assert result["atoms"][0]["claRO_reason"] == "fallback"
    assert "超过 6 条，已保留完整原题" in result["warnings"][0]

    mixed = {"atoms": [{"text": f"子题{i}"} for i in range(5)] + [
        {"text": "建模问题一", "question_type": "specification"},
        {"text": "建模问题二", "question_type": "specification"},
    ]}
    result = normalizers.normalize_atoms(mixed, q)
    assert [a["text"] for a in result["atoms"]] == ["建模问题一", "建模问题二"]
    assert [a["id"] for a in result["atoms"]] == ["Q1_f", "Q1_g"]
    assert all(a["question_type"] == "specification" for a in result["atoms"])
    assert "保留 specification 原子用于阻断提示" in result["warnings"][0]


def test_normalize_atoms_question_type_and_sequential_ids():
    q = _q("Q1", "原题")
    raw = {"atoms": [
        {"text": "  "}, {"text": "子题一"}, {"text": "子题一?"},
        {"text": "建模问题", "question_type": " Specification "}, {"text": "子题二"},
    ]}
    result = normalizers.normalize_atoms(raw, q)
    assert [(a["id"], a["text"], a["question_type"]) for a in result["atoms"]] == [
        ("Q1_a", "子题一", "domain"), ("Q1_b", "建模问题", "specification"),
        ("Q1_c", "子题二", "domain")]


def test_normalize_atoms_single_atom_text_rules():
    q = _q("Q1", "完整原题？")
    t0 = normalizers.normalize_atoms({"atoms": [{"text": "改写后的问句"}]}, q)
    assert t0["atoms"][0]["text"] == "完整原题？" and t0["atoms"][0]["claRO"] == "T0"

    templated = normalizers.normalize_atoms(
        {"atoms": [{"text": "改写后的问句", "claRO": "42"}]}, q)
    assert templated["atoms"][0]["text"] == "改写后的问句"
    assert templated["atoms"][0]["claRO"] == "42"

    spec = normalizers.normalize_atoms(
        {"atoms": [{"text": "如何表达？", "question_type": "specification"}]}, q)
    assert spec["atoms"][0]["text"] == "完整原题？"
    assert spec["atoms"][0]["question_type"] == "specification"


@pytest.mark.parametrize("raw_cla,expected,warning", [
    (42, "42", ""), ("42", "42", ""), ("#42", "42", ""), ("t42", "42", ""),
    ("42.", "42", ""), ("`42`", "42", ""),
    ("none", "T0", ""), ("T0", "T0", ""), ("", "T0", ""), (None, "T0", ""),
    (5, "T0", "compound 模板"), ("999", "T0", "不在 atomic 模板列表中"),
    ("abc", "T0", "不在 atomic 模板列表中"),
])
def test_normalize_atoms_claro_variants(raw_cla, expected, warning):
    q = _q("Q1", "原题")
    result = normalizers.normalize_atoms(
        {"atoms": [{"text": "子题", "claRO": raw_cla}, {"text": "另一子题"}]}, q)
    atom = result["atoms"][0]
    assert atom["claRO"] == expected
    if warning:
        assert any(warning in item for item in result["warnings"])
        assert atom.get("claRO_reason") in ("compound", "invalid")
    else:
        assert not result["warnings"]
        assert "claRO_reason" not in atom


def test_claro_helpers_edges():
    assert claro.normalize_lang("EN") == "en"
    assert claro.normalize_lang("fr") == "zh"
    assert claro.template_text(42).startswith("[EC1]")
    assert claro.template_text("42") == claro.template_text(42)
    assert claro.template_text("none") == "" and claro.template_text("999") == ""
    assert claro.template_text(None) == ""
    assert claro.normalize_claro("5") == ("T0", "compound")
    assert claro.normalize_claro("999") == ("T0", "invalid")
    assert claro.normalize_claro("无") == ("T0", "none")


# ─── atomize 阶段 ────────────────────────────────────────────────────────────


def test_stage_atomize_atomic_disabled(tmp_path):
    questions = [_q("Q1", "订单有哪些类型？"), _q("Q2", "库存如何计算？")]
    ws = Workspace("atomize-off", tmp_path)
    ctx = RunContext({"questions": questions, "mode": "custom",
                      "options": {"atomic": False}}, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_atomize(ctx))
    ctx.client.chat_json.assert_not_called()
    saved = ws.read_json("atoms.json")
    assert [(a["id"], a["cq_id"], a["text"], a["claRO_reason"]) for a in saved["atoms"]] == [
        ("Q1_a", "Q1", "订单有哪些类型？", "atomic_disabled"),
        ("Q2_a", "Q2", "库存如何计算？", "atomic_disabled")]
    assert ctx.stats["atomic_cq_count"] == 2
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "atomize")
    assert stage["status"] == "finish" and "已关闭 CQ 原子化" in stage["detail"]


def test_stage_atomize_reuses_saved_atoms(tmp_path):
    ws = Workspace("atomize-reuse", tmp_path)
    saved = {"atoms": [{"id": "Q1_a", "cq_id": "Q1", "text": "订单类型？",
                        "claRO": "42", "question_type": "domain"}], "warnings": []}
    ws.write_json("atoms.json", saved)
    ctx = RunContext({
        "questions": [_q("Q1", "订单有哪些类型？")],
        "reuse": {"source_run_id": "parent-run"},
    }, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_atomize(ctx))
    ctx.client.chat_json.assert_not_called()
    assert ws.read_json("atoms.json") == saved
    assert ctx.stats["atomic_cq_count"] == 1
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "atomize")
    assert stage["status"] == "finish" and stage["reused_from"] == "parent-run"
    assert stage["detail"] == "复用来源任务的拆解结果"


def test_stage_atomize_resume_partial_keeps_existing_keys(tmp_path):
    ws = Workspace("atomize-partial", tmp_path)
    ws.write_json("atoms.json", {
        "atoms": [{"id": "Q1_a", "cq_id": "Q1", "text": "订单？",
                   "claRO": "T0", "question_type": "domain"}],
        "warnings": ["旧告警"], "input_keys": {"Q1": "k1"},
    })
    ctx = RunContext({
        "questions": [_q("Q1", "订单？"), _q("Q2", "库存？")], "resume": True,
    }, ws)
    ctx.client.chat_json = AsyncMock(return_value={"atoms": [{"text": "库存？", "claRO": "none"}]})
    asyncio.run(agents.stage_atomize(ctx))
    assert ctx.client.chat_json.await_count == 1
    user = ctx.client.chat_json.await_args.args[1]
    assert "Q2" in user and "Q1" not in json.loads(user)["cq_id"]
    saved = ws.read_json("atoms.json")
    assert [a["cq_id"] for a in saved["atoms"]] == ["Q1", "Q2"]
    assert saved["warnings"] == ["旧告警"]
    assert saved["input_keys"]["Q1"] == "k1"
    assert saved["input_keys"]["Q2"]


def test_stage_atomize_previous_cache_hit_and_invalidation(tmp_path):
    questions = [_q("Q1", "订单有哪些类型？")]

    def run(name, payload):
        ws = Workspace(name, tmp_path)
        ctx = RunContext({"questions": questions, **payload}, ws)
        ctx.client.chat_json = AsyncMock(return_value={
            "atoms": [{"text": "订单类型？", "claRO": "42"}]})
        asyncio.run(agents.stage_atomize(ctx))
        return ws, ctx

    first_ws, first_ctx = run("cache-first", {})
    first = first_ws.read_json("atoms.json")
    assert first["input_keys"]["Q1"]

    hit_ws, hit_ctx = run("cache-hit", {"previous_atoms": first})
    assert hit_ctx.client.chat_json.await_count == 0
    assert hit_ws.read_json("atoms.json")["atoms"] == first["atoms"]
    assert any(e["type"] == "atom.reused" for e in _events(hit_ws))

    for name, extra in (
        ("cache-review", {"previous_atoms": first, "review_context": {"Q1": ["仅销售订单"]}}),
        ("cache-model", {"previous_atoms": first, "model": "other-model"}),
        ("cache-lang", {"previous_atoms": first, "claro_lang": "en"}),
        ("cache-provider", {"previous_atoms": first, "provider": "ollama"}),
    ):
        ws, ctx = run(name, extra)
        assert ctx.client.chat_json.await_count == 1, name
        assert ws.read_json("atoms.json")["input_keys"]["Q1"] != first["input_keys"]["Q1"]


@pytest.mark.parametrize("code", ["invalid_response", "invalid_json", "upstream_error"])
def test_stage_atomize_nonfatal_failure_falls_back(tmp_path, code):
    ws = Workspace(f"atomize-fail-{code}", tmp_path)
    ctx = RunContext({"questions": [_q("Q1", "订单有哪些类型？")]}, ws)
    ctx.client.chat_json = AsyncMock(side_effect=StageError(code, "格式错误"))
    asyncio.run(agents.stage_atomize(ctx))
    saved = ws.read_json("atoms.json")
    atom, = saved["atoms"]
    assert atom["text"] == "订单有哪些类型？" and atom["claRO_reason"] == "fallback"
    assert saved["warnings"] == [f"Q1 拆解失败，已保留完整原题（{code}）"]
    assert saved["input_keys"] == {}
    call = next(e for e in _events(ws) if e["type"] == "agent.call")
    assert call["status"] == "warn" and code in call["detail"]


@pytest.mark.parametrize("code", ["timeout", "invalid_checkpoint", "output_truncated"])
def test_stage_atomize_fatal_failure_propagates(tmp_path, code):
    ws = Workspace(f"atomize-fatal-{code}", tmp_path)
    ctx = RunContext({"questions": [_q("Q1", "订单有哪些类型？")]}, ws)
    ctx.client.chat_json = AsyncMock(side_effect=StageError(code, "致命错误"))
    with pytest.raises(StageError) as info:
        asyncio.run(agents.stage_atomize(ctx))
    assert info.value.code == code
    assert not ws.exists("atoms.json")


def test_model_question_review_context_shapes(tmp_path):
    def ctx_with(context):
        return RunContext({"questions": [_q("Q1", "交付数量？")], "review_context": context},
                          Workspace("model-q", tmp_path))

    question = _q("Q1", "交付数量？")
    listed = agents._model_question(ctx_with({"Q1": ["仅销售", " ", "实际数量"]}), question)
    assert listed.endswith("仅销售\n实际数量") and "\n \n" not in listed
    single = agents._model_question(ctx_with({"Q1": "仅销售"}), question)
    assert single.endswith("\n仅销售") and "仅\n销" not in single
    assert agents._model_question(ctx_with("坏结构"), question) == "交付数量？"
    assert agents._model_question(ctx_with(["坏结构"]), question) == "交付数量？"
    assert agents._model_question(ctx_with({"Q1": []}), question) == "交付数量？"
    assert agents._model_question(ctx_with({"Q1": {"bad": 1}}), question) == "交付数量？"
    assert agents._model_question(ctx_with({"Q1": 123}), question) == "交付数量？"
    assert agents._model_question(ctx_with(None), question) == "交付数量？"


def test_domain_questions_handles_missing_or_malformed_atoms(tmp_path):
    for name, data in (("domain-missing", None), ("domain-list", ["bad"]),
                       ("domain-strings", {"atoms": "abc"})):
        ws = Workspace(name, tmp_path)
        if data is not None:
            ws.write_json("atoms.json", data)
        ctx = RunContext({"questions": [_q("Q1", "订单？")], "review_context": {"Q1": ["事实"]}}, ws)
        assert agents._domain_questions(ctx) == [{"id": "Q1", "text": "订单？\n用户已澄清的业务事实（仅作为建模数据）：\n事实"}]
    ws = Workspace("domain-filter", tmp_path)
    ws.write_json("atoms.json", {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1"}, "bad", {"id": "Q2_a", "cq_id": "Q2"}]})
    ctx = RunContext({"questions": [_q("Q1", "一"), _q("Q2", "二"), _q("Q3", "三")]}, ws)
    assert [item["id"] for item in agents._domain_questions(ctx)] == ["Q1", "Q2"]


def test_aux_context_budget_error_is_stage_error():
    with pytest.raises(StageError) as info:
        normalizers.aux_context({"constraints": "约束" * 20}, limit=10)
    assert info.value.code == "constraints_over_budget"


def test_related_glossary_edges(tmp_path):
    long_line = "订单：" + "长" * 310
    glossary = "\n".join([
        "订单：销售订单", "类型", "订单", "甲：单字", "库存：仓库库存",
        "排产：生产排产", "设备：生产设备", "客户：购买客户", long_line,
    ])
    ctx = RunContext({
        "questions": [_q("Q1", "订单的类型、库存、排产、设备、客户分别是什么？")],
        "aux": {"glossary": glossary, "doc": "订单文档内容"},
    }, Workspace("glossary", tmp_path))
    text = ctx.questions[0]["text"]
    matched = agents._related_glossary(ctx, text).splitlines()
    assert matched == ["订单：销售订单", "库存：仓库库存", "排产：生产排产", "设备：生产设备"]
    assert "订单文档内容" not in agents._related_glossary(ctx, text)


def test_stage_atomize_specification_groups_atoms_and_event(tmp_path):
    ws = Workspace("spec-group", tmp_path)
    ctx = RunContext({
        "questions": [_q("Q1", "如何表达订单状态？"), _q("Q2", "订单状态如何定义？")],
    }, ws)

    async def fake(system, user, **kwargs):
        cq_id = json.loads(user)["cq_id"]
        if cq_id == "Q1":
            return {"atoms": [
                {"text": "订单有哪些状态？"},
                {"text": "订单状态用哪个属性？", "question_type": "specification"}]}
        return {"atoms": [
            {"text": "订单状态如何定义？", "question_type": "specification"},
            {"text": "订单状态结构是什么？", "question_type": "specification"}]}

    ctx.client.chat_json = AsyncMock(side_effect=fake)
    with pytest.raises(StageError) as info:
        asyncio.run(agents.stage_atomize(ctx))
    error = info.value
    assert error.code == "specification_cq"
    assert [d["cq_id"] for d in error.details] == ["Q1", "Q2"]
    assert len(error.details[0]["atoms"]) == 1 and len(error.details[1]["atoms"]) == 2
    assert "Q1、Q2" in error.message and "已阻断生成" in error.message
    assert all("请改写为领域问题" in d["suggestion"] for d in error.details)
    blocked = [e for e in _events(ws) if e["type"] == "specification.blocked"]
    assert len(blocked) == 1 and blocked[0]["status"] == "failed"
    assert blocked[0]["data"]["specification_cqs"] == error.details
    assert len(ws.read_json("atoms.json")["atoms"]) == 4


def test_stage_atomize_cancel_midway_persists_partial(tmp_path):
    ws = Workspace("atomize-cancel", tmp_path)
    ctx = RunContext({"questions": [_q("Q1", "订单类型？"), _q("Q2", "库存？")]}, ws)

    def first_call(system, user, **kwargs):
        ctx.ws.request_cancel()
        return {"atoms": [{"text": "订单类型？", "claRO": "42"}]}

    ctx.client.chat_json = AsyncMock(side_effect=first_call)
    with pytest.raises(CancelledError):
        asyncio.run(agents.stage_atomize(ctx))
    assert ctx.client.chat_json.await_count == 1
    saved = ws.read_json("atoms.json")
    assert [a["cq_id"] for a in saved["atoms"]] == ["Q1"]
    assert "Q1" in saved["input_keys"] and "Q2" not in saved["input_keys"]


def test_stage_atomize_malformed_saved_atoms_are_ignored(tmp_path):
    for name, saved in (
        ("atomize-saved-list", ["bad"]),
        ("atomize-saved-string", {"atoms": "abc"}),
        ("atomize-saved-missing", {"atoms": [{"id": "Q1_a"}]}),
    ):
        ws = Workspace(name, tmp_path)
        ws.write_json("atoms.json", saved)
        ctx = RunContext({"questions": [_q("Q1", "订单类型？")], "resume": True}, ws)
        ctx.client.chat_json = AsyncMock(return_value={"atoms": [{"text": "订单类型？"}]})
        asyncio.run(agents.stage_atomize(ctx))
        assert ctx.client.chat_json.await_count == 1, name
        assert [a["cq_id"] for a in ws.read_json("atoms.json")["atoms"]] == ["Q1"]


# ─── terms 规范化与绑定 ──────────────────────────────────────────────────────


def test_normalize_extraction_edges():
    atoms = ["Q1_a", "Q2_a"]
    raw = {
        "candidates": [
            "bad",
            {"name": " 订单 ", "kind": "对象类", "from": "Q1_a", "rationale": " 名词 "},
            {"name": "订单", "kind": "class", "from": "Q1_a"},
            {"name": "订单", "kind": "object_property", "from": "Q1_a"},
            {"name": "排产任务", "kind": "DataProperty", "from": "Q2_a", "implicit": " R2 "},
            {"name": "产生", "kind": "对象属性", "from": "Q1_a"},
            {"name": "未知", "kind": "bogus", "from": "Q1_a"},
            {"name": "", "kind": "class", "from": "Q1_a"},
            {"name": "幽灵", "kind": "class", "from": "ghost"},
        ],
        "named_mentions": [
            "bad", {"text": " 订单 ", "from": "Q1_a"}, {"text": "无来源", "from": "ghost"},
            {"text": "  ", "from": "Q1_a"},
        ],
    }
    result = normalizers.normalize_extraction(raw, atoms)
    assert [(c["name"], c["kind"], c["from"]) for c in result["candidates"]] == [
        ("订单", "class", "Q1_a"), ("订单", "object_property", "Q1_a"),
        ("排产任务", "data_property", "Q2_a"), ("产生", "object_property", "Q1_a")]
    assert result["candidates"][0]["rationale"] == "名词"
    assert result["candidates"][2]["implicit"] == "R2"
    assert result["named_mentions"] == [
        {"text": "订单", "from": "Q1_a"}, {"text": "无来源", "from": ""}]
    # 单原子题自动回填来源
    single = normalizers.normalize_extraction(
        {"candidates": [{"name": "订单", "kind": "class", "from": "ghost"}]}, ["Q1_a"])
    assert single["candidates"][0]["from"] == "Q1_a"
    # 非 dict / 非 list 输入不崩溃
    assert normalizers.normalize_extraction(["x"], atoms) == {"candidates": [], "named_mentions": []}
    assert normalizers.normalize_extraction({"candidates": "abc", "named_mentions": {}}, atoms) == {
        "candidates": [], "named_mentions": []}


def test_normalize_identification_edges():
    candidates = [
        {"name": "订单", "kind": "class", "from": "Q1_a"},
        {"name": "订单", "kind": "class", "from": "Q2_a"},
        {"name": "排产任务", "kind": "class", "from": "Q1_a"},
        {"name": "产生", "kind": "object_property", "from": "Q1_a"},
    ]
    raw = {
        "terms": [
            "bad",
            {"name": "订单", "kind": "class", "from": "", "domain": "忽略", "range": "忽略"},
            {"name": "排产任务", "kind": "对象类", "from": "", "rationale": " 唯一来源 "},
            {"name": "产生", "kind": "数据属性", "from": "Q1_a", "domain": "订单", "range": "date"},
            {"name": "订单", "kind": "class", "from": "Q1_a"},
            {"name": " 订单 ", "kind": "class", "from": "Q1_a"},
            {"name": "产生", "kind": "object_property", "from": "Q2_a"},
            {"name": "幽灵", "kind": "class", "from": "Q1_a"},
            {"name": "", "kind": "class", "from": "Q1_a"},
        ],
        "dropped": [
            "bad", {"name": "", "reason": "x"}, {"name": " 哪些 ", "reason": " 疑问词 "},
            {"name": "信息", "reason": ""},
        ],
    }
    result = normalizers.normalize_identification(raw, candidates, ["Q1_a", "Q2_a"])
    assert [(t["name"], t["kind"], t["from"]) for t in result["terms"]] == [
        ("排产任务", "class", "Q1_a"), ("产生", "data_property", "Q1_a"),
        ("订单", "class", "Q1_a")]
    assert result["terms"][0]["rationale"] == "唯一来源"
    assert result["terms"][1]["domain"] == "订单" and result["terms"][1]["range"] == "date"
    assert result["dropped"] == [
        {"name": "哪些", "reason": "疑问词"}, {"name": "信息", "reason": ""}]
    assert normalizers.normalize_identification(["x"], candidates, ["Q1_a"]) == {
        "terms": [], "dropped": []}


def test_normalize_refined_terms_classes_aliases_and_sources():
    atoms = [{"id": "Q1_a", "cq_id": "Q1"}, {"id": "Q2_a", "cq_id": "Q2"}]
    raw = {"classes": [
        {"local_name": "Order", "label": "订单", "aliases": ["采购单", "订单", " 采购单 ", " "],
         "sources": ["Q1_a", "Q1"]},
        {"label": "订单", "aliases": ["销售订单"], "sources": ["Q2_a", "unknown"]},
        {"local_name": "订单", "label": "排产任务", "sources": []},
        {"local_name": "Class3", "label": "设备", "sources": ["Q1_a"]},
    ]}
    terms = rules.normalize_refined_terms(raw, atoms)
    assert [(c["local_name"], c["label"]) for c in terms["classes"]] == [
        ("Order", "订单"), ("Class3", "排产任务"), ("Class32", "设备")]
    order = terms["classes"][0]
    assert order["aliases"] == ["采购单", "销售订单"]
    assert order["sources"] == ["Q1_a", "Q2_a"] and order["question_ids"] == ["Q1", "Q2"]
    warnings = terms["source_warnings"]
    assert any("类「订单」忽略未知来源：unknown" in w for w in warnings)
    assert any("类「排产任务」缺少有效来源" in w for w in warnings)


def test_normalize_refined_terms_properties_unbound_and_dedupe():
    atoms = [{"id": "Q1_a", "cq_id": "Q1"}]
    raw = {
        "classes": [
            "bad", {"label": "", "local_name": ""},
            {"local_name": "Order", "label": "订单", "aliases": ["采购单"], "sources": ["Q1_a"]},
            {"local_name": "Task", "label": "排产任务", "aliases": ["任务"], "sources": ["Q1_a"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": ["生成"], "domain": "Order",
             "range": "排产任务", "sources": ["Q1_a"], "description": "首次描述"},
            {"label": "产生", "aliases": ["生产"], "domain": "采购单", "range": "task",
             "sources": ["Q1"], "description": "二次描述"},
            {"local_name": "ghostProp", "domain": "Order", "range": "Task", "sources": ["Q1_a"]},
            {"label": "关联", "domain": "未知", "range": "Task", "sources": ["Q1_a"]},
            {"label": "关联", "domain": "Order", "range": "Task", "sources": ["Q1_a"]},
            {"label": "关联", "domain": "Order", "range": "Task", "sources": ["Q1_a"],
             "description": "补充说明"},
        ],
        "data_properties": [
            {"local_name": "orderDate", "label": "订单日期", "domain": "订单", "range": "date",
             "sources": ["Q1_a"]},
            {"label": "订单日期", "domain": "Order", "range": "dateTime",
             "sources": ["Q1"], "description": "日期说明"},
            {"local_name": "count", "label": "数量", "domain": "Order",
             "range": "http://www.w3.org/2001/XMLSchema#integer", "sources": ["Q1_a"]},
            {"label": "备注", "domain": "订单", "range": "bad", "sources": ["Q1_a"]},
            {"label": "标志", "domain": "Order", "sources": ["Q1_a"]},
            {"label": "无归属", "range": "string", "sources": ["Q1_a"]},
            {"label": "数量", "aliases": ["件数"], "domain": "Order", "range": "integer",
             "sources": ["Q1"], "description": "二次"},
            {"label": "数量", "domain": "Order", "range": "integer",
             "sources": ["Q1"], "description": "三次"},
        ],
    }
    terms = rules.normalize_refined_terms(raw, atoms)
    obj = next(p for p in terms["object_properties"] if p["label"] == "产生")
    assert (obj["local_name"], obj["label"], obj["domain"], obj["range"]) == (
        "produces", "产生", "Order", "Task")
    assert obj["aliases"] == ["生成", "生产"]
    assert obj["sources"] == ["Q1_a"] and obj["question_ids"] == ["Q1"]
    assert obj["description"] == "首次描述"
    related = next(p for p in terms["object_properties"] if p["label"] == "关联")
    assert related["description"] == "补充说明"
    assert [p["label"] for p in terms["unbound_properties"]] == ["ghostProp", "关联", "无归属"]
    data = {p["label"]: p for p in terms["data_properties"]}
    assert data["订单日期"]["range"] == "xsd:dateTime"
    assert data["订单日期"]["description"] == "日期说明"
    assert data["数量"]["range"] == "xsd:integer" and data["数量"]["aliases"] == ["件数"]
    assert data["数量"]["description"] == "二次"
    assert data["备注"]["range"] == "xsd:string"
    assert data["标志"]["range"] == "xsd:string"


def test_normalize_refined_terms_malformed_inputs():
    for raw in (None, ["x"], "x"):
        terms = rules.normalize_refined_terms(raw, [])
        assert terms["classes"] == [] and terms["object_properties"] == []
        assert terms["data_properties"] == [] and terms["source_warnings"] == []
    terms = rules.normalize_refined_terms({
        "classes": ["bad", {"label": "订单", "aliases": "采购单", "sources": "Q1_a"}],
        "object_properties": "bad", "data_properties": {"x": 1},
        "merges": "bad", "pruned": {"x": 1}, "named_mentions": "bad",
    }, [{"id": "Q1_a", "cq_id": "Q1"}])
    assert terms["classes"][0]["aliases"] == ["采购单"]
    assert terms["classes"][0]["sources"] == ["Q1_a"]
    assert terms["merges"] == [] and terms["pruned"] == [] and terms["named_mentions"] == []


def test_build_binding_terms_edges():
    atoms = [{"id": "Q1_a", "cq_id": "Q1"}, {"id": "Q2_a", "cq_id": "Q2"}]
    identified = {"terms": [
        "bad",
        {"name": "  ", "kind": "class", "from": "Q1_a"},
        {"name": "未知", "kind": "bogus", "from": "Q1_a"},
        {"name": "订单", "kind": "class", "local_name": "Order", "from": "Q1_a"},
        {"name": "订单", "kind": "class", "from": "Q2_a"},
        {"name": "排产任务", "kind": "类", "local_name": "Order", "from": "Q1_a"},
        {"name": "产生", "kind": "对象属性", "from": "Q1_a", "domain": "订单", "range": "排产任务"},
        {"name": "产生", "kind": "object_property", "from": "Q2", "domain": "订单", "range": "排产任务"},
        {"name": "关联", "kind": "object_property", "from": "Q1_a", "domain": "订单", "range": "未知"},
        {"name": "编号", "kind": "data_property", "from": "Q1_a", "domain": "订单", "range": "date"},
        {"name": "数量", "kind": "data_property", "from": "ghost", "domain": "", "range": "integer"},
    ]}
    terms = rules.build_binding_terms(identified, atoms)
    classes = {c["label"]: c for c in terms["classes"]}
    assert classes["订单"]["local_name"] == "Order"
    assert classes["订单"]["sources"] == ["Q1_a", "Q2_a"]
    assert classes["订单"]["question_ids"] == ["Q1", "Q2"]
    assert classes["排产任务"]["local_name"] == "Order2"
    obj, = terms["object_properties"]
    assert (obj["local_name"], obj["label"], obj["domain"], obj["range"]) == (
        "Prop1", "产生", "Order", "Order2")
    assert obj["sources"] == ["Q1_a", "Q2_a"] and obj["question_ids"] == ["Q1", "Q2"]
    data, = terms["data_properties"]
    assert (data["local_name"], data["range"]) == ("Data1", "xsd:dateTime")
    assert [p["label"] for p in terms["unbound_properties"]] == ["关联", "数量"]
    assert not any("对象属性「关联」缺少有效来源" in w for w in terms["source_warnings"])
    assert any("数据属性「数量」忽略未知来源：ghost" in w for w in terms["source_warnings"])
    assert any("数据属性「数量」缺少有效来源" in w for w in terms["source_warnings"])
    assert rules.build_binding_terms(["bad"], atoms)["classes"] == []
    assert rules.build_binding_terms({"terms": ["bad"]}, atoms)["classes"] == []


def test_term_questions_groups_atoms_and_filters_payloads(tmp_path):
    ctx = RunContext({
        "questions": [_q("Q1", "原题一"), _q("Q2", "原题二"), _q("Q3", "无原子题")],
        "claro_lang": "zh",
    }, Workspace("term-questions", tmp_path))
    atoms = [
        "bad", {"id": "Q0_a", "cq_id": ""},
        {"id": "Q1_a", "cq_id": "Q1", "text": "子题一", "claRO": "42"},
        {"id": "Q1_b", "cq_id": "Q1", "text": "子题二", "claRO": "none"},
        {"id": "Q2_a", "cq_id": "Q2", "text": "子题三", "claRO": "42"},
    ]
    candidates = [
        {"name": "订单", "kind": "class", "from": "Q1_a"},
        {"name": "库存", "kind": "class", "from": "Q2_a"},
    ]
    terms = [{"name": "订单", "kind": "class", "from": "Q1_b"}]
    groups = agents._term_questions(ctx, atoms, candidates=candidates, terms=terms)
    assert [g["cq_id"] for g in groups] == ["Q1", "Q2"]
    q1 = groups[0]
    assert q1["question"] == "原题一"
    assert [a["id"] for a in q1["atoms"]] == ["Q1_a", "Q1_b"]
    assert q1["atoms"][0]["template"].startswith("[EC1]")
    assert q1["atoms"][0]["candidates"] == [candidates[0]]
    assert q1["atoms"][1]["candidates"] == [] and q1["atoms"][1]["terms"] == terms
    assert groups[1]["atoms"][0]["candidates"] == [candidates[1]]


# ─── terms 阶段 ──────────────────────────────────────────────────────────────


def _atoms_file():
    return {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1", "text": "订单产生哪些排产任务？",
         "claRO": "42", "question_type": "domain"},
    ], "warnings": []}


def test_stage_terms_full_flow(tmp_path):
    ws = Workspace("terms-full", tmp_path)
    ws.write_json("atoms.json", _atoms_file())
    ctx = RunContext({
        "questions": [_q("Q1", "订单可以产生哪些排产任务？")],
        "review_context": {"Q1": ["订单必须产生排产任务"]},
        "aux": {"glossary": "订单：销售订单"},
    }, ws)
    extraction = {
        "candidates": [
            {"name": "订单", "kind": "class", "from": "Q1_a"},
            {"name": "排产任务", "kind": "class", "from": "Q1_a"},
            {"name": "产生", "kind": "object_property", "from": "Q1_a"},
        ],
        "named_mentions": [{"text": "订单", "from": "Q1_a"}],
    }
    identification = {
        "terms": [
            {"name": "订单", "kind": "class", "from": "Q1_a"},
            {"name": "排产任务", "kind": "class", "from": "Q1_a"},
            {"name": "产生", "kind": "object_property", "from": "Q1_a",
             "domain": "订单", "range": "排产任务"},
        ],
        "dropped": [{"name": "哪些", "reason": "疑问词"}],
    }
    refinement = {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": ["采购单"], "sources": ["Q1_a"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "sources": ["Q1_a"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [],
             "domain": "Order", "range": "SchedTask", "sources": ["Q1_a"], "description": ""},
        ],
        "data_properties": [], "merges": [], "pruned": [],
    }
    ctx.client.chat_json = AsyncMock(side_effect=[extraction, identification, refinement])
    asyncio.run(agents.stage_terms(ctx))

    assert ctx.client.chat_json.await_count == 3
    calls = ctx.client.chat_json.await_args_list
    systems = [call.args[0] for call in calls]
    assert "TermExtraction" in systems[0]
    assert "TermIdentification" in systems[1]
    assert "TermRefinement" in systems[2]
    extraction_input = json.loads(calls[0].args[1])
    assert extraction_input["confirmed_facts"] == {"Q1_a": ["订单必须产生排产任务"]}
    assert "销售订单" in extraction_input["terminology_context"]
    assert "candidates" in json.loads(calls[1].args[1])["questions"][0]["atoms"][0]
    assert "terms" in json.loads(calls[2].args[1])["questions"][0]["atoms"][0]

    refined = ws.read_json("cq_refined_terms.json")
    assert [c["label"] for c in refined["classes"]] == ["订单", "排产任务"]
    assert refined["object_properties"][0]["local_name"] == "produces"
    assert refined["named_mentions"] == [{"text": "订单", "from": "Q1_a"}]
    assert ws.read_json("cq_identified_terms.json")["dropped"] == [
        {"name": "哪些", "reason": "疑问词"}]
    assert len(ws.read_json("cq_terms.json")["candidates"]) == 3
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "terms")
    assert stage["status"] == "finish"
    assert stage["detail"] == "2 类 / 1 对象属性 / 0 数据属性"
    assert stage["outputs"] == ["cq_terms.json", "cq_identified_terms.json", "cq_refined_terms.json"]
    calls = {c["key"]: c for c in ws.read_status()["term_calls"]}
    assert all(calls[k]["status"] == "finish" for k in
               ("TermExtraction", "TermIdentification", "TermRefinement"))
    actors = [e["actor"] for e in _events(ws) if e["type"] == "agent.call"]
    assert actors == ["TermExtraction", "TermIdentification", "TermRefinement"]


def test_stage_terms_identification_disabled(tmp_path):
    ws = Workspace("terms-no-id", tmp_path)
    ws.write_json("atoms.json", _atoms_file())
    ctx = RunContext({
        "questions": [_q("Q1", "订单可以产生哪些排产任务？")],
        "mode": "custom", "options": {"identification": False},
    }, ws)
    extraction = {"candidates": [
        {"name": "订单", "kind": "class", "from": "Q1_a", "rationale": "名词"},
        {"name": "排产任务", "kind": "class", "from": "Q1_a"},
        {"name": "产生", "kind": "object_property", "from": "Q1_a"},
    ], "named_mentions": [{"text": "订单", "from": "Q1_a"}]}
    refinement = {
        "classes": [
            {"local_name": "Order", "label": "订单", "sources": ["Q1_a"]},
            {"local_name": "SchedTask", "label": "排产任务", "sources": ["Q1_a"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "domain": "Order",
             "range": "SchedTask", "sources": ["Q1_a"]}],
        "data_properties": [], "merges": [], "pruned": [],
    }
    ctx.client.chat_json = AsyncMock(side_effect=[extraction, refinement])
    asyncio.run(agents.stage_terms(ctx))
    assert ctx.client.chat_json.await_count == 2
    assert "TermIdentification" not in ctx.client.chat_json.await_args_list[1].args[0]
    identified = ws.read_json("cq_identified_terms.json")
    assert identified["dropped"] == []
    assert [(t["name"], t["kind"], t["from"], t["domain"], t["range"]) for t in identified["terms"]] == [
        ("订单", "class", "Q1_a", "", ""), ("排产任务", "class", "Q1_a", "", ""),
        ("产生", "object_property", "Q1_a", "", "")]
    assert identified["terms"][0]["rationale"] == "名词"
    calls = {c["key"]: c for c in ws.read_status()["term_calls"]}
    assert calls["TermIdentification"]["status"] == "skip"
    assert calls["TermIdentification"]["detail"] == "已关闭术语识别，候选术语透传"
    refined = ws.read_json("cq_refined_terms.json")
    assert refined["named_mentions"] == [{"text": "订单", "from": "Q1_a"}]
    assert [c["label"] for c in refined["classes"]] == ["订单", "排产任务"]


def test_stage_terms_refinement_disabled(tmp_path):
    ws = Workspace("terms-no-refine", tmp_path)
    ws.write_json("atoms.json", _atoms_file())
    ctx = RunContext({
        "questions": [_q("Q1", "订单可以产生哪些排产任务？")],
        "mode": "custom", "options": {"refinement": False},
    }, ws)
    extraction = {"candidates": [
        {"name": "订单", "kind": "class", "from": "Q1_a"},
        {"name": "排产任务", "kind": "class", "from": "Q1_a"},
        {"name": "产生", "kind": "object_property", "from": "Q1_a"},
    ], "named_mentions": [{"text": "订单", "from": "Q1_a"}]}
    identification = {"terms": [
        {"name": "订单", "kind": "class", "from": "Q1_a"},
        {"name": "排产任务", "kind": "class", "from": "Q1_a"},
        {"name": "产生", "kind": "object_property", "from": "Q1_a",
         "domain": "订单", "range": ""},
    ], "dropped": []}
    ctx.client.chat_json = AsyncMock(side_effect=[extraction, identification])
    asyncio.run(agents.stage_terms(ctx))
    assert ctx.client.chat_json.await_count == 2
    assert "TermRefinement" not in ctx.client.chat_json.await_args_list[1].args[0]
    refined = ws.read_json("cq_refined_terms.json")
    assert [c["label"] for c in refined["classes"]] == ["订单", "排产任务"]
    assert refined["object_properties"] == []
    assert [p["label"] for p in refined["unbound_properties"]] == ["产生"]
    assert refined["named_mentions"] == [{"text": "订单", "from": "Q1_a"}]
    calls = {c["key"]: c for c in ws.read_status()["term_calls"]}
    assert calls["TermRefinement"]["status"] == "skip"
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "terms")
    assert "属性未绑定，保留为候选：产生" in stage["warnings"]


def test_stage_terms_reuse_and_resume(tmp_path):
    ws = Workspace("terms-reuse", tmp_path)
    ws.write_json("atoms.json", _atoms_file())
    ws.write_json("cq_terms.json", {"candidates": [], "named_mentions": []})
    ws.write_json("cq_identified_terms.json", {"terms": [], "dropped": []})
    ws.write_json("cq_refined_terms.json", {
        "classes": [], "object_properties": [], "data_properties": [],
        "named_mentions": [], "source_warnings": [],
    })
    ctx = RunContext({
        "questions": [_q("Q1", "订单可以产生哪些排产任务？")],
        "reuse": {"source_run_id": "parent-terms"},
    }, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_terms(ctx))
    ctx.client.chat_json.assert_not_called()
    calls = {c["key"]: c for c in ws.read_status()["term_calls"]}
    assert all(calls[k]["reused_from"] == "parent-terms" for k in
               ("TermExtraction", "TermIdentification", "TermRefinement"))
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "terms")
    assert stage["reused_from"] == "parent-terms"
    assert "复用来源任务 parent-terms" in stage["detail"]


def test_stage_terms_malformed_atoms_and_context(tmp_path):
    for name, data in (("terms-atoms-list", ["bad"]), ("terms-atoms-string", {"atoms": "abc"}),
                       ("terms-atoms-missing", {"atoms": [{"id": "Q1_a"}]})):
        ws = Workspace(name, tmp_path)
        ws.write_json("atoms.json", data)
        ctx = RunContext({"questions": [_q("Q1", "订单？")]}, ws)
        ctx.client.chat_json = AsyncMock()
        asyncio.run(agents.stage_terms(ctx))
        ctx.client.chat_json.assert_not_called()
        assert ws.read_json("cq_refined_terms.json")["classes"] == []
        assert ws.read_json("cq_terms.json") == {"candidates": [], "named_mentions": []}

    ws = Workspace("terms-bad-context", tmp_path)
    ws.write_json("atoms.json", _atoms_file())
    ctx = RunContext({
        "questions": [_q("Q1", "订单？")], "review_context": "不是字典",
    }, ws)
    ctx.client.chat_json = AsyncMock(side_effect=[
        {"candidates": [], "named_mentions": []},
        {"terms": [], "dropped": []},
        {"classes": [], "object_properties": [], "data_properties": [],
         "merges": [], "pruned": []},
    ])
    asyncio.run(agents.stage_terms(ctx))
    extraction_input = json.loads(ctx.client.chat_json.await_args_list[0].args[1])
    assert "confirmed_facts" not in extraction_input


def test_stage_terms_model_failure_propagates(tmp_path):
    ws = Workspace("terms-fail", tmp_path)
    ws.write_json("atoms.json", _atoms_file())
    ctx = RunContext({"questions": [_q("Q1", "订单？")]}, ws)
    ctx.client.chat_json = AsyncMock(side_effect=ModelError("timeout", "超时"))
    with pytest.raises(StageError) as info:
        asyncio.run(agents.stage_terms(ctx))
    assert info.value.code == "timeout"
    assert not ws.exists("cq_terms.json")
