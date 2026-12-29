"""公理阶段 LLM 输出校验的完整性测试（不调用模型、不依赖网络/容器）。

覆盖：JSON 外壳校验、模型调用缓存/重试、derive_axioms 每种公理的通过/丢弃/合并/转规则、
候选与澄清、兜底澄清，以及 apply_reviews 的决定校验与边界分支。
"""
import asyncio
from unittest.mock import AsyncMock

import pytest

import contract
from app import agents, axioms, config, reviews
from app.context import RunContext, validate_response
from app.llm import ModelError
from app.workspace import StageError, Workspace


def _question(qid, text):
    return {"id": qid, "original_id": qid, "line": 1, "text": text,
            "fingerprint": contract.question_fingerprint(text)}


def _atoms_for(questions):
    return [{"id": f"{q['id']}_a", "cq_id": q["id"], "text": q["text"],
             "claRO": "T2", "question_type": "domain"} for q in questions]


def _terms(question_ids=("CQ1",)):
    qids = list(question_ids)
    return {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": ["采购单"],
             "sources": [f"{qids[0]}_a"], "question_ids": qids},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [],
             "sources": [f"{qids[0]}_a"], "question_ids": qids},
            {"local_name": "Device", "label": "设备", "aliases": [],
             "sources": [f"{qids[0]}_a"], "question_ids": qids},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": ["生产"],
             "domain": "Order", "range": "SchedTask", "sources": [f"{qids[0]}_a"],
             "question_ids": qids, "description": "订单产生任务"},
            {"local_name": "uses", "label": "使用", "aliases": [],
             "domain": "Order", "range": "Device", "sources": [f"{qids[0]}_a"],
             "question_ids": qids, "description": "订单使用设备"},
            {"local_name": "relates", "label": "关联", "aliases": [],
             "domain": "Order", "range": "SchedTask", "sources": [f"{qids[0]}_a"],
             "question_ids": qids, "description": "订单关联任务"},
        ],
        "data_properties": [
            {"local_name": "orderNo", "label": "订单编号", "aliases": ["单号"],
             "domain": "Order", "range": "xsd:string", "sources": [f"{qids[0]}_a"],
             "question_ids": qids, "description": "订单编号"},
        ],
        "merges": [], "pruned": [], "named_mentions": [],
    }


def _derive(raw, questions, terms=None, decisions=None):
    atoms = _atoms_for(questions)
    return axioms.derive_axioms(raw, terms if terms is not None else _terms([q["id"] for q in questions]),
                                atoms, questions, decisions or [])


# ─── 调用层：外壳校验、缓存与重试 ─────────────────────────────────────────────

@pytest.mark.parametrize("bad", [
    [], "text", None, {},
    {"axioms": "x"}, {"axioms": ["x"]},
    {"unknown": [{"sources": "CQ1_a"}]},
    {"clarifications": [{"aliases": [1]}]},
    {"axioms": [{"merged": "x"}]},
])
def test_validate_response_rejects_malformed_axiom_reply(bad):
    with pytest.raises(StageError) as info:
        validate_response("AxiomGeneration", bad)
    assert info.value.code == "invalid_response"


@pytest.mark.parametrize("good", [
    {"axioms": []},
    {"clarifications": []},
    {"axioms": [{"sources": ["CQ1_a"], "aliases": [], "merged": ["x"]}]},
    {"axioms": [], "extra": "ignored"},
])
def test_validate_response_accepts_axiom_reply_shapes(good):
    validate_response("AxiomGeneration", good)


def test_agent_json_reuses_cached_response_without_model_call(tmp_path):
    ws = Workspace("cached", tmp_path)
    ws.write_json("responses/axioms.generate.json", {"axioms": []})
    ctx = RunContext({}, ws)
    ctx.client.chat_json = AsyncMock()
    result = asyncio.run(ctx.agent_json("axioms", "AxiomGeneration", "", "", key="axioms.generate"))
    assert result == {"axioms": []}
    ctx.client.chat_json.assert_not_called()


def test_agent_json_retries_invalid_json_then_succeeds(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LLM_ATTEMPTS", 2)
    ws = Workspace("retry", tmp_path)
    ctx = RunContext({}, ws)
    ctx.client.chat_json = AsyncMock(side_effect=[
        ModelError("invalid_json", "不是 JSON"), {"axioms": []}])
    result = asyncio.run(ctx.agent_json("axioms", "AxiomGeneration", "", "", key="axioms.generate"))
    assert result == {"axioms": []}
    assert ctx.client.chat_json.await_count == 2
    assert ctx.stats["llm_calls"] == 2
    assert ctx.stage_records["axioms"]["retries"] == 1
    assert ws.exists("responses/axioms.generate.json")


def test_agent_json_exhausts_retries_and_does_not_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LLM_ATTEMPTS", 2)
    ws = Workspace("retry-fail", tmp_path)
    ctx = RunContext({}, ws)
    ctx.client.chat_json = AsyncMock(side_effect=[
        ModelError("invalid_json", "不是 JSON"), ModelError("upstream_error", "HTTP 500")])
    with pytest.raises(StageError) as info:
        asyncio.run(ctx.agent_json("axioms", "AxiomGeneration", "", "", key="axioms.generate"))
    assert info.value.code == "upstream_error"
    assert ctx.client.chat_json.await_count == 2
    assert not ws.exists("responses/axioms.generate.json")


def test_agent_json_truncated_and_invalid_shape_do_not_retry(tmp_path):
    ws = Workspace("no-retry", tmp_path)
    ctx = RunContext({}, ws)
    ctx.client.chat_json = AsyncMock(side_effect=ModelError("output_truncated", "超预算"))
    with pytest.raises(StageError) as info:
        asyncio.run(ctx.agent_json("axioms", "AxiomGeneration", "", "", key="axioms.generate"))
    assert info.value.code == "output_truncated"
    assert ctx.client.chat_json.await_count == 1

    ws2 = Workspace("bad-shape", tmp_path)
    ctx2 = RunContext({}, ws2)
    ctx2.client.chat_json = AsyncMock(return_value={"foo": 1})
    with pytest.raises(StageError) as info2:
        asyncio.run(ctx2.agent_json("axioms", "AxiomGeneration", "", "", key="axioms.generate"))
    assert info2.value.code == "invalid_response"
    assert ctx2.client.chat_json.await_count == 1
    assert not ws2.exists("responses/axioms.generate.json")


# ─── 业务层：基础公理类型（继承、数据属性）────────────────────────────────────

def test_derive_axioms_subclass_and_data_property_validation():
    q = _question("CQ1", "订单必须产生排产任务")
    raw = {"axioms": [
        "not-an-object",
        {"kind": "subclass", "subject": "Order", "object": "Device", "sources": ["CQ1_a"]},
        {"kind": "subclass", "subject": "Order", "object": "Device", "sources": ["CQ1_a"]},
        {"kind": "subclass", "subject": "Order", "object": "Order", "sources": ["CQ1_a"]},
        {"kind": "subclass", "subject": "Order", "object": "Ghost", "sources": ["CQ1_a"]},
        {"kind": "subclass", "subject": "Ghost", "object": "Order", "sources": ["CQ1_a"]},
        {"kind": "data_property", "subject": "Order", "predicate": "orderNo", "sources": ["CQ1_a"]},
        {"kind": "data_property", "subject": "Order", "predicate": "订单编号", "sources": ["CQ1_a"]},
        {"kind": "data_property", "subject": "SchedTask", "predicate": "orderNo", "sources": ["CQ1_a"]},
        {"kind": "data_property", "subject": "Order", "predicate": "missing", "sources": ["CQ1_a"]},
        {"kind": "data_property", "subject": "Ghost", "predicate": "orderNo", "sources": ["CQ1_a"]},
    ]}
    derived = _derive(raw, [q])
    subclasses = [a for a in derived["axioms"] if a["kind"] == "subclass"]
    data_props = [a for a in derived["axioms"] if a["kind"] == "data_property"]
    assert len(subclasses) == 1
    assert (subclasses[0]["subject"], subclasses[0]["object"]) == ("Order", "Device")
    assert subclasses[0]["origin"] == "ai_inferred" and not subclasses[0]["locked"]
    assert len(data_props) == 1
    assert data_props[0]["predicate"] == "orderNo"
    assert data_props[0]["object"] == "xsd:string" and data_props[0]["object_label"] == "string"


# ─── 业务层：子属性、反向、特征 ───────────────────────────────────────────────

def test_derive_axioms_subproperty_inverse_characteristic_validation():
    q = _question("CQ1", "订单必须产生排产任务")
    terms = _terms(["CQ1"])
    terms["object_properties"] += [
        {"local_name": "hasOutput", "label": "有产出", "aliases": [], "domain": "Order",
         "range": "SchedTask", "sources": ["CQ1_a"], "question_ids": ["CQ1"], "description": ""},
        {"local_name": "producedBy", "label": "由…产生", "aliases": [], "domain": "SchedTask",
         "range": "Order", "sources": ["CQ1_a"], "question_ids": ["CQ1"], "description": ""},
    ]
    raw = {"axioms": [
        {"kind": "subproperty", "subject": "produces", "object": "hasOutput", "sources": ["CQ1_a"]},
        {"kind": "subproperty", "subject": "produces", "object": "relates", "sources": ["CQ1_a"]},
        # 通用属性不在术语表 → 丢弃（公理阶段不再自动新建属性）
        {"kind": "subproperty", "subject": "produces", "object": "newGeneral", "sources": ["CQ1_a"]},
        {"kind": "subproperty", "subject": "Ghost", "object": "hasOutput", "sources": ["CQ1_a"]},
        {"kind": "subproperty", "subject": "produces", "object": "produces", "sources": ["CQ1_a"]},
        {"kind": "subproperty", "subject": "produces", "object": "Order", "sources": ["CQ1_a"]},
        {"kind": "inverse", "subject": "produces", "object": "producedBy", "sources": ["CQ1_a"]},
        # 反向属性不在术语表 → 丢弃
        {"kind": "inverse", "subject": "produces", "object": "newInverse", "sources": ["CQ1_a"]},
        {"kind": "inverse", "subject": "Ghost", "object": "producedBy", "sources": ["CQ1_a"]},
        {"kind": "inverse", "subject": "produces", "object": "produces", "sources": ["CQ1_a"]},
        {"kind": "inverse", "subject": "produces", "object": "Order", "sources": ["CQ1_a"]},
        {"kind": "characteristic", "subject": "produces", "object": "transitive", "sources": ["CQ1_a"]},
        {"kind": "characteristic", "subject": "orderNo", "object": "FunctionalProperty", "sources": ["CQ1_a"]},
        {"kind": "characteristic", "subject": "orderNo", "object": "TransitiveProperty", "sources": ["CQ1_a"]},
        {"kind": "characteristic", "subject": "produces", "object": "BogusProperty", "sources": ["CQ1_a"]},
        {"kind": "characteristic", "subject": "missing", "object": "FunctionalProperty", "sources": ["CQ1_a"]},
    ]}
    derived = _derive(raw, [q], terms=terms)
    kinds = [a["kind"] for a in derived["axioms"]]
    assert kinds.count("subproperty") == 2
    assert kinds.count("inverse") == 1
    assert kinds.count("characteristic") == 2
    subs = {(a["subject"], a["object"]) for a in derived["axioms"] if a["kind"] == "subproperty"}
    assert subs == {("produces", "hasOutput"), ("produces", "relates")}
    inv = next(a for a in derived["axioms"] if a["kind"] == "inverse")
    assert (inv["subject"], inv["object"]) == ("produces", "producedBy")
    chars = {(a["subject"], a["object"]) for a in derived["axioms"] if a["kind"] == "characteristic"}
    assert chars == {("produces", "TransitiveProperty"), ("orderNo", "FunctionalProperty")}
    assert "extra_properties" not in derived
    assert "candidates" not in derived


def test_characteristic_rejects_invalid_for_object_property(monkeypatch):
    q = _question("CQ1", "订单必须产生排产任务")
    monkeypatch.setattr(axioms, "normalize_characteristic", lambda value: "BogusProperty")
    raw = {"axioms": [
        {"kind": "characteristic", "subject": "produces", "object": "BogusProperty", "sources": ["CQ1_a"]},
    ]}
    derived = _derive(raw, [q])
    assert not derived["axioms"]


# ─── 业务层：限制公理（五种算子、证据、丢弃、兜底题号、合并）────────────────

def test_restriction_evidence_helper_branches():
    assert axioms._restriction_evidence([], "some", None, "订单", "产生", "排产任务") is False
    assert axioms._restriction_evidence(["；"], "min", 1, "订单", "产生", "排产任务") is False
    assert axioms._restriction_evidence(["订单"], "min", None, "订单", "产生", "排产任务") is False
    assert axioms._restriction_evidence(["订单产生排产任务"], "bogus", None, "订单", "产生", "排产任务") is False
    assert axioms._restriction_evidence(["订单产生排产任务"], "bogus", 1, "订单", "产生", "排产任务") is False
    assert axioms._restriction_evidence(["订单存在排产任务"], "some", None, "订单", "产生", "排产任务")
    assert axioms._restriction_evidence(["订单至少产生两个排产任务"], "min", 2, "订单", "产生", "排产任务")
    assert axioms._restriction_evidence(["订单不少于 2 个排产任务"], "min", 2, "订单", "产生", "排产任务")
    assert axioms._restriction_evidence(["订单最多产生两个排产任务"], "max", 2, "订单", "产生", "排产任务")
    assert axioms._restriction_evidence(["订单不超过两个排产任务"], "max", 2, "订单", "产生", "排产任务")
    assert axioms._restriction_evidence(["订单恰好产生两个排产任务"], "exactly", 2, "订单", "产生", "排产任务")
    assert axioms._restriction_evidence(["订单有且仅有一个排产任务"], "exactly", 1, "订单", "产生", "排产任务")


def test_restriction_validation_all_operators_rejections_and_dedupe():
    questions = [
        _question("CQ1", "订单必须至少产生一个排产任务"),
        _question("CQ2", "订单只能产生排产任务"),
        _question("CQ3", "订单至少产生两个排产任务"),
        _question("CQ4", "订单最多产生两个排产任务"),
        _question("CQ5", "订单恰好产生两个排产任务"),
        _question("CQ6", "订单最多只能产生一个排产任务"),
        _question("CQ7", "订单有且仅有一个排产任务"),
        _question("CQ8", "订单产生排产任务"),
        _question("CQ9", "订单必须有订单编号"),
    ]
    rows = [
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "some", "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "only", "sources": ["CQ2_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "min", "value": 2, "sources": ["CQ3_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "max", "value": 2, "sources": ["CQ4_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "exactly", "value": 2, "sources": ["CQ5_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "max", "value": 1, "sources": ["CQ6_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "exactly", "value": 1, "sources": ["CQ7_a"]},
        # 同一条限制重复出现：合并来源
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "some", "sources": ["CQ1_a"]},
        # 无证据 → 四种算子分别生成待确认规则（覆盖问句分支）
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "some", "sources": ["CQ8_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "only", "sources": ["CQ8_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "min", "value": 2, "sources": ["CQ8_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "max", "value": 2, "sources": ["CQ8_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "exactly", "value": 2, "sources": ["CQ8_a"]},
        # 数据属性显式 object 与 range 一致
        {"kind": "restriction", "subject": "Order", "predicate": "orderNo", "object": "xsd:string",
         "operator": "min", "value": 1, "sources": ["CQ9_a"]},
        # 以下全部丢弃
        {"kind": "restriction", "subject": "Ghost", "predicate": "produces", "object": "SchedTask",
         "operator": "some", "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "bogus", "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "missing", "object": "SchedTask",
         "operator": "some", "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "SchedTask", "predicate": "produces", "object": "SchedTask",
         "operator": "some", "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "Device",
         "operator": "some", "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "orderNo", "object": "xsd:integer",
         "operator": "min", "value": 1, "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "min", "value": -1, "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "max", "value": "两个半", "sources": ["CQ1_a"]},
    ]
    derived = _derive({"axioms": rows}, questions)
    restrictions = [a for a in derived["axioms"] if a["kind"] == "restriction"]
    explicit = [a for a in restrictions if a["origin"] == "user_question"]
    # 同一 (Order, produces) 上的显式限制全部保留，不做冲突检测/隔离
    assert len(explicit) == 8
    assert {(a["operator"], a["value"]) for a in explicit if a["predicate"] == "produces"} == {
        ("some", None), ("only", None), ("min", 2), ("max", 2),
        ("exactly", 2), ("max", 1), ("exactly", 1)}
    data_restriction = next(a for a in explicit if a["predicate"] == "orderNo")
    assert data_restriction["property_kind"] == "data_property"
    assert data_restriction["object"] == "xsd:string"
    assert data_restriction["operator"] == "min" and data_restriction["value"] == 1
    assert data_restriction["locked"]
    assert "conflicts" not in derived
    assert not any(r.get("conflict_reason") for r in derived["rules"])
    # CQ8 的五种算子全部转待确认
    pending = [r for r in derived["rules"]
               if (r.get("proposal") or {}).get("kind") == "restriction" and r["question_id"] == "CQ8"]
    assert {r["operator"] for r in pending} == {"some", "only", "min", "max", "exactly"}
    assert all(r["status"] == "pending" for r in pending)

    # 单个限制独立校验：各算子与值都能正确落为显式限制
    cases = [
        (rows[0], "some", None), (rows[1], "only", None), (rows[2], "min", 2),
        (rows[3], "max", 2), (rows[4], "exactly", 2), (rows[5], "max", 1),
        (rows[6], "exactly", 1), (rows[13], "min", 1),
    ]
    for row, operator, value in cases:
        single = _derive({"axioms": [row]}, questions)
        restriction, = [a for a in single["axioms"] if a["kind"] == "restriction"]
        assert restriction["origin"] == "user_question" and restriction["locked"]
        assert (restriction["operator"], restriction["value"]) == (operator, value)
    # 合并重复来源
    some = next(a for a in _derive({"axioms": [rows[0], rows[7]]}, questions)["axioms"]
                if a["kind"] == "restriction")
    assert some["sources"] == ["CQ1_a"]


def test_restriction_source_fallback_and_duplicate_merge():
    q1 = _question("CQ1", "订单只能产生排产任务")
    q2 = _question("CQ2", "订单只能产生排产任务")
    terms = _terms(["CQ1"])
    # 无 sources 时用属性唯一归属题兜底
    raw = {"axioms": [{"kind": "restriction", "subject": "Order", "predicate": "produces",
                       "object": "SchedTask", "operator": "only"}]}
    derived = _derive(raw, [q1], terms=terms)
    assert derived["axioms"][0]["question_ids"] == ["CQ1"]
    # 属性归属多道题且无 sources → 丢弃
    ambiguous = _terms(["CQ1", "CQ2"])
    derived = _derive(raw, [q1, q2], terms=ambiguous)
    assert not derived["axioms"]
    # 同一显式限制出现两次 → 合并来源
    raw = {"axioms": [
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "only", "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "only", "sources": ["CQ2_a"]},
    ]}
    derived = _derive(raw, [q1, q2])
    restrictions = [a for a in derived["axioms"] if a["kind"] == "restriction"]
    assert len(restrictions) == 1
    assert restrictions[0]["sources"] == ["CQ1_a", "CQ2_a"]


# ─── 业务层：对象属性（证据、上限、丢弃、兜底题号、单句多关系）──────────────

def test_object_property_validation_evidence_and_upper_detection():
    # 必填、重复来源去重、丢弃分支
    q1 = _question("CQ1", "订单必须产生排产任务")
    raw = {"axioms": [
        {"kind": "object_property", "subject": "订单", "predicate": "产生", "object": "排产任务",
         "sources": ["CQ1_a", "CQ1_a"]},
        # 丢弃：未知 kind、解析失败、domain/range 不一致
        {"kind": "causal", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "Ghost", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "missing", "object": "SchedTask",
         "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "Ghost",
         "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "Device",
         "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "SchedTask", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
    ]}
    derived = _derive(raw, [q1])
    rels = [a for a in derived["axioms"] if a["kind"] == "object_property"]
    assert len(rels) == 1
    required = rels[0]
    assert (required["subject"], required["predicate"], required["object"]) == (
        "Order", "produces", "SchedTask")
    assert required["question_ids"] == ["CQ1"]
    assert required["sources"] == ["CQ1_a", "CQ1_a"]
    assert required["cardinality"] == "required" and required["origin"] == "user_question"
    assert required["locked"] is True

    # 别名解析（采购单→Order，生产→produces，排产任务→SchedTask）
    q2 = _question("CQ2", "采购单生产排产任务")
    raw_alias = {"axioms": [
        {"kind": "object_property", "subject": "采购单", "predicate": "生产", "object": "排产任务",
         "sources": ["CQ2_a"]}]}
    alias = _derive(raw_alias, [q2])["axioms"][0]
    assert (alias["subject"], alias["predicate"], alias["object"]) == ("Order", "produces", "SchedTask")
    assert alias["cardinality"] == "optional"

    # 上限识别：最多只能一个 → max_cardinality=1
    q_cap = _question("CQ1", "订单最多只能产生一个排产任务")
    raw_cap = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]}]}
    cap = _derive(raw_cap, [q_cap])["axioms"][0]
    assert cap["cardinality"] == "optional"
    assert cap.get("max_cardinality") == 1 and cap.get("upper_origin") == "user_question"
    assert cap["locked"] is True

    # 疑问句“一个还是多个”不触发上限，且疑问分句被过滤
    q_upper = _question("CQ1", "订单产生一个排产任务还是多个排产任务？")
    raw_upper = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]}]}
    upper = _derive(raw_upper, [q_upper])["axioms"][0]
    assert upper["cardinality"] == "optional" and "max_cardinality" not in upper

    # 单句多关系且含“并且”：两个关系都不算强制
    q_multi = _question("CQ1", "订单必须产生排产任务并且可以使用设备")
    raw_multi = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "uses", "object": "Device",
         "sources": ["CQ1_a"]}]}
    multi = _derive(raw_multi, [q_multi])
    multi_rels = {a["predicate"]: a for a in multi["axioms"] if a["kind"] == "object_property"}
    assert set(multi_rels) == {"produces", "uses"}
    assert all(a["cardinality"] == "optional" for a in multi_rels.values())

    # 疑问句被过滤，不误判为强制
    q_ask = _question("CQ1", "订单是否必须产生排产任务？")
    raw_ask = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]}]}
    ask = _derive(raw_ask, [q_ask])["axioms"][0]
    assert ask["cardinality"] == "optional"
    assert any(r["question_id"] == "CQ1" and r.get("answer_type") == "minimum"
               for r in _derive(raw_ask, [q_ask])["rules"])


def test_object_property_source_fallback_and_ambiguous_owner():
    q1 = _question("CQ1", "订单必须产生排产任务")
    q2 = _question("CQ2", "订单可以产生排产任务")
    row = {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask"}
    # 无 sources：属性唯一归属题兜底
    derived = _derive({"axioms": [row]}, [q1], terms=_terms(["CQ1"]))
    assert derived["axioms"][0]["question_ids"] == ["CQ1"]
    # 无 sources：属性归属多题 → 丢弃
    derived = _derive({"axioms": [row]}, [q1, q2], terms=_terms(["CQ1", "CQ2"]))
    assert not derived["axioms"]


def test_mandatory_constraints_includes_upper_and_plain_relation():
    q = _question("CQ1", "订单最多只能产生一个排产任务")
    raw = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "uses", "object": "Device",
         "sources": ["CQ1_a"]},
    ]}
    derived = _derive(raw, [q])
    from app import answer as answer_mod
    answer = answer_mod.normalize_answer(None, _terms(["CQ1"]), derived, [q])
    locked = axioms.mandatory_constraints(answer, derived["rules"])
    assert ("upper", "Order", "produces", "SchedTask", 1) in locked
    assert not any(item[0] == "Order" and item[1] == "uses" for item in locked)
    assert axioms.constraints_preserved(locked, answer, derived["rules"])


# ─── 业务层：候选忽略、澄清、冲突、兜底 ──────────────────────────────────────

def test_candidates_field_is_ignored():
    q1 = _question("CQ1", "订单产生排产任务")
    raw = {"candidates": [
        "not-an-object",
        {"subject": "Order", "predicate": "produces", "object": "SchedTask", "sources": ["CQ1_a"]},
        {"subject": "Ghost", "predicate": "produces", "object": "SchedTask", "sources": ["CQ1_a"]},
    ]}
    derived = _derive(raw, [q1])
    assert "candidates" not in derived
    assert not derived["axioms"]
    assert "conflicts" not in derived


def test_clarifications_validation_and_proposal_fallback():
    q1 = _question("CQ1", "订单产生排产任务")
    q2 = _question("CQ2", "订单使用设备")
    questions = [q1, q2]
    terms = _terms(["CQ1", "CQ2"])
    raw = {"clarifications": [
        "not-an-object",
        {"question": "", "sources": ["CQ1_a"]},
        {"question": "无来源的澄清", "sources": ["ghost"]},
        {"question": "订单产生排产任务吗？", "sources": ["CQ1_a"],
         "proposal": {"subject": "Order", "predicate": "produces", "object": "SchedTask"}},
        {"question": "无法对齐的提议", "sources": ["CQ1_a"],
         "proposal": {"subject": "Ghost", "predicate": "produces", "object": "SchedTask"}},
    ]}
    derived = _derive(raw, questions, terms=terms)
    clar = [r for r in derived["rules"] if r["kind"] == "clarification"]
    assert {r["question"] for r in clar} == {"订单产生排产任务吗？", "无法对齐的提议"}
    aligned = next(r for r in clar if r["question"] == "订单产生排产任务吗？")
    assert aligned["proposal"]["kind"] == "object_property"
    unaligned = next(r for r in clar if r["question"] == "无法对齐的提议")
    assert unaligned["proposal"] is None
    assert "candidates" not in derived


def test_duplicate_clarification_and_duplicate_relation_dedupe():
    q = _question("CQ1", "订单产生排产任务")
    raw = {"clarifications": [
        {"question": "重复问题", "sources": ["CQ1_a"]},
        {"question": "重复问题", "sources": ["CQ1_a"]},
    ]}
    derived = _derive(raw, [q])
    assert len([r for r in derived["rules"] if r["question"] == "重复问题"]) == 1
    # 两条完全相同的公理合并为一条，不做冲突检测
    raw2 = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
    ]}
    derived2 = _derive(raw2, [q])
    assert len(derived2["axioms"]) == 1
    assert derived2["axioms"][0]["cardinality"] == "optional"
    assert "conflicts" not in derived2


def test_same_triple_explicit_axioms_merge_without_isolation():
    q1 = _question("CQ1", "每张订单必须产生至少一个排产任务")
    q2 = _question("CQ2", "订单禁止产生排产任务")
    q3 = _question("CQ3", "订单可以产生排产任务")
    questions = [q1, q2, q3]
    raw = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ2_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ3_a"]},
    ]}
    derived = _derive(raw, questions)
    assert not derived["discarded"]
    assert "conflicts" not in derived
    merged, = derived["axioms"]
    assert merged["kind"] == "object_property" and merged["cardinality"] == "required"
    assert set(merged["question_ids"]) == {"CQ1", "CQ2", "CQ3"}
    assert set(merged["sources"]) == {"CQ1_a", "CQ2_a", "CQ3_a"}
    assert not any(r.get("conflict_reason") for r in derived["rules"])
    assert not any(r.get("kind") == "cardinality" for r in derived["rules"])


def test_fallback_clarification_only_for_questions_without_anything():
    q1 = _question("CQ1", "订单必须产生排产任务")
    q2 = _question("CQ2", "今天天气怎么样？")
    raw = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
    ]}
    terms = _terms(["CQ1"])
    derived = _derive(raw, [q1, q2], terms=terms)
    fallback = [r for r in derived["rules"]
                if r.get("rationale") == "未提取到有效领域内容"]
    assert [r["question_id"] for r in fallback] == ["CQ2"]
    assert "补充" in fallback[0]["question"]


# ─── 用户决定：reviews 校验与分支 ────────────────────────────────────────────

def test_restriction_matches_validation_branches():
    terms = _terms(["CQ1"])
    base = {"kind": "restriction", "subject": "Order", "predicate": "produces",
            "object": "SchedTask", "property_kind": "object_property",
            "operator": "some", "value": None}
    assert reviews._restriction_matches(None, terms) is None
    assert reviews._restriction_matches({}, terms) is None
    assert reviews._restriction_matches({**base, "subject": "Ghost"}, terms) is None
    assert reviews._restriction_matches({**base, "predicate": "missing"}, terms) is None
    assert reviews._restriction_matches({**base, "subject": "SchedTask"}, terms) is None
    assert reviews._restriction_matches({**base, "property_kind": "data_property"}, terms) is None
    assert reviews._restriction_matches({**base, "operator": "bogus"}, terms) is None
    for bad_value in ("1", True, -1, 1.5):
        assert reviews._restriction_matches(
            {**base, "operator": "min", "value": bad_value}, terms) is None
    assert reviews._restriction_matches({**base, "object": "Device"}, terms) is None
    assert reviews._restriction_matches(
        {"kind": "restriction", "subject": "Order", "predicate": "orderNo",
         "object": "xsd:integer", "property_kind": "data_property",
         "operator": "min", "value": 1}, terms) is None
    ok_obj = reviews._restriction_matches(base, terms)
    assert ok_obj["kind"] == "restriction" and ok_obj["property_kind"] == "object_property"
    assert ok_obj["object"] == "SchedTask" and ok_obj["value"] is None
    ok_data = reviews._restriction_matches(
        {"kind": "restriction", "subject": "Order", "predicate": "orderNo",
         "object": "xsd:string", "property_kind": "data_property",
         "operator": "max", "value": 1}, terms)
    assert ok_data["property_kind"] == "data_property"
    assert ok_data["object"] == "xsd:string" and ok_data["value"] == 1


def test_apply_reviews_saved_review_rule_add_and_update():
    q = _question("CQ1", "订单可以产生排产任务")
    target = {"subject": "Order", "predicate": "produces", "object": "SchedTask",
              "subject_label": "订单", "predicate_label": "产生", "object_label": "排产任务"}
    saved = {
        "rule_id": "clar-saved", "question_id": "CQ1",
        "question_fingerprint": q["fingerprint"], "question_text": q["text"],
        "question": "确认订单产生排产任务？", "kind": "clarification", "status": "pending",
        "decision": None, "supplement": "", "proposal": target, "target": target,
        "sources": ["CQ1_a"], "answer_type": "relation", "priority": "recommended",
        "choices": ["confirm", "deny", "uncertain"],
        "choice_labels": {"confirm": "采纳该关系", "deny": "不采纳该关系", "uncertain": "暂不确定"},
    }
    decision = [{"rule_id": "clar-saved", "question_id": "CQ1",
                 "question_fingerprint": q["fingerprint"], "choice": "confirm",
                 "review_rule": saved}]
    derived = _derive({"axioms": [], "candidates": [], "clarifications": []}, [q], decisions=decision)
    added = [a for a in derived["axioms"] if a.get("axiom_id") == "review-clar-saved"]
    assert len(added) == 1
    assert added[0]["origin"] == "user_confirmed" and added[0]["locked"] is True
    rule = next(r for r in derived["rules"] if r["rule_id"] == "clar-saved")
    assert rule["status"] == "decided" and rule["decision"] == "confirm"

    # 当前规则集已有同 rule_id：沿用保存的 target/选项定义
    raw = {"clarifications": [
        {"question": "确认订单产生排产任务？", "sources": ["CQ1_a"], "proposal": target}]}
    base = _derive(raw, [q])
    base_rule = next(r for r in base["rules"] if r["question"] == "确认订单产生排产任务？")
    saved2 = {**base_rule, "target": target, "proposal": target, "answer_type": "relation",
              "priority": "recommended", "choices": ["confirm", "deny", "uncertain"],
              "choice_labels": {"confirm": "采纳该关系", "deny": "不采纳该关系", "uncertain": "暂不确定"}}
    decision2 = [{"rule_id": base_rule["rule_id"], "question_id": "CQ1",
                  "question_fingerprint": q["fingerprint"], "choice": "confirm",
                  "review_rule": saved2}]
    revised = _derive(raw, [q], decisions=decision2)
    updated = next(r for r in revised["rules"] if r["rule_id"] == base_rule["rule_id"])
    assert updated["status"] == "decided" and updated["target"]["predicate"] == "produces"
    assert revised["axioms"] and revised["axioms"][0]["origin"] == "user_confirmed"

    # 保存的 review_rule 没有 target → 不覆盖当前规则定义，但决定仍按当前规则生效
    no_target = {k: v for k, v in saved2.items() if k != "target"}
    decision3 = [{"rule_id": base_rule["rule_id"], "question_id": "CQ1",
                  "question_fingerprint": q["fingerprint"], "choice": "confirm",
                  "review_rule": no_target}]
    revised3 = _derive(raw, [q], decisions=decision3)
    assert revised3["axioms"] and revised3["axioms"][0]["origin"] == "user_confirmed"
    assert next(r for r in revised3["rules"]
                if r["rule_id"] == base_rule["rule_id"])["status"] == "decided"

    # review_rule 的 rule_id 与决定不一致 → 不新增也不套用
    stale = [{"rule_id": "unknown-rule", "question_id": "CQ1",
              "question_fingerprint": q["fingerprint"], "choice": "confirm",
              "review_rule": {**saved2, "rule_id": "other"}}]
    kept = _derive(raw, [q], decisions=stale)
    assert not kept["axioms"]
    assert next(r for r in kept["rules"] if r["rule_id"] == base_rule["rule_id"])["status"] == "pending"


def test_apply_reviews_explicit_question_rules_and_skips():
    # 原题是显式最低数量/上限疑问，但没有对应规则 → 自动补一条澄清规则
    q_min = _question("CQ1", "订单是否必须产生排产任务？")
    derived = _derive({"axioms": [], "candidates": [], "clarifications": []}, [q_min])
    explicit_min = [r for r in derived["rules"] if r["question"] == q_min["text"]]
    assert len(explicit_min) == 1 and explicit_min[0]["answer_type"] == "minimum"
    q_upper = _question("CQ1", "订单产生一个排产任务还是多个排产任务？")
    derived = _derive({"axioms": [], "candidates": [], "clarifications": []}, [q_upper])
    explicit_upper = [r for r in derived["rules"] if r["question"] == q_upper["text"]]
    assert len(explicit_upper) == 1 and explicit_upper[0]["answer_type"] == "upper"

    # 已被原文明确强制的 minimum 规则不再展示
    q_req = _question("CQ1", "订单必须产生排产任务")
    raw_req = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["CQ1_a"]}],
        "clarifications": [
            {"question": "订单是否必须产生排产任务？", "sources": ["CQ1_a"]}]}
    derived = _derive(raw_req, [q_req])
    assert derived["axioms"][0]["cardinality"] == "required"
    assert not any(r["question"] == "订单是否必须产生排产任务？" for r in derived["rules"])

    # 已被原文明确给出上限的 upper 规则不再展示
    q_cap = _question("CQ1", "订单最多只能产生一个排产任务")
    raw_cap = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["CQ1_a"]}],
        "clarifications": [
            {"question": "订单产生一个排产任务还是多个排产任务？", "sources": ["CQ1_a"]}]}
    derived = _derive(raw_cap, [q_cap])
    assert derived["axioms"][0]["max_cardinality"] == 1
    assert not any(r["question"] == "订单产生一个排产任务还是多个排产任务？" for r in derived["rules"])

    # 关系规则已有对应公理但用户尚未选择 → 不进入待确认列表
    q_rel = _question("CQ1", "订单产生排产任务")
    raw_rel = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["CQ1_a"]}],
        "clarifications": [
            {"question": "订单产生排产任务吗？", "sources": ["CQ1_a"],
             "proposal": {"subject": "Order", "predicate": "produces", "object": "SchedTask"}}]}
    derived = _derive(raw_rel, [q_rel])
    assert not any(r["question"] == "订单产生排产任务吗？" for r in derived["rules"])


def test_apply_reviews_open_explain_validation_and_forbidden_target():
    # explain 无补充 → 不应用决定
    q = _question("CQ1", "如何退货？")
    raw = {"clarifications": [{"question": "如何退货？", "sources": ["CQ1_a"]}]}
    base = _derive(raw, [q])
    rule = next(r for r in base["rules"] if r["question"] == "如何退货？")
    no_supplement = [{"rule_id": rule["rule_id"], "question_id": "CQ1",
                      "question_fingerprint": q["fingerprint"], "choice": "explain", "supplement": ""}]
    derived = _derive(raw, [q], decisions=no_supplement)
    assert next(r for r in derived["rules"] if r["rule_id"] == rule["rule_id"])["status"] == "pending"

    # explain 有补充且术语表非空 → 按业务说明重新提取
    with_supplement = [{**no_supplement[0], "supplement": "按订单状态判断"}]
    derived = _derive(raw, [q], decisions=with_supplement)
    decided = next(r for r in derived["rules"] if r["rule_id"] == rule["rule_id"])
    assert decided["status"] == "decided"
    assert any("已按业务说明重新提取" in c for c in derived["changes"])

    # explain 有补充但没有任何术语/关系 → 仍无法确定
    empty_terms = {"classes": [], "object_properties": [], "data_properties": []}
    derived = _derive(raw, [q], terms=empty_terms, decisions=with_supplement)
    failed = next(r for r in derived["rules"] if r["rule_id"] == rule["rule_id"])
    assert failed["status"] == "pending"
    assert failed["binding_error"] == "补充后仍无法确定建模结果，请修改原题。"

    # 目标关系已被原文禁止 → 确认也不采纳
    q_forbid = _question("CQ1", "订单禁止产生排产任务")
    raw_forbid = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["CQ1_a"]}],
        "clarifications": [
            {"question": "订单产生排产任务吗？", "sources": ["CQ1_a"],
             "proposal": {"subject": "Order", "predicate": "produces", "object": "SchedTask"}}]}
    forbid_rid = contract.stable_rule_id(
        "clarification", "CQ1", q_forbid["fingerprint"], contract.normalize_text("订单产生排产任务吗？"))
    confirm = [{"rule_id": forbid_rid, "question_id": "CQ1",
                "question_fingerprint": q_forbid["fingerprint"], "choice": "confirm"}]
    derived_forbid = _derive(raw_forbid, [q_forbid], decisions=confirm)
    blocked = next(r for r in derived_forbid["rules"] if r["rule_id"] == forbid_rid)
    assert blocked["status"] == "pending"
    assert blocked["binding_error"] == "未能唯一匹配有效关系，请核对原题或补充关系说明。"
    assert derived_forbid["axioms"][0]["cardinality"] == "forbidden"


def test_apply_reviews_restriction_confirm_edges():
    # 待确认限制被确认，但保存的 target 已非法 → binding_error
    q = _question("CQ1", "订单产生排产任务")
    raw = {"axioms": [
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "min", "value": 1, "sources": ["CQ1_a"]}]}
    base = _derive(raw, [q])
    rule = next(r for r in base["rules"] if (r.get("proposal") or {}).get("kind") == "restriction")
    invalid_target = {**rule["proposal"], "value": True}
    decision = [{"rule_id": rule["rule_id"], "question_id": "CQ1",
                 "question_fingerprint": q["fingerprint"], "choice": "confirm",
                 "review_rule": {**rule, "target": invalid_target,
                                 "proposal": rule["proposal"],
                                 "answer_type": "restriction", "priority": "required",
                                 "choices": rule["choices"], "choice_labels": rule["choice_labels"]}}]
    derived = _derive(raw, [q], decisions=decision)
    failed = next(r for r in derived["rules"] if r["rule_id"] == rule["rule_id"])
    assert failed["status"] == "pending"
    assert failed["binding_error"] == "未能唯一匹配有效属性，请核对原题或补充关系说明。"

    # 已有同一显式限制公理 → 确认后复用并锁定，不新增重复公理
    q1 = _question("CQ1", "订单最多只能产生一个排产任务")
    q2 = _question("CQ2", "订单产生排产任务")
    raw2 = {"axioms": [
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "max", "value": 1, "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "max", "value": 1, "sources": ["CQ2_a"]},
    ]}
    base2 = _derive(raw2, [q1, q2])
    pending = next(r for r in base2["rules"]
                   if (r.get("proposal") or {}).get("kind") == "restriction" and r["question_id"] == "CQ2")
    decision2 = [{"rule_id": pending["rule_id"], "question_id": "CQ2",
                  "question_fingerprint": q2["fingerprint"], "choice": "confirm"}]
    derived2 = _derive(raw2, [q1, q2], decisions=decision2)
    restrictions = [a for a in derived2["axioms"] if a["kind"] == "restriction"]
    assert len(restrictions) == 1
    assert restrictions[0]["origin"] == "user_question" and restrictions[0]["locked"] is True
    decided = next(r for r in derived2["rules"] if r["rule_id"] == pending["rule_id"])
    assert decided["status"] == "decided"
    assert decided["axiom_id"] == restrictions[0]["axiom_id"]

    # 两条待确认规则指向同一限制：先创建 user_confirmed，后一条复用并保持锁定
    q3 = _question("CQ1", "订单产生排产任务")
    q4 = _question("CQ2", "订单可以产生排产任务")
    raw3 = {"axioms": [
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "min", "value": 1, "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "min", "value": 1, "sources": ["CQ2_a"]},
    ]}
    base3 = _derive(raw3, [q3, q4])
    pending3 = [r for r in base3["rules"] if (r.get("proposal") or {}).get("kind") == "restriction"]
    assert len(pending3) == 2
    decisions3 = [{"rule_id": r["rule_id"], "question_id": r["question_id"],
                   "question_fingerprint": r["question_fingerprint"], "choice": "confirm"}
                  for r in pending3]
    derived3 = _derive(raw3, [q3, q4], decisions=decisions3)
    restrictions3 = [a for a in derived3["axioms"] if a["kind"] == "restriction"]
    assert len(restrictions3) == 1
    assert restrictions3[0]["origin"] == "user_confirmed" and restrictions3[0]["locked"] is True
    assert all(r["status"] == "decided" for r in derived3["rules"]
               if r["rule_id"] in {p["rule_id"] for p in pending3})

    # 数据属性限制确认路径
    q5 = _question("CQ1", "订单可以有订单编号")
    raw5 = {"axioms": [
        {"kind": "restriction", "subject": "Order", "predicate": "orderNo",
         "operator": "max", "value": 1, "sources": ["CQ1_a"]}]}
    base5 = _derive(raw5, [q5])
    pending5 = next(r for r in base5["rules"] if (r.get("proposal") or {}).get("kind") == "restriction")
    derived5 = _derive(raw5, [q5], decisions=[
        {"rule_id": pending5["rule_id"], "question_id": "CQ1",
         "question_fingerprint": q5["fingerprint"], "choice": "confirm"}])
    added = [a for a in derived5["axioms"] if a["kind"] == "restriction"]
    assert len(added) == 1 and added[0]["property_kind"] == "data_property"
    assert added[0]["object"] == "xsd:string"


def test_apply_reviews_origin_upgrade_and_missing_relation():
    # 原题已强制的关系被确认时，不改写其 user_question 来源
    q = _question("CQ1", "订单必须产生排产任务")
    raw = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["CQ1_a"]}],
        "clarifications": [
            {"question": "订单产生排产任务吗？", "sources": ["CQ1_a"],
             "proposal": {"subject": "Order", "predicate": "produces", "object": "SchedTask"}}]}
    base = _derive(raw, [q])
    rid = contract.stable_rule_id(
        "clarification", "CQ1", q["fingerprint"], contract.normalize_text("订单产生排产任务吗？"))
    derived = _derive(raw, [q], decisions=[
        {"rule_id": rid, "question_id": "CQ1",
         "question_fingerprint": q["fingerprint"], "choice": "confirm"}])
    row = next(a for a in derived["axioms"] if a["kind"] == "object_property")
    assert row["origin"] == "user_question" and row["locked"] is True
    assert next(r for r in derived["rules"] if r["rule_id"] == rid)["status"] == "decided"

    # 关系已不存在时，数量规则给出重新核对提示
    questions = [_question("CQ1", "订单产生排产任务")]
    terms = _terms(["CQ1"])
    rule_row = {
        "rule_id": "card-1", "kind": "cardinality", "question_id": "CQ1",
        "question_fingerprint": questions[0]["fingerprint"], "question_text": questions[0]["text"],
        "question": "每个「订单」都必须至少关联一个「排产任务」吗？",
        "subject": "Order", "subject_label": "订单", "predicate": "produces",
        "predicate_label": "产生", "object": "SchedTask", "object_label": "排产任务",
        "default": "optional", "status": "pending", "decision": None, "supplement": "",
        "locked": False, "axiom_id": "ax-1",
    }
    changes = []
    result = reviews.apply_reviews(
        questions, terms, [rule_row], [], [
            {"rule_id": "card-1", "question_id": "CQ1",
             "question_fingerprint": questions[0]["fingerprint"], "choice": "required"}],
        changes)
    assert result[0]["status"] == "pending"
    assert result[0]["binding_error"] == "原关系已变化，请重新核对。"


def test_heuristic_evidence_is_conservative():
    # 疑问句不构成明确证据 → 限制公理转待确认
    q_ask = _question("CQ1", "订单是否必须至少产生一个排产任务？")
    raw_ask = {"axioms": [
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "min", "value": 1, "sources": ["CQ1_a"]},
    ]}
    derived = _derive(raw_ask, [q_ask])
    assert not [a for a in derived["axioms"] if a["kind"] == "restriction"]
    assert any((r.get("proposal") or {}).get("kind") == "restriction" for r in derived["rules"])
    # 多关系连接子句不作证据 → 关系与限制均不锁定
    q_multi = _question("CQ1", "订单必须至少产生一个排产任务并且排产任务必须关联设备")
    raw_multi = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "min", "value": 1, "sources": ["CQ1_a"]},
    ]}
    derived = _derive(raw_multi, [q_multi])
    rels = [a for a in derived["axioms"] if a["kind"] == "object_property"]
    assert rels and rels[0]["cardinality"] == "optional"
    assert not [a for a in derived["axioms"] if a["kind"] == "restriction"]
    # 别名同样作为证据：采购单→订单、生产→产生
    q_alias = _question("CQ1", "采购单必须生产排产任务")
    raw_alias = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
    ]}
    alias = _derive(raw_alias, [q_alias])["axioms"][0]
    assert alias["cardinality"] == "required" and alias["locked"] is True


def test_discarded_records_reason_codes():
    q1 = _question("CQ1", "订单必须产生排产任务")
    q2 = _question("CQ2", "订单使用设备")
    questions = [q1, q2]
    terms = _terms(["CQ1", "CQ2"])
    terms["object_properties"] += [
        {"local_name": "hasOutput", "label": "有产出", "aliases": [], "domain": "Order",
         "range": "SchedTask", "sources": ["CQ1_a"], "question_ids": ["CQ1"], "description": ""},
    ]
    raw = {"axioms": [
        "not-an-object",
        {"kind": "causal", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
        {"kind": "subclass", "subject": "Order", "object": "Ghost", "sources": ["CQ1_a"]},
        {"kind": "subclass", "subject": "Order", "object": "Order", "sources": ["CQ1_a"]},
        {"kind": "disjoint", "subject": "Order", "object": "Order", "sources": ["CQ1_a"]},
        {"kind": "data_property", "subject": "SchedTask", "predicate": "orderNo", "sources": ["CQ1_a"]},
        {"kind": "subproperty", "subject": "produces", "object": "newGeneral", "sources": ["CQ1_a"]},
        {"kind": "inverse", "subject": "produces", "object": "newInverse", "sources": ["CQ1_a"]},
        {"kind": "characteristic", "subject": "orderNo", "object": "TransitiveProperty",
         "sources": ["CQ1_a"]},
        {"kind": "characteristic", "subject": "Ghost", "object": "FunctionalProperty",
         "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "Device",
         "operator": "some", "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "min", "value": "两个半", "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "bogus", "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "Device",
         "sources": ["CQ1_a"]},
        # 无 sources 且属性归属多题 → 来源不明确
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask"},
        # 有效公理不应进入 discarded
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "sources": ["CQ1_a"]},
    ], "clarifications": [
        "not-an-object",
        {"question": "", "sources": ["CQ1_a"]},
        {"question": "无来源澄清", "sources": ["ghost"]},
        {"question": "无法对齐的提议", "sources": ["CQ1_a"],
         "proposal": {"subject": "Ghost", "predicate": "produces", "object": "SchedTask"}},
    ]}
    derived = _derive(raw, questions, terms=terms)
    reasons = [row["reason"] for row in derived["discarded"]]
    assert reasons.count("not_object") == 2
    assert reasons.count("unknown_kind") == 1
    assert reasons.count("unresolved_term") == 2
    assert reasons.count("self_reference") == 2
    assert reasons.count("domain_range_mismatch") == 2
    assert reasons.count("missing_property") == 2
    assert reasons.count("invalid_characteristic") == 1
    assert reasons.count("invalid_restriction") == 3
    assert reasons.count("unknown_source") == 1
    assert reasons.count("ambiguous_source") == 1
    assert reasons.count("empty_clarification") == 1
    assert reasons.count("unresolved_proposal") == 1
    # 有效公理与澄清仍保留
    assert [a["kind"] for a in derived["axioms"]] == ["object_property"]
    assert any(r["question"] == "无法对齐的提议" for r in derived["rules"])
    # 丢弃项包含原始条目与来源，便于排查
    sample = next(row for row in derived["discarded"] if row["reason"] == "missing_property")
    assert sample["kind"] == "subproperty" and sample["sources"] == ["CQ1_a"]
    assert sample["raw"]["object"] == "newGeneral"


# ─── 修复反馈：来源解析、可修复原因筛选与 unknown_source ─────────────────────

def test_agent_json_attempts_override_limits_transport_retries(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LLM_ATTEMPTS", 3)
    ws = Workspace("attempts-override", tmp_path)
    ctx = RunContext({}, ws)
    ctx.client.chat_json = AsyncMock(side_effect=ModelError("upstream_error", "HTTP 500"))
    with pytest.raises(StageError) as info:
        asyncio.run(ctx.agent_json("axioms", "AxiomGeneration", "", "",
                                   key="axioms.repair.1", attempts=1))
    assert info.value.code == "upstream_error"
    assert ctx.client.chat_json.await_count == 1
    assert not ws.exists("responses/axioms.repair.1.json")


def test_resolve_sources_accepts_atom_and_question_ids():
    questions = [_question("CQ1", "订单产生排产任务"), _question("CQ2", "订单使用设备")]
    atoms = _atoms_for(questions)
    qids, unknown = axioms.resolve_sources(
        ["CQ1_a", "CQ2", "CQ1_a", "ghost"], atoms, questions)
    assert qids == ["CQ1", "CQ2"]
    assert unknown == ["ghost"]
    assert axioms.resolve_sources([], atoms, questions) == ([], [])
    assert axioms.resolve_sources(["CQ9"], atoms, questions) == ([], ["CQ9"])


def test_unknown_source_drops_axiom_and_clarification():
    q = _question("CQ1", "订单必须产生排产任务")
    raw = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["ghost"]},
    ], "clarifications": [
        {"question": "需要确认吗？", "sources": ["CQ9"]},
    ]}
    derived = _derive(raw, [q])
    assert not derived["axioms"] and not derived["rules"]
    assert [row["reason"] for row in derived["discarded"]] == ["unknown_source", "unknown_source"]
    assert all("不在允许" in row["detail"] for row in derived["discarded"])


def test_repair_issues_selects_only_repairable_reasons():
    repairable = [
        "unresolved_term", "domain_range_mismatch", "missing_property",
        "unknown_kind", "invalid_characteristic", "invalid_restriction",
        "self_reference", "unknown_source",
    ]
    ignored = ["not_object", "empty_clarification", "ambiguous_source", "unresolved_proposal"]
    derived = {"discarded": [{"reason": reason} for reason in repairable + ignored]}
    assert [row["reason"] for row in axioms.repair_issues(derived)] == repairable
    assert axioms.repair_issues(None) == []
