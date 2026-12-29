"""公理构建与 CQ→公理全链路边界测试：异常容器、证据、来源推断、冲突矩阵、修复与端到端串联。"""
import asyncio
import json
from unittest.mock import AsyncMock

import pytest

import contract
from app import agents, axioms, rules
from app.answer import normalize_answer
from app.context import RunContext
from app.workspace import StageError, Workspace


def _q(qid, text):
    return {"id": qid, "original_id": qid, "line": 1, "text": text,
            "fingerprint": contract.question_fingerprint(text)}


def _atoms(questions):
    return [{"id": f"{q['id']}_a", "cq_id": q["id"], "text": q["text"],
             "claRO": "T2", "question_type": "domain"} for q in questions]


def _terms(qids=None):
    qids = list(qids or ["Q1"])
    return {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "sources": ["Q1_a"],
             "question_ids": qids},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "sources": ["Q1_a"],
             "question_ids": qids},
            {"local_name": "Device", "label": "设备", "aliases": [], "sources": ["Q1_a"],
             "question_ids": qids},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "sources": ["Q1_a"], "question_ids": qids},
            {"local_name": "uses", "label": "使用", "aliases": [], "domain": "Order",
             "range": "Device", "sources": ["Q1_a"], "question_ids": qids},
        ],
        "data_properties": [
            {"local_name": "orderNo", "label": "订单编号", "aliases": [], "domain": "Order",
             "range": "xsd:string", "sources": ["Q1_a"], "question_ids": qids},
        ],
        "merges": [], "pruned": [], "named_mentions": [],
    }


def _events(ws):
    raw = ws.read_text("events.jsonl") or ""
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


# ─── derive_axioms 健壮性与证据 ──────────────────────────────────────────────


@pytest.mark.parametrize("raw,terms", [
    (None, {}), (["x"], None), ("x", {"classes": "abc"}),
    ({"axioms": "abc", "clarifications": "xyz"},
     {"classes": "abc", "object_properties": {"x": 1}, "data_properties": 5}),
    ({"axioms": ["bad", 1], "clarifications": ["bad"]}, {}),
    ({"axioms": [{"kind": "subclass"}]}, {"classes": [None, "bad", 3]}),
])
def test_derive_axioms_malformed_containers_are_safe(raw, terms):
    q = _q("Q1", "订单可以产生哪些排产任务？")
    derived = axioms.derive_axioms(raw, terms, [], [q])
    json.dumps(derived, ensure_ascii=False)
    assert [r["kind"] for r in derived["rules"]] == ["clarification"]
    assert derived["rules"][0]["question_id"] == "Q1"
    assert derived["axioms"] == []


def test_derive_axioms_accepts_string_sources_and_keeps_discard_fields():
    q = _q("Q1", "订单产生排产任务")
    atoms = _atoms([q])
    terms = _terms(["Q1"])
    raw = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": "Q1_a"},
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": "ghost"},
    ], "clarifications": [{"question": "确认关系？", "sources": "Q1_a"}]}
    derived = axioms.derive_axioms(raw, terms, atoms, [q])
    relation, = [a for a in derived["axioms"] if a["kind"] == "object_property"]
    assert relation["sources"] == ["Q1_a"] and relation["question_ids"] == ["Q1"]
    unknown = next(d for d in derived["discarded"] if d["reason"] == "unknown_source")
    assert unknown["sources"] == ["ghost"]
    clarification = next(r for r in derived["rules"] if r["question"] == "确认关系？")
    assert clarification["sources"] == ["Q1_a"]


def test_evidence_and_review_context_shapes():
    questions = [_q("Q1", "订单可以产生排产任务"), _q("Q2", "订单与排产任务的数量限制是什么？")]
    atoms = _atoms(questions)
    terms = _terms(["Q1", "Q2"])
    relation = {"kind": "object_property", "subject": "Order", "predicate": "produces",
                "object": "SchedTask", "sources": ["Q2_a"]}

    def derive(context):
        return axioms.derive_axioms({"axioms": [relation]}, terms, atoms, questions,
                                    review_context=context)["axioms"][0]

    plain = derive(None)
    assert plain["cardinality"] == "optional" and "max_cardinality" not in plain
    required = derive({"Q2": "订单必须产生排产任务"})
    assert required["cardinality"] == "required" and required["origin"] == "user_confirmed"
    forbidden = derive({"Q2": ["订单禁止产生排产任务"]})
    assert forbidden["cardinality"] == "forbidden" and forbidden["origin"] == "user_confirmed"
    upper = derive({"Q2": ["订单最多只能产生一个排产任务"]})
    assert upper["cardinality"] == "optional" and upper["max_cardinality"] == 1
    assert upper["upper_origin"] == "user_confirmed" and upper["locked"] is True
    assert derive("不是字典")["cardinality"] == "optional"
    assert derive(["不是字典"])["cardinality"] == "optional"
    assert derive({"Q2": [123, None, "  "]})["cardinality"] == "optional"
    assert derive({"Q2": 123})["cardinality"] == "optional"

    evidence = axioms._evidence_texts(
        ["Q1_a", "Q2_a"], atoms, questions, {"Q2": "确认二"}, ["Q1", "Q2"])
    assert set(evidence) == {
        ("订单可以产生排产任务", False), ("订单与排产任务的数量限制是什么？", False),
        ("确认二", True)}
    assert axioms._evidence_texts(["Q1"], atoms, questions, None, ["Q1"]) == [
        ("订单可以产生排产任务", False)]
    fallback = axioms._evidence_texts([], atoms, questions, None, ["Q1"])
    assert fallback == [("订单可以产生排产任务", False)]
    duplicate = axioms._evidence_texts(
        ["Q1_a"], [{"id": "Q1_a", "cq_id": "Q1", "text": "同一文本"}],
        [_q("Q1", "同一文本")], None, ["Q1"])
    assert duplicate == [("同一文本", False)]

    assert axioms._clauses(["订单必须产生排产任务，并且订单只能产生排产任务"]) == ["订单必须产生排产任务"]
    assert axioms._clauses(["订单是否必须产生排产任务？"]) == []
    assert axioms._clauses(["订单必须产生排产任务；订单可以产生多个"]) == [
        "订单必须产生排产任务", "订单可以产生多个"]


@pytest.mark.parametrize("text,operator,value,expected", [
    ("订单必须产生排产任务", "some", None, True),
    ("订单产生排产任务", "some", None, False),
    ("订单存在排产任务", "some", None, True),
    ("订单至少一个排产任务", "some", None, True),
    ("订单只能产生排产任务", "only", None, True),
    ("订单只能产生一个排产任务", "only", None, False),
    ("订单仅允许产生排产任务", "only", None, True),
    ("订单产生排产任务", "only", None, False),
    ("订单必须产生排产任务", "min", 1, True),
    ("订单至少产生一个排产任务", "min", 1, True),
    ("订单至少产生两个排产任务", "min", 1, False),
    ("订单至少产生两个排产任务", "min", 2, True),
    ("订单至少产生二排产任务", "min", 2, True),
    ("订单最少产生 2 个排产任务", "min", 2, True),
    ("订单不低于2排产任务", "min", 2, True),
    ("订单>= 2 排产任务", "min", 2, True),
    ("订单最多产生一个排产任务", "max", 1, True),
    ("订单至多产生一排产任务", "max", 1, True),
    ("订单产生单一排产任务", "max", 1, True),
    ("订单产生唯一排产任务", "max", 1, True),
    ("订单只能产生一个排产任务", "max", 1, True),
    ("订单最多只能产生一个排产任务", "max", 1, True),
    ("订单最多产生两个排产任务", "max", 2, True),
    ("订单不超过2排产任务", "max", 2, True),
    ("订单至多产生二排产任务", "max", 2, True),
    ("订单≤ 2 排产任务", "max", 2, True),
    ("订单最多产生一个排产任务", "max", 2, False),
    ("订单恰好产生一个排产任务", "exactly", 1, True),
    ("订单有且仅有一个排产任务", "exactly", 1, True),
    ("订单正好产生一排产任务", "exactly", 1, True),
    ("订单唯一排产任务", "exactly", 1, True),
    ("订单恰好产生两个排产任务", "exactly", 1, False),
    ("订单恰好产生两个排产任务", "exactly", 2, True),
    ("订单有且仅有 2 个排产任务", "exactly", 2, True),
    ("订单正好产生二排产任务", "exactly", 2, True),
    ("订单恰好产生一个排产任务", "exactly", 2, False),
    ("订单最多只能产生一个排产任务吗？", "max", 1, False),
])
def test_restriction_evidence_language_matrix(text, operator, value, expected):
    assert axioms._restriction_evidence(
        [text], operator, value, "订单", "产生", "排产任务") is expected


def test_restriction_evidence_aliases_and_question_text():
    kwargs = dict(subject_aliases=["采购单"], predicate_aliases=["生产"], target_aliases=["任务"])
    assert axioms._restriction_evidence(
        ["采购单必须生产任务"], "min", 1, "订单", "产生", "排产任务", **kwargs)
    assert not axioms._restriction_evidence(
        ["采购单生产任务"], "some", None, "订单", "产生", "排产任务", **kwargs)
    assert axioms._restriction_question("订单", "产生", "排产任务", "some", None) == (
        "每个「订单」都必须至少关联一个「排产任务」吗？")
    assert axioms._restriction_question("订单", "产生", "排产任务", "only", None) == (
        "「订单」的「产生」是否只能指向「排产任务」？")
    assert axioms._restriction_question("订单", "产生", "排产任务", "min", 2) == (
        "每个「订单」是否必须至少关联 2 个「排产任务」？")
    assert axioms._restriction_question("订单", "产生", "排产任务", "max", 1) == (
        "每个「订单」最多只能关联 1 个「排产任务」吗？")
    assert axioms._restriction_question("订单", "产生", "排产任务", "exactly", 1) == (
        "每个「订单」是否必须恰好关联 1 个「排产任务」？")


@pytest.mark.parametrize("value,expected", [
    (True, None), (False, None), (-1, None), (0, 0), (2, 2), (1.5, None),
    ("3", 3), (" 3 ", 3), ("三", 3), ("两", 2), ("十", 10), ("十二", 12),
    ("二十", 20), ("二十三", 23), ("十十", None), ("abc", None), ("2个", None),
    ("", None), (None, None),
])
def test_parse_restriction_value_matrix(value, expected):
    assert rules.parse_restriction_value(value) is expected


@pytest.mark.parametrize("value,expected", [
    ("最多只能", "max"), ("至多只能", "max"), ("只能", "only"), ("仅能", "only"),
    ("只允许", "only"), ("仅允许", "only"), ("全部", "only"), ("所有", "only"),
    ("至少", "min"), ("不少于", "min"), ("最少", "min"), ("不低于", "min"),
    ("最多", "max"), ("至多", "max"), ("不超过", "max"), ("不多于", "max"),
    ("恰好", "exactly"), ("正好", "exactly"), ("有且仅有", "exactly"),
    ("存在", "some"), ("owl:someValuesFrom", "some"), ("AllValuesFrom", "only"),
    ("MinCardinality", "min"), ("ExactCardinality", "exactly"), ("AtMost", "max"),
    ("bogus", ""), (None, ""),
])
def test_normalize_restriction_operator_matrix(value, expected):
    assert rules.normalize_restriction_operator(value) == expected


@pytest.mark.parametrize("value,expected", [
    ("FunctionalProperty", "FunctionalProperty"), ("functional", "FunctionalProperty"),
    ("owl:TransitiveProperty", "TransitiveProperty"), ("Transitive", "TransitiveProperty"),
    ("inverse functional", "InverseFunctionalProperty"),
    ("Symmetric", "SymmetricProperty"), ("Asymmetric", "AsymmetricProperty"),
    ("Reflexive", "ReflexiveProperty"), ("Irreflexive", "IrreflexiveProperty"),
    ("bogus", ""), (None, ""), ("ObjectProperty", ""),
])
def test_normalize_characteristic_matrix(value, expected):
    assert rules.normalize_characteristic(value) == expected


@pytest.mark.parametrize("value,expected", [
    ("class", "class"), ("对象类", "class"), ("ObjectProperty", "object_property"),
    ("object property", "object_property"), ("对象属性", "object_property"),
    ("DataProperty", "data_property"), ("data property", "data_property"),
    ("数据属性", "data_property"), ("bogus", ""), (None, ""),
])
def test_normalize_term_kind_matrix(value, expected):
    assert rules.normalize_term_kind(value) == expected


def test_resolve_source_helpers_and_infer_provenance():
    atoms = [
        {"id": "Q1_a", "cq_id": "Q1"}, {"id": "Q2_a", "cq_id": "Q2"},
        {"id": "Q2_b", "cq_id": "Q2"},
    ]
    questions = [_q("Q1", "一"), _q("Q2", "二")]
    assert rules.resolve_source_refs(["Q1_a", "Q2", "ghost", "ghost", "", "", "Q1_a"], atoms) == (
        ["Q1_a", "Q2_a", "Q2_b"], ["Q1", "Q2"], ["ghost", ""])
    assert rules.resolve_source_refs("Q1_a", atoms) == (["Q1_a"], ["Q1"], [])
    assert rules.resolve_source_refs(None, atoms) == ([], [], [])
    assert rules.resolve_source_refs([], [{"id": "Q1_a", "cq_id": ""}]) == ([], [], [])
    assert axioms.resolve_sources(["Q1_a", "Q2", "Q2_b", "ghost", "ghost", "Q1_a"],
                                  atoms, questions) == (["Q1", "Q2"], ["ghost"])
    assert axioms.resolve_sources("Q1_a", atoms, questions) == (["Q1"], [])
    assert axioms.resolve_sources(None, atoms, questions) == ([], [])

    assert axioms._resolve_class({"classes": [None, "bad", 3]}, "订单") is None
    assert axioms._resolve_prop(
        {"object_properties": [None, "bad", 3]}, "产生", "object_property") is None
    assert axioms._resolve_prop(
        {"data_properties": [None, "bad", 3]}, "编号", "data_property") is None
    assert axioms._infer_provenance([None, "bad", {"question_ids": ["Q1"]}], atoms, questions) == (
        ["Q1_a"], ["Q1"], "")

    assert axioms._infer_provenance([], atoms, questions) == ([], [], "missing_source")
    assert axioms._infer_provenance([{"question_ids": ["Q1"]}], atoms, questions) == (
        ["Q1_a"], ["Q1"], "")
    assert axioms._infer_provenance([{"sources": ["Q1_a"]}], atoms, questions) == (
        ["Q1_a"], ["Q1"], "")
    assert axioms._infer_provenance(
        [{"question_ids": ["Q1"]}, {"question_ids": ["Q2"]}], atoms, questions) == (
        [], [], "ambiguous_source")
    assert axioms._infer_provenance(
        [{"question_ids": ["Q1"]}, {"sources": ["Q1_a", "Q2_a"]}], atoms, questions) == (
        ["Q1_a"], ["Q1"], "")
    assert axioms._infer_provenance(
        [{"question_ids": ["Q1", "ghost"]}], atoms, questions) == (["Q1_a"], ["Q1"], "")
    assert axioms._infer_provenance([{"sources": ["ghost"]}], atoms, questions) == (
        [], [], "missing_source")


def _inference_terms(qids, sources):
    return {
        "classes": [
            {"local_name": "A", "label": "甲", "sources": sources, "question_ids": qids},
            {"local_name": "B", "label": "乙", "sources": sources, "question_ids": qids},
        ],
        "object_properties": [
            {"local_name": "p1", "label": "属性一", "domain": "A", "range": "B",
             "sources": sources, "question_ids": qids},
            {"local_name": "p2", "label": "属性二", "domain": "A", "range": "B",
             "sources": sources, "question_ids": qids},
        ],
        "data_properties": [
            {"local_name": "d1", "label": "数据一", "domain": "A", "range": "xsd:string",
             "sources": sources, "question_ids": qids},
        ],
    }


@pytest.mark.parametrize("row", [
    {"kind": "subclass", "subject": "A", "object": "B"},
    {"kind": "data_property", "subject": "A", "predicate": "d1"},
    {"kind": "disjoint", "subject": "A", "object": "B"},
    {"kind": "equivalent", "subject": "A", "object": "B"},
    {"kind": "subproperty", "subject": "p1", "object": "p2"},
    {"kind": "inverse", "subject": "p1", "object": "p2"},
    {"kind": "characteristic", "subject": "p1", "object": "FunctionalProperty"},
])
def test_non_relation_source_inference_matrix(row):
    questions = [_q("Q1", "甲与乙"), _q("Q2", "丙与丁")]
    atoms = [{"id": "Q1_a", "cq_id": "Q1", "text": "甲与乙"},
             {"id": "Q2_a", "cq_id": "Q2", "text": "丙与丁"}]
    raw = {"axioms": [dict(row, sources=[])]}
    inferred = axioms.derive_axioms(
        raw, _inference_terms(["Q1"], ["Q1_a"]), atoms, questions)
    axiom, = inferred["axioms"]
    assert axiom["sources"] == ["Q1_a"] and axiom["question_ids"] == ["Q1"]
    ambiguous = axioms.derive_axioms(
        raw, _inference_terms(["Q1", "Q2"], ["Q1_a", "Q2_a"]), atoms, questions)
    assert [d["reason"] for d in ambiguous["discarded"]] == ["ambiguous_source"]
    missing = axioms.derive_axioms(
        raw, _inference_terms([], []), atoms, questions)
    assert [d["reason"] for d in missing["discarded"]] == ["missing_source"]


# ─── 重复合并与并行保留 ──────────────────────────────────────────────────────


def test_object_multiple_targets_are_both_retained():
    questions = [_q("Q1", "订单关联排产任务"), _q("Q2", "订单关联设备")]
    atoms = _atoms(questions)
    terms = {
        "classes": [
            {"local_name": "Order", "label": "订单", "sources": ["Q1_a"], "question_ids": ["Q1", "Q2"]},
            {"local_name": "SchedTask", "label": "排产任务", "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "Device", "label": "设备", "sources": ["Q2_a"], "question_ids": ["Q2"]},
        ],
        "object_properties": [
            {"local_name": "relates", "label": "关联", "domain": "Order", "range": "SchedTask",
             "sources": ["Q1_a"], "question_ids": ["Q1", "Q2"]},
            {"local_name": "relates", "label": "关联设备", "domain": "Order", "range": "Device",
             "sources": ["Q2_a"], "question_ids": ["Q1", "Q2"]},
        ],
        "data_properties": [],
    }
    raw = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "关联",
         "object": "SchedTask", "sources": ["Q1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "关联设备",
         "object": "Device", "sources": ["Q1_a"]},
    ]}
    derived = axioms.derive_axioms(raw, terms, atoms, questions)
    assert "conflicts" not in derived
    assert {a["object"] for a in derived["axioms"]} == {"SchedTask", "Device"}
    assert len(derived["axioms"]) == 2
    assert not any(r.get("conflict_reason") for r in derived["rules"])
    answer = normalize_answer(None, terms, derived, questions)
    assert {r["object"] for r in answer["relations"]} == {"SchedTask", "Device"}
    assert len(answer["object_properties"]) == 2


def _restriction_case(rows):
    questions = [_q(f"Q{i + 1}", row[2]) for i, row in enumerate(rows)]
    atoms = _atoms(questions)
    qids = [q["id"] for q in questions]
    terms = {
        "classes": [
            {"local_name": "Order", "label": "订单", "sources": ["Q1_a"], "question_ids": qids},
            {"local_name": "SchedTask", "label": "排产任务", "sources": ["Q1_a"], "question_ids": qids},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "domain": "Order", "range": "SchedTask",
             "sources": ["Q1_a"], "question_ids": qids},
        ],
        "data_properties": [],
    }
    raw = {"axioms": [
        {"kind": "restriction", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "operator": operator, "value": value,
         "sources": [f"Q{i + 1}_a"]}
        for i, (operator, value, _text) in enumerate(rows)
    ]}
    return axioms.derive_axioms(raw, terms, atoms, questions), terms, questions


@pytest.mark.parametrize("rows", [
    [("min", 2, "订单至少产生两个排产任务"), ("max", 1, "订单最多产生一个排产任务")],
    [("some", None, "订单存在排产任务"), ("max", 0, "订单最多产生零个排产任务")],
    [("exactly", 1, "订单恰好产生一个排产任务"), ("exactly", 2, "订单恰好产生两个排产任务")],
    [("exactly", 3, "订单恰好产生三个排产任务"), ("min", 1, "订单至少产生一个排产任务"),
     ("max", 2, "订单最多产生两个排产任务")],
    [("exactly", 0, "订单恰好产生零个排产任务"), ("min", 1, "订单至少产生一个排产任务")],
])
def test_restriction_conflicting_combinations_are_all_retained(rows):
    derived, terms, questions = _restriction_case(rows)
    assert "conflicts" not in derived
    restrictions = [a for a in derived["axioms"] if a["kind"] == "restriction"]
    assert len(restrictions) == len(rows)
    assert {(a["operator"], a["value"]) for a in restrictions} == {
        (op, value) for op, value, _ in rows}
    assert not any(r.get("conflict_reason") for r in derived["rules"])
    answer = normalize_answer(None, terms, derived, questions)
    assert len(answer["restrictions"]) == len(rows)
    assert [p["local_name"] for p in answer["object_properties"]] == ["produces"]


@pytest.mark.parametrize("rows", [
    [("min", 1, "订单至少产生一个排产任务"), ("max", 2, "订单最多产生两个排产任务")],
    [("min", 1, "订单至少产生一个排产任务"), ("exactly", 2, "订单恰好产生两个排产任务")],
    [("min", 1, "订单至少产生一个排产任务"), ("max", 1, "订单最多产生一个排产任务"),
     ("exactly", 1, "订单恰好产生一个排产任务")],
    [("some", None, "订单存在排产任务"), ("max", 2, "订单最多产生两个排产任务")],
    [("only", None, "订单只能产生排产任务"), ("min", 1, "订单至少产生一个排产任务"),
     ("max", 2, "订单最多产生两个排产任务")],
    [("max", 2, "订单最多产生两个排产任务"), ("exactly", 2, "订单恰好产生两个排产任务")],
])
def test_restriction_combinations_remain(rows):
    derived, _terms_data, _questions = _restriction_case(rows)
    assert "conflicts" not in derived
    restrictions = [a for a in derived["axioms"] if a["kind"] == "restriction"]
    assert len(restrictions) == len(rows)
    assert {(a["operator"], a["value"]) for a in restrictions} == {
        (op, value) for op, value, _ in rows}


def test_restriction_parallel_constraints_share_source_question_ids():
    q = _q("Q1", "订单至少产生一个排产任务，订单最多产生零个排产任务")
    atoms = _atoms([q])
    terms = {
        "classes": [
            {"local_name": "Order", "label": "订单", "sources": ["Q1_a"], "question_ids": ["Q1"]},
            {"local_name": "SchedTask", "label": "排产任务", "sources": ["Q1_a"], "question_ids": ["Q1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "domain": "Order", "range": "SchedTask",
             "sources": ["Q1_a"], "question_ids": ["Q1"]},
        ],
        "data_properties": [],
    }
    raw = {"axioms": [
        {"kind": "restriction", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "operator": "min", "value": 1, "sources": ["Q1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "operator": "max", "value": 0, "sources": ["Q1_a"]},
    ]}
    derived = axioms.derive_axioms(raw, terms, atoms, [q])
    assert "conflicts" not in derived
    restrictions = [a for a in derived["axioms"] if a["kind"] == "restriction"]
    assert len(restrictions) == 2
    assert all(a["question_ids"] == ["Q1"] for a in restrictions)
    assert {(a["operator"], a["value"]) for a in restrictions} == {("min", 1), ("max", 0)}


def test_clean_terms_normalizes_string_and_invalid_fields():
    q = _q("Q1", "订单产生排产任务")
    terms = {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": "采购单",
             "sources": "Q1_a", "question_ids": "Q1"},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": None,
             "sources": None, "question_ids": None},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "domain": "Order", "range": "SchedTask",
             "aliases": "生成", "sources": None, "question_ids": None},
        ],
        "data_properties": [],
    }
    raw = {"axioms": [
        {"kind": "object_property", "subject": "采购单", "predicate": "生成",
         "object": "排产任务", "sources": ["Q1_a"]},
    ]}
    derived = axioms.derive_axioms(raw, terms, _atoms([q]), [q])
    relation, = derived["axioms"]
    assert (relation["subject"], relation["predicate"], relation["object"]) == (
        "Order", "produces", "SchedTask")
    assert relation["question_ids"] == ["Q1"]


def test_duplicate_confirmed_upper_preserves_confirmed_origin():
    questions = [_q("Q1", "订单与排产任务"), _q("Q2", "订单与排产任务补充")]
    raw = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["Q1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["Q2_a"]},
    ]}
    context = {"Q1": ["订单最多只能产生一个排产任务"],
               "Q2": ["订单最多只能产生一个排产任务"]}
    derived = axioms.derive_axioms(raw, _terms(["Q1", "Q2"]), _atoms(questions),
                                   questions, review_context=context)
    relation, = [a for a in derived["axioms"] if a["kind"] == "object_property"]
    assert relation["max_cardinality"] == 1
    assert relation["upper_origin"] == "user_confirmed"
    assert relation["sources"] == ["Q1_a", "Q2_a"]


def test_duplicate_merge_all_kinds_and_upper_origin():
    questions = [_q("Q1", "订单与排产任务的关系"), _q("Q2", "订单与排产任务的关系补充")]
    atoms = _atoms(questions)
    qids = ["Q1", "Q2"]
    terms = {
        "classes": [
            {"local_name": name, "label": label, "sources": ["Q1_a"], "question_ids": qids}
            for name, label in (("Order", "订单"), ("SchedTask", "排产任务"),
                                ("Urgent", "加急单"), ("Standard", "标准单"), ("Prod", "生产单"))
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "domain": "Order", "range": "SchedTask",
             "sources": ["Q1_a"], "question_ids": qids},
            {"local_name": "producedBy", "label": "被产生", "domain": "SchedTask", "range": "Order",
             "sources": ["Q1_a"], "question_ids": qids},
            {"local_name": "hasOutput", "label": "有产出", "domain": "Order", "range": "SchedTask",
             "sources": ["Q1_a"], "question_ids": qids},
        ],
        "data_properties": [
            {"local_name": "orderNo", "label": "订单编号", "domain": "Order", "range": "xsd:string",
             "sources": ["Q1_a"], "question_ids": qids},
        ],
    }
    pairs = [
        {"kind": "subclass", "subject": "Urgent", "object": "Order"},
        {"kind": "disjoint", "subject": "Order", "object": "SchedTask"},
        {"kind": "equivalent", "subject": "Prod", "object": "Order"},
        {"kind": "subproperty", "subject": "hasOutput", "object": "produces"},
        {"kind": "inverse", "subject": "produces", "object": "producedBy"},
        {"kind": "characteristic", "subject": "produces", "object": "FunctionalProperty"},
        {"kind": "data_property", "subject": "Order", "predicate": "orderNo"},
        {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask"},
    ]
    raw = {"axioms": []}
    for row in pairs:
        raw["axioms"].append({**row, "sources": ["Q1_a"]})
        reverse = row
        if row["kind"] == "disjoint":
            reverse = {**row, "subject": row["object"], "object": row["subject"]}
        elif row["kind"] == "equivalent":
            reverse = {**row, "subject": row["object"], "object": row["subject"]}
        elif row["kind"] == "inverse":
            reverse = {**row, "subject": row["object"], "object": row["subject"]}
        raw["axioms"].append({**reverse, "sources": ["Q2_a"]})
    derived = axioms.derive_axioms(raw, terms, atoms, questions)
    assert len(derived["axioms"]) == len(pairs)
    for axiom in derived["axioms"]:
        assert axiom["sources"] == ["Q1_a", "Q2_a"], axiom
        assert axiom["question_ids"] == ["Q1", "Q2"], axiom

    upper_terms = _terms(["Q1", "Q2"])
    upper_questions = [_q("Q1", "订单与排产任务"), _q("Q2", "订单与排产任务补充")]
    upper_raw = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["Q1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["Q2_a"]},
    ]}
    upper = axioms.derive_axioms(
        upper_raw, upper_terms, _atoms(upper_questions), upper_questions,
        review_context={"Q1": ["订单最多只能产生一个排产任务"]})
    relation, = [a for a in upper["axioms"] if a["kind"] == "object_property"]
    assert relation["max_cardinality"] == 1
    assert relation["upper_origin"] == "user_confirmed"

    forbidden_questions = [_q("Q1", "订单最多只能产生一个排产任务"), _q("Q2", "订单禁止产生排产任务")]
    forbidden = axioms.derive_axioms(
        {"axioms": [
            {"kind": "object_property", "subject": "Order", "predicate": "produces",
             "object": "SchedTask", "sources": ["Q1_a"]},
            {"kind": "object_property", "subject": "Order", "predicate": "produces",
             "object": "SchedTask", "sources": ["Q2_a"]},
        ]},
        _terms(["Q1", "Q2"]), _atoms(forbidden_questions), forbidden_questions)
    final, = [a for a in forbidden["axioms"] if a["kind"] == "object_property"]
    assert final["cardinality"] == "forbidden" and final["locked"] is True
    assert "max_cardinality" not in final and "upper_origin" not in final
    assert not any(r.get("kind") == "cardinality" for r in forbidden["rules"])


def test_fallback_clarification_edge_cases():
    questions = [
        _q("Q1", "订单有哪些类型？"), _q("Q2", "订单可以产生哪些排产任务？"),
        _q("Q3", "库存如何计算？"), _q("Q4", "设备有哪些？"),
    ]
    atoms = _atoms(questions)
    terms = _terms(["Q2"])
    terms["classes"].append(
        {"local_name": "Device", "label": "设备", "sources": ["Q4_a"], "question_ids": ["Q4"]})
    raw = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["Q2_a"]},
    ], "clarifications": [
        {"question": "库存指什么？", "sources": ["Q3_a"]},
    ]}
    derived = axioms.derive_axioms(raw, terms, atoms, questions)
    fallback = [r for r in derived["rules"] if r.get("rationale") == "未提取到有效领域内容"]
    assert [r["question_id"] for r in fallback] == ["Q1"]
    rule = fallback[0]
    assert rule["kind"] == "clarification" and rule["proposal"] is None
    assert rule["sources"] == [] and rule["axiom_id"] is None
    assert rule["rule_id"].startswith("clar-")
    assert "请补充" in rule["question"]
    again = axioms.derive_axioms(raw, terms, atoms, questions)
    assert [r["rule_id"] for r in again["rules"]] == [r["rule_id"] for r in derived["rules"]]


# ─── 公理阶段：空子题、复用、修复 ────────────────────────────────────────────


def _stage_axioms_ws(tmp_path, name):
    ws = Workspace(name, tmp_path)
    ws.write_json("atoms.json", {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1", "text": "订单产生排产任务", "question_type": "domain"}]})
    ws.write_json("cq_refined_terms.json", _terms(["Q1"]))
    return ws, _q("Q1", "订单产生排产任务")


def test_stage_axioms_no_atoms_repair_contract(tmp_path):
    ws = Workspace("ax-no-atoms", tmp_path)
    ws.write_json("atoms.json", {"atoms": []})
    q = _q("Q1", "交付数量？")
    ctx = RunContext({"questions": [q]}, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_axioms(ctx))
    ctx.client.chat_json.assert_not_called()
    saved = ws.read_json("axiom.json")
    assert saved["repair"] == {
        "triggered": False, "reasons": {}, "rounds": 0, "fallback": False,
        "initial_issues": 0, "remaining_issues": 0, "repaired": False,
        "kept_attempt": "initial", "skipped": "no_atoms",
    }
    assert saved["axioms"] == [] and [r["kind"] for r in saved["rules"]] == ["clarification"]


def test_stage_axioms_reuse_and_malformed_existing(tmp_path):
    # 1) 复用正常 raw
    ws, q = _stage_axioms_ws(tmp_path, "ax-reuse-ok")
    ws.write_json("axiom.json", {"raw": {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["Q1_a"]}], "clarifications": []}})
    ctx = RunContext({"questions": [q], "resume": True}, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_axioms(ctx))
    ctx.client.chat_json.assert_not_called()
    saved = ws.read_json("axiom.json")
    assert [a["kind"] for a in saved["axioms"]] == ["object_property"]
    assert saved["repair"] == {"triggered": False, "skipped": "reuse"}
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "axioms")
    assert stage["reused_from"] == ws.run_id

    # 2) axiom.json 不是对象：按无缓存处理，重新调用模型
    ws, q = _stage_axioms_ws(tmp_path, "ax-reuse-bad-file")
    ws.write_json("axiom.json", ["bad"])
    ctx = RunContext({"questions": [q], "resume": True}, ws)
    ctx.client.chat_json = AsyncMock(return_value={"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["Q1_a"]}], "clarifications": []})
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 1
    saved = ws.read_json("axiom.json")
    assert [a["kind"] for a in saved["axioms"]] == ["object_property"]
    assert saved["repair"]["triggered"] is False and saved["repair"]["rounds"] == 0

    # 3) raw 不是对象：安全降级，不调用模型
    ws, q = _stage_axioms_ws(tmp_path, "ax-reuse-bad-raw")
    ws.write_json("axiom.json", {"raw": ["bad"]})
    ctx = RunContext({"questions": [q], "resume": True}, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_axioms(ctx))
    ctx.client.chat_json.assert_not_called()
    saved = ws.read_json("axiom.json")
    assert saved["axioms"] == [] and saved["repair"] == {"triggered": False, "skipped": "reuse"}

    # 4) raw 内字段类型错误：不崩溃
    ws, q = _stage_axioms_ws(tmp_path, "ax-reuse-bad-fields")
    ws.write_json("axiom.json", {"raw": {"axioms": "abc", "clarifications": "xyz"}})
    ctx = RunContext({"questions": [q], "resume": True}, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_axioms(ctx))
    ctx.client.chat_json.assert_not_called()
    saved = ws.read_json("axiom.json")
    assert saved["axioms"] == [] and saved["discarded"] == []


def test_stage_axioms_repair_mixed_issue_counts(tmp_path):
    ws, q = _stage_axioms_ws(tmp_path, "ax-repair-mixed")
    initial = {"axioms": [
        {"kind": "subproperty", "subject": "produces", "object": "newGeneral", "sources": ["Q1_a"]},
        {"kind": "unknown", "sources": ["Q1_a"]},
    ], "clarifications": [{"question": "", "sources": ["Q1_a"]}]}
    good = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["Q1_a"]}], "clarifications": []}
    ctx = RunContext({"questions": [q], "mode": "custom"}, ws)
    ctx.client.chat_json = AsyncMock(side_effect=[initial, good])
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 2
    saved = ws.read_json("axiom.json")
    repair = saved["repair"]
    assert repair["triggered"] is True and repair["repaired"] is True
    assert repair["initial_issues"] == 2 and repair["remaining_issues"] == 0
    assert repair["rounds"] == 1 and repair["kept_attempt"] == "round-1"
    assert repair["reasons"] == {"missing_property": 1, "unknown_kind": 1}
    assert saved["discarded"] == []
    repair_input = json.loads(ctx.client.chat_json.await_args_list[1].args[1])
    feedback = repair_input["validation_feedback"]
    assert {row["reason"] for row in feedback["rejected"]} == {"missing_property", "unknown_kind"}
    assert set(feedback["allowed_sources"]) == {"Q1_a", "Q1"}
    assert repair_input["repair_round"] == 1 and repair_input["max_repair_rounds"] == 3
    assert repair_input["previous_attempt"] == initial
    events = _events(ws)
    retry = next(e for e in events if e["type"] == "axiom.retry")
    assert retry["data"]["issues"] == 2
    assert retry["data"]["by_reason"] == {"missing_property": 1, "unknown_kind": 1}
    assert not [e for e in events if e["type"] == "axiom.discarded"]


def test_stage_axioms_applies_decisions_in_normal_and_reuse_paths(tmp_path):
    raw = {"axioms": [], "clarifications": [
        {"question": "如何退货？", "sources": ["Q1_a"]}]}
    terms = _terms(["Q1"])
    q = _q("Q1", "如何退货？")
    atoms = _atoms([q])
    rule = next(r for r in axioms.derive_axioms(raw, terms, atoms, [q])["rules"]
                if r["kind"] == "clarification")
    decision = {"rule_id": rule["rule_id"], "question_id": "Q1",
                "question_fingerprint": q["fingerprint"], "choice": "explain",
                "supplement": "按订单状态判断"}

    ws = Workspace("ax-decisions-normal", tmp_path)
    ws.write_json("atoms.json", {"atoms": atoms})
    ws.write_json("cq_refined_terms.json", terms)
    ctx = RunContext({"questions": [q], "decisions": [decision]}, ws)
    ctx.client.chat_json = AsyncMock(return_value=raw)
    asyncio.run(agents.stage_axioms(ctx))
    saved = ws.read_json("axiom.json")
    assert any("已按业务说明重新提取" in c for c in saved["changes"])
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "axioms")
    assert "应用 1 项用户决定" in stage["detail"]

    ws = Workspace("ax-decisions-reuse", tmp_path)
    ws.write_json("atoms.json", {"atoms": atoms})
    ws.write_json("cq_refined_terms.json", terms)
    ws.write_json("axiom.json", {"raw": raw})
    ctx = RunContext({"questions": [q], "decisions": [decision], "resume": True}, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_axioms(ctx))
    ctx.client.chat_json.assert_not_called()
    saved = ws.read_json("axiom.json")
    assert any("已按业务说明重新提取" in c for c in saved["changes"])
    stage = next(s for s in ws.read_status()["stages"] if s["key"] == "axioms")
    assert "已按业务说明重新提取" in stage["detail"]


# ─── CQ 分解 → 公理构建 全链路 ───────────────────────────────────────────────


def _chain_payload(**extra):
    questions = [
        _q("Q1", "订单可以产生哪些排产任务？"),
        _q("Q2", "订单与排产任务的数量限制是什么？"),
    ]
    payload = {
        "questions": questions, "mode": "standard",
        "review_context": {"Q2": ["订单最多只能产生一个排产任务"]},
        "aux": {"glossary": "订单：销售订单"},
    }
    payload.update(extra)
    return payload


def _chain_dispatcher():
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
    axiom = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["Q1_a", "Q2_a"], "rationale": "关系"}],
        "clarifications": []}

    async def dispatch(system, user, **kwargs):
        if "CQAtomization" in system:
            data = json.loads(user)
            if data["cq_id"] == "Q1":
                return {"atoms": [{"text": "订单产生哪些排产任务？", "claRO": "42",
                                   "question_type": "domain"}]}
            assert "订单最多只能产生一个排产任务" in data["question"]
            return {"atoms": [{"text": "订单与排产任务的数量限制是什么？", "claRO": "none",
                               "question_type": "domain"}]}
        if "TermExtraction" in system:
            data = json.loads(user)
            assert data["confirmed_facts"] == {"Q2_a": ["订单最多只能产生一个排产任务"]}
            assert "销售订单" in data["terminology_context"]
            return extraction
        if "TermIdentification" in system:
            return identification
        if "TermRefinement" in system:
            return refinement
        if "AxiomGeneration" in system:
            return axiom
        raise AssertionError(system)

    return dispatch


def test_full_chain_input_atomize_terms_axioms(tmp_path):
    ws = Workspace("chain-full", tmp_path)
    ctx = RunContext(_chain_payload(), ws)
    ctx.client.chat_json = AsyncMock(side_effect=_chain_dispatcher())

    asyncio.run(agents.stage_input(ctx))
    asyncio.run(agents.stage_atomize(ctx))
    asyncio.run(agents.stage_terms(ctx))
    asyncio.run(agents.stage_axioms(ctx))

    assert ctx.client.chat_json.await_count == 6
    for name in ("cqs.json", "manifest.json", "atoms.json", "cq_terms.json",
                 "cq_identified_terms.json", "cq_refined_terms.json", "axiom.json"):
        assert ws.exists(name), name
    status = ws.read_status()
    stages = {s["key"]: s for s in status["stages"]}
    for key in ("input", "atomize", "terms", "axioms"):
        assert stages[key]["status"] == "finish", key
    atoms = ws.read_json("atoms.json")["atoms"]
    assert [a["id"] for a in atoms] == ["Q1_a", "Q2_a"]
    refined = ws.read_json("cq_refined_terms.json")
    assert refined["named_mentions"] == [{"text": "订单", "from": "Q1_a"}]
    saved = ws.read_json("axiom.json")
    relation, = [a for a in saved["axioms"] if a["kind"] == "object_property"]
    assert (relation["subject"], relation["predicate"], relation["object"]) == (
        "Order", "produces", "SchedTask")
    assert relation["cardinality"] == "optional"
    assert relation["max_cardinality"] == 1
    assert relation["upper_origin"] == "user_confirmed"
    assert relation["locked"] is True
    assert relation["sources"] == ["Q1_a", "Q2_a"]
    assert relation["question_ids"] == ["Q1", "Q2"]
    assert saved["repair"]["triggered"] is False and saved["repair"]["rounds"] == 0
    answer = normalize_answer(None, refined, saved, ctx.questions)
    answer_relation = next(r for r in answer["relations"] if r["predicate"] == "produces")
    assert answer_relation["max_cardinality"] == 1 and answer_relation["locked"] is True
    actors = [e["actor"] for e in _events(ws) if e["type"] == "agent.call"]
    assert actors == ["CQAtomization", "CQAtomization", "TermExtraction",
                      "TermIdentification", "TermRefinement", "AxiomGeneration"]


def test_full_chain_specification_blocks_before_terms(tmp_path):
    ws = Workspace("chain-spec", tmp_path)
    ctx = RunContext({"questions": [_q("Q1", "如何在本体中表达订单状态？")]}, ws)
    ctx.client.chat_json = AsyncMock(return_value={"atoms": [
        {"text": "订单状态用哪个属性？", "question_type": "specification"}]})
    asyncio.run(agents.stage_input(ctx))
    with pytest.raises(StageError) as info:
        asyncio.run(agents.stage_atomize(ctx))
    assert info.value.code == "specification_cq"
    assert ws.exists("cqs.json") and ws.exists("atoms.json")
    assert not ws.exists("cq_terms.json") and not ws.exists("axiom.json")


def test_full_chain_empty_terms_short_circuits_axioms(tmp_path):
    ws = Workspace("chain-empty-terms", tmp_path)
    ctx = RunContext({"questions": [_q("Q1", "今天天气怎么样？")]}, ws)
    ctx.client.chat_json = AsyncMock(side_effect=[
        {"atoms": []},
        {"candidates": [], "named_mentions": []},
        {"terms": [], "dropped": []},
        {"classes": [], "object_properties": [], "data_properties": [],
         "merges": [], "pruned": []},
    ])
    asyncio.run(agents.stage_input(ctx))
    asyncio.run(agents.stage_atomize(ctx))
    asyncio.run(agents.stage_terms(ctx))
    terms_stage = next(s for s in ws.read_status()["stages"] if s["key"] == "terms")
    assert any("未得到任何绑定术语" in w for w in terms_stage["warnings"])
    calls_before = ctx.client.chat_json.await_count
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == calls_before
    saved = ws.read_json("axiom.json")
    assert saved["repair"]["skipped"] == "empty_terms"
    assert saved["axioms"] == []
    assert [r["kind"] for r in saved["rules"]] == ["clarification"]
    assert saved["rules"][0]["question_id"] == "Q1"


def test_full_chain_custom_options_identification_off(tmp_path):
    ws = Workspace("chain-no-id", tmp_path)
    ctx = RunContext({
        "questions": [_q("Q1", "订单产生哪些排产任务？")], "mode": "custom",
        "options": {"identification": False},
    }, ws)
    ctx.client.chat_json = AsyncMock(side_effect=[
        {"atoms": [{"text": "订单产生哪些排产任务？", "claRO": "42"}]},
        {"candidates": [
            {"name": "订单", "kind": "class", "from": "Q1_a"},
            {"name": "排产任务", "kind": "class", "from": "Q1_a"},
            {"name": "产生", "kind": "object_property", "from": "Q1_a"},
        ], "named_mentions": []},
        {"classes": [
            {"local_name": "Order", "label": "订单", "sources": ["Q1_a"]},
            {"local_name": "SchedTask", "label": "排产任务", "sources": ["Q1_a"]},
        ], "object_properties": [
            {"local_name": "produces", "label": "产生", "domain": "Order",
             "range": "SchedTask", "sources": ["Q1_a"]}],
            "data_properties": [], "merges": [], "pruned": []},
        {"axioms": [
            {"kind": "object_property", "subject": "Order", "predicate": "produces",
             "object": "SchedTask", "sources": ["Q1_a"]}], "clarifications": []},
    ])
    asyncio.run(agents.stage_input(ctx))
    asyncio.run(agents.stage_atomize(ctx))
    asyncio.run(agents.stage_terms(ctx))
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 4
    calls = {c["key"]: c for c in ws.read_status()["term_calls"]}
    assert calls["TermIdentification"]["status"] == "skip"
    saved = ws.read_json("axiom.json")
    assert [a["kind"] for a in saved["axioms"]] == ["object_property"]


def test_full_chain_custom_options_refinement_off(tmp_path):
    ws = Workspace("chain-no-refine", tmp_path)
    ctx = RunContext({
        "questions": [_q("Q1", "订单产生哪些排产任务？")], "mode": "custom",
        "options": {"refinement": False},
    }, ws)
    ctx.client.chat_json = AsyncMock(side_effect=[
        {"atoms": [{"text": "订单产生哪些排产任务？", "claRO": "42"}]},
        {"candidates": [
            {"name": "订单", "kind": "class", "from": "Q1_a"},
            {"name": "排产任务", "kind": "class", "from": "Q1_a"},
            {"name": "产生", "kind": "object_property", "from": "Q1_a"},
        ], "named_mentions": [{"text": "订单", "from": "Q1_a"}]},
        {"terms": [
            {"name": "订单", "kind": "class", "from": "Q1_a"},
            {"name": "排产任务", "kind": "class", "from": "Q1_a"},
            {"name": "产生", "kind": "object_property", "from": "Q1_a",
             "domain": "订单", "range": "排产任务"},
        ], "dropped": []},
        {"axioms": [
            {"kind": "object_property", "subject": "订单", "predicate": "产生",
             "object": "排产任务", "sources": ["Q1_a"]}], "clarifications": []},
    ])
    asyncio.run(agents.stage_input(ctx))
    asyncio.run(agents.stage_atomize(ctx))
    asyncio.run(agents.stage_terms(ctx))
    asyncio.run(agents.stage_axioms(ctx))
    assert ctx.client.chat_json.await_count == 4
    calls = {c["key"]: c for c in ws.read_status()["term_calls"]}
    assert calls["TermRefinement"]["status"] == "skip"
    refined = ws.read_json("cq_refined_terms.json")
    assert refined["named_mentions"] == [{"text": "订单", "from": "Q1_a"}]
    assert [c["local_name"] for c in refined["classes"]] == ["Class1", "Class2"]
    saved = ws.read_json("axiom.json")
    relation, = saved["axioms"]
    assert (relation["subject"], relation["predicate"], relation["object"]) == (
        "Class1", "Prop1", "Class2")


def test_full_chain_reuse_parent_run_without_model_calls(tmp_path):
    ws = Workspace("chain-reuse", tmp_path)
    q = _q("Q1", "订单可以产生哪些排产任务？")
    ws.write_json("atoms.json", {"atoms": [
        {"id": "Q1_a", "cq_id": "Q1", "text": "订单产生哪些排产任务？",
         "claRO": "42", "question_type": "domain"}], "warnings": []})
    ws.write_json("cq_terms.json", {"candidates": [
        {"name": "订单", "kind": "class", "from": "Q1_a"},
        {"name": "排产任务", "kind": "class", "from": "Q1_a"},
        {"name": "产生", "kind": "object_property", "from": "Q1_a"}],
        "named_mentions": []})
    ws.write_json("cq_identified_terms.json", {"terms": [
        {"name": "订单", "kind": "class", "from": "Q1_a"},
        {"name": "排产任务", "kind": "class", "from": "Q1_a"},
        {"name": "产生", "kind": "object_property", "from": "Q1_a",
         "domain": "订单", "range": "排产任务"}], "dropped": []})
    ws.write_json("cq_refined_terms.json", {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "sources": ["Q1_a"],
             "question_ids": ["Q1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [],
             "sources": ["Q1_a"], "question_ids": ["Q1"]}],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "sources": ["Q1_a"], "question_ids": ["Q1"],
             "description": ""}],
        "data_properties": [], "unbound_properties": [], "merges": [], "pruned": [],
        "named_mentions": [], "source_warnings": []})
    ws.write_json("axiom.json", {"raw": {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["Q1_a"]}], "clarifications": []}})
    ctx = RunContext({
        "questions": [q], "reuse": {"source_run_id": "parent-run"},
    }, ws)
    ctx.client.chat_json = AsyncMock()
    asyncio.run(agents.stage_input(ctx))
    asyncio.run(agents.stage_atomize(ctx))
    asyncio.run(agents.stage_terms(ctx))
    asyncio.run(agents.stage_axioms(ctx))
    ctx.client.chat_json.assert_not_called()
    stages = {s["key"]: s for s in ws.read_status()["stages"]}
    for key in ("atomize", "terms", "axioms"):
        assert stages[key]["reused_from"] == "parent-run", key
    saved = ws.read_json("axiom.json")
    assert saved["repair"] == {"triggered": False, "skipped": "reuse"}
    relation, = saved["axioms"]
    assert relation["subject"] == "Order" and relation["predicate"] == "produces"
    assert relation["question_ids"] == ["Q1"]
