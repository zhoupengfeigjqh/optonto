"""公理构建模块校验矩阵与健壮性测试：全 kind 分支、限制证据、重复关系合并、异常决定与随机输入。"""
import json
import random

import pytest
from rdflib import OWL

import contract
from app import axioms, compiler, reviews
from app.answer import normalize_answer


def _question(qid, text):
    return {"id": qid, "original_id": qid, "line": 1, "text": text,
            "fingerprint": contract.question_fingerprint(text)}


def _atoms(questions):
    return [{"id": f"{q['id']}_a", "cq_id": q["id"], "text": q["text"],
             "claRO": "T2", "question_type": "domain"} for q in questions]


def _matrix_questions():
    return [
        _question("CQ1", "订单存在排产任务"),
        _question("CQ2", "订单最多只能产生一个排产任务"),
        _question("CQ3", "订单有且仅有一个排产任务"),
        _question("CQ4", "订单只能关联排产任务"),
        _question("CQ5", "订单必须有订单编号"),
        _question("CQ6", "订单必须至少产生两个排产任务"),
        _question("CQ7", "采购单必须至少关联一个任务"),
        _question("CQ8", "订单最多只能关联一个任务"),
    ]


def _matrix_terms():
    qids = ["CQ1", "CQ2", "CQ3", "CQ4", "CQ5", "CQ6", "CQ7", "CQ8"]
    return {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": ["采购单"], "question_ids": qids},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": ["任务"], "question_ids": qids},
            {"local_name": "Device", "label": "设备", "aliases": ["装置"], "question_ids": qids},
            {"local_name": "UrgentOrder", "label": "加急订单", "aliases": ["急单"], "question_ids": qids},
            {"local_name": "StandardOrder", "label": "标准订单", "aliases": [], "question_ids": qids},
            {"local_name": "ProductionOrder", "label": "生产订单", "aliases": [], "question_ids": qids},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": ["生产"], "domain": "Order",
             "range": "SchedTask", "question_ids": ["CQ1", "CQ2", "CQ3", "CQ4", "CQ5", "CQ6"]},
            {"local_name": "relates", "label": "关联", "aliases": ["联系"], "domain": "Order",
             "range": "SchedTask", "question_ids": qids},
            {"local_name": "hasOutput", "label": "有产出", "aliases": [], "domain": "Order",
             "range": "SchedTask", "question_ids": qids},
            {"local_name": "producedBy", "label": "被产生", "aliases": [], "domain": "SchedTask",
             "range": "Order", "question_ids": qids},
            {"local_name": "uses", "label": "使用", "aliases": [], "domain": "Order",
             "range": "Device", "question_ids": ["CQ1", "CQ2"]},
        ],
        "data_properties": [
            {"local_name": "orderNo", "label": "订单编号", "aliases": ["单号"], "domain": "Order",
             "range": "xsd:string", "question_ids": qids},
            {"local_name": "createdAt", "label": "创建时间", "aliases": [], "domain": "Order",
             "range": "xsd:dateTime", "question_ids": qids},
            {"local_name": "priority", "label": "优先级", "aliases": ["优先等级"], "domain": "Order",
             "range": "xsd:integer", "question_ids": qids},
        ],
        "merges": [], "pruned": [], "named_mentions": [],
    }


def _derive(raw, questions, terms, decisions=None):
    return axioms.derive_axioms(raw, terms, _atoms(questions), questions, decisions or [])


def test_axiom_kind_validation_matrix():
    questions = _matrix_questions()
    terms = _matrix_terms()
    valid = [
        {"kind": "subclass", "subject": "UrgentOrder", "object": "Order", "sources": ["CQ1"]},
        {"kind": "data_property", "subject": " 采购单 ", "subject_property": "单号", "sources": ["CQ1_a"]},
        {"kind": "disjoint", "subject": "加急订单", "object": "标准订单", "sources": ["CQ1_a"]},
        {"kind": "equivalent", "subject": "ProductionOrder", "object": "Order", "sources": ["CQ1_a"]},
        {"kind": "subproperty", "property": "hasOutput", "super_property": "produces", "sources": ["CQ1_a"]},
        {"kind": "inverse", "property": "produces", "inverse_property": "producedBy", "sources": ["CQ1_a"]},
        {"kind": "characteristic", "property": "produces", "characteristic": "owl:TransitiveProperty",
         "sources": ["CQ1_a"]},
        {"kind": "characteristic", "property": "orderNo", "characteristic": "functional", "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "采购单", "property": "relates", "object": "任务",
         "restriction": "至少", "count": "一", "sources": ["CQ7_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "createdAt", "object": "xsd:date",
         "operator": "min", "value": 0, "sources": ["CQ5_a"]},
        {"kind": "object_property", "subject": "采购单", "predicate": "生产", "object": "任务",
         "sources": ["CQ7_a"]},
        {"kind": "data_property", "subject": "Order", "predicate": "orderNo", "sources": ["CQ5_a"]},
    ]
    invalid = [
        ("unresolved_term", {"kind": "subclass", "subject": "Ghost", "object": "Order", "sources": ["CQ1_a"]}),
        ("self_reference", {"kind": "subclass", "subject": "Order", "object": "Order", "sources": ["CQ1_a"]}),
        ("domain_range_mismatch", {"kind": "data_property", "subject": "SchedTask",
                                   "predicate": "orderNo", "sources": ["CQ1_a"]}),
        ("unresolved_term", {"kind": "data_property", "subject": "Order",
                             "predicate": "missing", "sources": ["CQ1_a"]}),
        ("unresolved_term", {"kind": "disjoint", "subject": "Order", "object": "Ghost", "sources": ["CQ1_a"]}),
        ("self_reference", {"kind": "disjoint", "subject": "Order", "object": "Order", "sources": ["CQ1_a"]}),
        ("self_reference", {"kind": "equivalent", "subject": "Order", "object": "Order", "sources": ["CQ1_a"]}),
        ("unresolved_term", {"kind": "subproperty", "subject": "Ghost",
                             "object": "produces", "sources": ["CQ1_a"]}),
        ("missing_property", {"kind": "subproperty", "subject": "produces",
                              "object": "newGeneral", "sources": ["CQ1_a"]}),
        ("self_reference", {"kind": "subproperty", "subject": "produces",
                            "object": "produces", "sources": ["CQ1_a"]}),
        ("unresolved_term", {"kind": "inverse", "subject": "Ghost", "object": "produces", "sources": ["CQ1_a"]}),
        ("missing_property", {"kind": "inverse", "subject": "produces",
                              "object": "newInverse", "sources": ["CQ1_a"]}),
        ("self_reference", {"kind": "inverse", "subject": "produces",
                            "object": "produces", "sources": ["CQ1_a"]}),
        ("invalid_characteristic", {"kind": "characteristic", "subject": "produces",
                                    "object": "Bogus", "sources": ["CQ1_a"]}),
        ("invalid_characteristic", {"kind": "characteristic", "subject": "orderNo",
                                    "object": "TransitiveProperty", "sources": ["CQ1_a"]}),
        ("unresolved_term", {"kind": "characteristic", "subject": "Ghost",
                             "object": "FunctionalProperty", "sources": ["CQ1_a"]}),
        ("unresolved_term", {"kind": "restriction", "subject": "Ghost", "predicate": "produces",
                             "object": "SchedTask", "operator": "some", "sources": ["CQ1_a"]}),
        ("invalid_restriction", {"kind": "restriction", "subject": "Order", "predicate": "produces",
                                 "object": "SchedTask", "operator": "bogus", "sources": ["CQ1_a"]}),
        ("unresolved_term", {"kind": "restriction", "subject": "Order", "predicate": "missing",
                             "object": "SchedTask", "operator": "some", "sources": ["CQ1_a"]}),
        ("invalid_restriction", {"kind": "restriction", "subject": "Order", "predicate": "produces",
                                 "object": "Device", "operator": "some", "sources": ["CQ1_a"]}),
        ("invalid_restriction", {"kind": "restriction", "subject": "Order", "predicate": "orderNo",
                                 "object": "xsd:integer", "operator": "min", "value": 1, "sources": ["CQ1_a"]}),
        ("invalid_restriction", {"kind": "restriction", "subject": "Order", "predicate": "produces",
                                 "object": "SchedTask", "operator": "min", "value": -1, "sources": ["CQ1_a"]}),
        ("invalid_restriction", {"kind": "restriction", "subject": "Order", "predicate": "produces",
                                 "object": "SchedTask", "operator": "max", "value": "两个半",
                                 "sources": ["CQ1_a"]}),
        ("unresolved_term", {"kind": "object_property", "subject": "Ghost", "predicate": "produces",
                             "object": "SchedTask", "sources": ["CQ1_a"]}),
        ("unresolved_term", {"kind": "object_property", "subject": "Order", "predicate": "missing",
                             "object": "SchedTask", "sources": ["CQ1_a"]}),
        ("unresolved_term", {"kind": "object_property", "subject": "Order", "predicate": "produces",
                             "object": "Ghost", "sources": ["CQ1_a"]}),
        ("domain_range_mismatch", {"kind": "object_property", "subject": "Order",
                                   "predicate": "produces", "object": "Device", "sources": ["CQ1_a"]}),
        ("unknown_source", {"kind": "object_property", "subject": "Order", "predicate": "produces",
                            "object": "SchedTask", "sources": ["CQ1_a", "ghost"]}),
        ("ambiguous_source", {"kind": "object_property", "subject": "Order",
                              "predicate": "uses", "object": "Device"}),
        ("unknown_kind", {"kind": "causal", "subject": "Order", "predicate": "produces",
                          "object": "SchedTask", "sources": ["CQ1_a"]}),
        ("not_object", "bad-item"),
    ]
    good_clarification = {"question": "确认订单关联排产任务？", "sources": ["CQ1_a"],
                          "proposal": {"subject": "Order", "predicate": "relates", "object": "SchedTask"}}
    bad_clarifications = [
        ("not_object", "bad-clarification"),
        ("empty_clarification", {"question": "", "sources": ["CQ1_a"]}),
        ("unknown_source", {"question": "未知来源", "sources": ["ghost"]}),
        ("ambiguous_source", {"question": "无来源"}),
        ("unresolved_proposal", {"question": "无法对齐", "sources": ["CQ1_a"],
                                 "proposal": {"subject": "Ghost", "predicate": "produces",
                                              "object": "SchedTask"}}),
    ]
    raw = {"axioms": valid + [row for _, row in invalid],
           "clarifications": [good_clarification] + [row for _, row in bad_clarifications]}
    derived = _derive(raw, questions, terms)

    discarded_by_raw = {id(row["raw"]): row for row in derived["discarded"]}
    for row in valid:
        assert id(row) not in discarded_by_raw, row
    for reason, row in invalid + bad_clarifications:
        dropped = discarded_by_raw.get(id(row))
        assert dropped and dropped["reason"] == reason and dropped["detail"], (reason, dropped)
    assert id(good_clarification) not in discarded_by_raw

    kinds = {a["kind"] for a in derived["axioms"]}
    assert kinds == {"subclass", "data_property", "disjoint", "equivalent", "subproperty",
                     "inverse", "characteristic", "restriction", "object_property"}
    subclass = next(a for a in derived["axioms"]
                    if a["kind"] == "subclass" and a["object"] == "Order")
    assert subclass["sources"] == ["CQ1"] and subclass["question_ids"] == ["CQ1"]
    alias_data = next(a for a in derived["axioms"]
                      if a["kind"] == "data_property" and a["predicate"] == "orderNo")
    assert alias_data["subject"] == "Order"
    alias_restriction = next(a for a in derived["axioms"]
                             if a["kind"] == "restriction" and a["predicate"] == "relates")
    assert (alias_restriction["operator"], alias_restriction["value"]) == ("min", 1)
    assert alias_restriction["origin"] == "user_question" and alias_restriction["locked"] is True
    pending_data_restriction = next(
        r for r in derived["rules"] if (r.get("proposal") or {}).get("predicate") == "createdAt")
    assert pending_data_restriction["operator"] == "min" and pending_data_restriction["value"] == 0
    clarification = next(r for r in derived["rules"] if r["question"] == "确认订单关联排产任务？")
    assert clarification["proposal"]["predicate"] == "relates"


def test_restriction_alias_evidence_and_operator_precision():
    questions = [
        _question("Q1", "采购单必须至少关联一个任务"),
        _question("Q2", "订单最多只能产生一个排产任务"),
        _question("Q3", "订单只能产生一个排产任务"),
        _question("Q4", "订单有且仅有一个排产任务"),
        _question("Q5", "订单只能产生排产任务"),
        _question("Q6", "订单最多只能关联一个任务"),
    ]
    terms = _matrix_terms()
    terms["object_properties"][0]["question_ids"] = ["Q2", "Q3", "Q4", "Q5"]
    terms["object_properties"][1]["question_ids"] = ["Q1", "Q6"]
    base = {"kind": "restriction", "subject": "Order", "predicate": "produces",
            "object": "SchedTask"}
    rows = [
        {**base, "predicate": "relates", "operator": "min", "value": 1, "sources": ["Q1_a"]},
        {**base, "operator": "max", "value": 1, "sources": ["Q2_a"]},
        {**base, "operator": "exactly", "value": 1, "sources": ["Q2_a"]},
        {**base, "operator": "max", "value": 1, "sources": ["Q3_a"]},
        {**base, "operator": "exactly", "value": 1, "sources": ["Q3_a"]},
        {**base, "operator": "exactly", "value": 1, "sources": ["Q4_a"]},
        {**base, "operator": "only", "sources": ["Q5_a"]},
        {**base, "operator": "only", "sources": ["Q2_a"]},
        {**base, "predicate": "relates", "object": "SchedTask", "operator": "only", "sources": ["Q6_a"]},
    ]
    derived = _derive({"axioms": rows}, questions, terms)
    explicit = [a for a in derived["axioms"] if a["kind"] == "restriction"]
    explicit_keys = {(tuple(a["question_ids"]), a["predicate"], a["operator"]) for a in explicit}
    assert (("Q1",), "relates", "min") in explicit_keys
    assert (("Q2", "Q3"), "produces", "max") in explicit_keys
    assert (("Q4",), "produces", "exactly") in explicit_keys
    assert (("Q5",), "produces", "only") in explicit_keys
    # “最多只能产生一个/只能产生一个”不能作为 exactly 或 only 的明确依据
    assert not any(a["operator"] == "exactly" and "Q2" in a["question_ids"] for a in explicit)
    assert not any(a["operator"] == "only" and "Q2" in a["question_ids"] for a in explicit)
    assert not any(a["operator"] == "exactly" and "Q3" in a["question_ids"] for a in explicit)
    assert not any(a["operator"] == "only" and "Q6" in a["question_ids"] for a in explicit)
    pending = {}
    for rule in derived["rules"]:
        proposal = rule.get("proposal") or {}
        if proposal.get("kind") == "restriction":
            pending.setdefault(rule["question_id"], set()).add(rule["operator"])
    assert pending["Q2"] == {"exactly", "only"}
    assert pending["Q3"] == {"exactly"}
    assert pending["Q6"] == {"only"}


def test_duplicate_relations_merge_and_preserve_constraints():
    questions = [
        _question("Q1", "订单必须产生排产任务"),
        _question("Q2", "订单最多只能产生一个排产任务"),
        _question("Q3", "订单禁止使用设备"),
        _question("Q4", "订单可以产生排产任务"),
    ]
    terms = {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "question_ids": ["Q1", "Q2", "Q3", "Q4"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "question_ids": ["Q1", "Q2", "Q4"]},
            {"local_name": "Device", "label": "设备", "aliases": [], "question_ids": ["Q3"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "question_ids": ["Q1", "Q2", "Q4"]},
            {"local_name": "uses", "label": "使用", "aliases": [], "domain": "Order",
             "range": "Device", "question_ids": ["Q3"]},
        ],
        "data_properties": [],
    }
    produce = {"kind": "object_property", "subject": "Order", "predicate": "produces", "object": "SchedTask"}
    use = {"kind": "object_property", "subject": "Order", "predicate": "uses", "object": "Device"}
    raw = {"axioms": [
        {**produce, "sources": ["Q1_a"]},
        {**produce, "sources": ["Q2_a"]},
        {**use, "sources": ["Q3_a"]},
        {**use, "sources": ["Q4_a"]},
    ]}
    derived = _derive(raw, questions, terms)
    relations = [a for a in derived["axioms"] if a["kind"] == "object_property"]
    assert len(relations) == 2
    merged_produce = next(a for a in relations if a["predicate"] == "produces")
    assert merged_produce["cardinality"] == "required"
    assert merged_produce.get("max_cardinality") == 1
    assert merged_produce["sources"] == ["Q1_a", "Q2_a"]
    assert merged_produce["question_ids"] == ["Q1", "Q2"]
    assert merged_produce["origin"] == "user_question" and merged_produce["rule_id"] is None
    merged_use = next(a for a in relations if a["predicate"] == "uses")
    assert merged_use["cardinality"] == "forbidden"
    assert "max_cardinality" not in merged_use
    assert merged_use["sources"] == ["Q3_a", "Q4_a"]
    assert not any(r["kind"] == "cardinality" for r in derived["rules"])

    answer = normalize_answer(None, terms, derived, questions)
    assert len(answer["relations"]) == 2
    locked = axioms.mandatory_constraints(answer, derived["rules"])
    assert ("Order", "produces", "SchedTask", "required") in locked
    assert ("upper", "Order", "produces", "SchedTask", 1) in locked
    assert ("Order", "uses", "Device", "forbidden") in locked
    assert not any(item[:4] == ("Order", "produces", "SchedTask", "optional") for item in locked)
    graph = compiler.compile_graph(answer, "https://example.org/order#")
    assert {str(value) for value in graph.objects(None, OWL.maxCardinality)} == {"0", "1"}

    # 反向顺序（可选上限在前、强制在后）也应升级为一条强制 + 上限关系
    reverse_raw = {"axioms": [{**produce, "sources": ["Q2_a"]}, {**produce, "sources": ["Q1_a"]}]}
    reverse = _derive(reverse_raw, questions[:2], terms)
    reverse_rel, = [a for a in reverse["axioms"] if a["kind"] == "object_property"]
    assert reverse_rel["cardinality"] == "required"
    assert reverse_rel.get("max_cardinality") == 1
    assert reverse_rel["sources"] == ["Q2_a", "Q1_a"]
    assert reverse_rel["question_ids"] == ["Q2", "Q1"]
    assert not any(r["kind"] == "cardinality" for r in reverse["rules"])


def test_malformed_decisions_are_ignored_and_valid_decision_applies():
    q = _question("Q1", "订单产生排产任务吗？")
    terms = _matrix_terms()
    raw = {"clarifications": [
        {"question": "订单产生排产任务吗？", "sources": ["Q1_a"],
         "proposal": {"subject": "Order", "predicate": "produces", "object": "SchedTask"}}]}
    base = _derive(raw, [q], terms)
    rule = next(r for r in base["rules"] if r["question"] == "订单产生排产任务吗？")
    garbage = [
        None, "x", 3, [],
        {"question_id": "Q1"},
        {"question_id": "Q1", "question_fingerprint": q["fingerprint"]},
        {"question_id": "Q1", "question_fingerprint": q["fingerprint"], "rule_id": ""},
        {"question_id": "Q1", "question_fingerprint": q["fingerprint"], "rule_id": "r",
         "review_rule": "bad"},
        {"question_id": "Q1", "question_fingerprint": q["fingerprint"], "rule_id": "r",
         "review_rule": {"rule_id": "r", "question_id": "Q1", "target": {}}},
    ]
    derived = _derive(raw, [q], terms, decisions=garbage)
    assert not derived["axioms"] and not derived["changes"]
    assert next(r for r in derived["rules"] if r["rule_id"] == rule["rule_id"])["status"] == "pending"

    # 决定本身有效但 review_rule 不完整：不覆盖当前规则定义，决定仍按当前规则生效
    incomplete = {"rule_id": rule["rule_id"], "question_id": "Q1"}
    decision = [{"rule_id": rule["rule_id"], "question_id": "Q1",
                 "question_fingerprint": q["fingerprint"], "choice": "confirm",
                 "review_rule": incomplete}]
    applied = _derive(raw, [q], terms, decisions=decision)
    assert applied["axioms"] and applied["axioms"][0]["origin"] == "user_confirmed"
    assert applied["axioms"][0]["locked"] is True
    assert next(r for r in applied["rules"]
                if r["rule_id"] == rule["rule_id"])["status"] == "decided"

    # 非对象决定、错误指纹与错误选项不产生副作用
    bad_choice = [{"rule_id": rule["rule_id"], "question_id": "Q1",
                   "question_fingerprint": q["fingerprint"], "choice": "bogus"}]
    untouched = _derive(raw, [q], terms, decisions=bad_choice)
    assert not untouched["axioms"]
    assert next(r for r in untouched["rules"]
                if r["rule_id"] == rule["rule_id"])["status"] == "pending"


def test_randomized_inputs_preserve_invariants():
    questions = _matrix_questions()
    terms = _matrix_terms()
    atoms = _atoms(questions)
    rng = random.Random(20261228)
    allowed_kinds = {"object_property", "data_property", "subclass", "disjoint", "equivalent",
                     "subproperty", "inverse", "characteristic", "restriction"}
    allowed_reasons = {
        "not_object", "unknown_kind", "unresolved_term", "self_reference", "domain_range_mismatch",
        "missing_property", "invalid_characteristic", "invalid_restriction", "ambiguous_source",
        "empty_clarification", "unresolved_proposal", "unknown_source",
    }
    refs = ["Order", "订单", "采购单", "SchedTask", "排产任务", "任务", "Device", "设备",
            "produces", "产生", "relates", "关联", "orderNo", "订单编号", "hasOutput", "Ghost", None]
    kinds = list(allowed_kinds) + ["causal", None]
    ops = ["some", "only", "min", "max", "exactly", "存在", "至少", "bogus", None]
    values = [0, 1, 2, -1, "1", "两", "十二", "两个半", True, None]
    sources_pool = [["CQ1_a"], ["CQ7_a"], ["CQ1"], ["CQ2"], [], ["ghost"], None, ["CQ1_a", "ghost"]]
    seen_reasons = set()
    for iteration in range(400):
        rows = []
        for _ in range(rng.randint(0, 7)):
            if rng.random() < 0.08:
                rows.append(rng.choice(["x", None, 3, []]))
                continue
            row = {"kind": rng.choice(kinds), "subject": rng.choice(refs),
                   "predicate": rng.choice(refs), "object": rng.choice(refs),
                   "operator": rng.choice(ops), "value": rng.choice(values)}
            if rng.random() < 0.9:
                row["sources"] = rng.choice(sources_pool)
            rows.append(row)
        clarifications = []
        for _ in range(rng.randint(0, 3)):
            if rng.random() < 0.1:
                clarifications.append(rng.choice(["x", None, 3]))
                continue
            item = {"question": rng.choice(["确认吗？", "", None]), "sources": rng.choice(sources_pool)}
            if rng.random() < 0.4:
                item["proposal"] = rng.choice([
                    None, "x", {"subject": rng.choice(refs), "predicate": rng.choice(refs),
                                "object": rng.choice(refs)}])
            clarifications.append(item)
        raw = {"axioms": rows, "clarifications": clarifications}
        decisions = [] if rng.random() > 0.2 else [rng.choice([None, "x", {}, {"rule_id": "r"}])]
        derived = axioms.derive_axioms(raw, terms, atoms, questions, decisions)
        json.dumps(derived, ensure_ascii=False)
        ids = [a["axiom_id"] for a in derived["axioms"]]
        assert len(ids) == len(set(ids))
        assert all(a["kind"] in allowed_kinds for a in derived["axioms"])
        assert all(isinstance(a["sources"], list) and all(isinstance(s, str) for s in a["sources"])
                   for a in derived["axioms"])
        assert all(set(a["question_ids"]) <= {q["id"] for q in questions}
                   for a in derived["axioms"])
        rule_ids = [r["rule_id"] for r in derived["rules"]]
        assert len(rule_ids) == len(set(rule_ids))
        for row in derived["discarded"]:
            assert row["reason"] in allowed_reasons and row["detail"]
            assert isinstance(row["sources"], list)
            seen_reasons.add(row["reason"])
        assert "conflicts" not in derived
        if iteration % 20 == 0:
            answer = normalize_answer(None, terms, derived, questions)
            assert {"classes", "relations", "restrictions", "subclasses"} <= set(answer)
            again = axioms.derive_axioms(raw, terms, atoms, questions, decisions)
            assert json.dumps(derived, ensure_ascii=False) == json.dumps(again, ensure_ascii=False)
    assert {"not_object", "unknown_kind", "unresolved_term", "unknown_source"} <= seen_reasons
