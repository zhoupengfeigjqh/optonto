"""约束条目签名、确定性文本与按签名过滤（纯函数）。"""
from app import exclusions


def _answer():
    return {
        "classes": [{"local_name": "Order", "label": "订单"}],
        "object_properties": [{"local_name": "produces", "label": "产生"}],
        "data_properties": [{"local_name": "amount", "label": "金额"}],
        "relations": [
            {"subject": "Order", "subject_label": "订单", "predicate": "produces",
             "predicate_label": "产生", "object": "Task", "object_label": "任务",
             "cardinality": "required", "max_cardinality": 1, "axiom_id": "ax-1",
             "sources": ["CQ1"], "origin": "ai_inferred", "locked": False, "rule_id": None},
            {"subject": "Order", "subject_label": "订单", "predicate": "produces",
             "predicate_label": "产生", "object": "Task", "object_label": "任务",
             "cardinality": "optional", "axiom_id": "ax-2", "sources": ["CQ1"]},
        ],
        "restrictions": [
            {"axiom_id": "ax-3", "subject": "Order", "subject_label": "订单",
             "predicate": "produces", "predicate_label": "产生", "object": "Task",
             "object_label": "任务", "property_kind": "object_property",
             "operator": "some", "value": None, "sources": ["CQ1"],
             "origin": "user_confirmed", "locked": True},
        ],
        "subclasses": [
            {"sub": "Order", "sup": "Task", "axiom_id": "ax-4", "sources": ["CQ1"]},
        ],
        "disjoints": [
            {"subject": "Order", "object": "Task", "axiom_id": "ax-5", "sources": ["CQ2"]},
        ],
        "equivalents": [
            {"subject": "Order", "object": "Task", "axiom_id": "ax-6", "sources": []},
        ],
        "subproperties": [
            {"subject": "produces", "object": "produces", "axiom_id": "ax-7", "sources": []},
        ],
        "inverses": [
            {"subject": "produces", "object": "produces", "axiom_id": "ax-8", "sources": []},
        ],
        "characteristics": [
            {"subject": "produces", "object": "Transitive", "axiom_id": "ax-9", "sources": []},
        ],
    }


def test_signature_stable_ignores_index_labels_and_sources():
    first = _answer()
    second = _answer()
    for row in second["relations"]:
        row["axiom_id"] = "other-id"
        row["subject_label"] = "改动后的标签"
        row["sources"] = ["CQ999"]
    sig_first = exclusions.signature_of("relation", first["relations"][0])
    sig_second = exclusions.signature_of("relation", second["relations"][0])
    assert sig_first == sig_second
    assert len(sig_first) == 16 and int(sig_first, 16) >= 0


def test_relation_required_and_max_is_one_unit():
    answer = _answer()
    entries = [e for e in exclusions.constraint_entries(answer) if e["kind"] == "relation"]
    # 仅 required/forbidden 或带 max_cardinality 的关系条目入选；optional 且无上限的关系不入选
    assert len(entries) == 1
    assert "∃" in entries[0]["text"] and "≤1" in entries[0]["text"]


def test_declarations_not_enumerable_and_order_fixed():
    entries = exclusions.constraint_entries(_answer())
    kinds = [e["kind"] for e in entries]
    assert kinds == ["relation", "restriction", "subclass", "disjoint", "equivalent",
                     "subproperty", "inverse", "characteristic"]
    assert all(e["kind"] not in ("class", "object_property", "data_property") for e in entries)


def test_remove_by_signature_only_removes_target_and_keeps_original():
    answer = _answer()
    target = exclusions.signature_of("restriction", answer["restrictions"][0])
    before = __import__("json").dumps(answer, sort_keys=True, ensure_ascii=False)
    reduced, matched = exclusions.remove_by_signatures(answer, {target})
    assert matched == {target}
    assert reduced["restrictions"] == []
    assert len(reduced["relations"]) == 2 and len(reduced["disjoints"]) == 1
    assert __import__("json").dumps(answer, sort_keys=True, ensure_ascii=False) == before


def test_lock_and_origin_defaults():
    answer = {"relations": [{"subject": "A", "predicate": "p", "object": "B",
                             "cardinality": "required"}]}
    entry = exclusions.constraint_entries(answer)[0]
    assert entry["locked"] is False
    assert entry["origin"] == "ai_inferred"
    assert entry["sources"] == []


def test_axiom_signature_matches_answer_entry():
    answer = _answer()
    answer_sig = exclusions.signature_of("relation", answer["relations"][0])
    axiom_sig = exclusions.signature_of_axiom({
        "kind": "object_property", "subject": "Order", "predicate": "produces",
        "object": "Task", "cardinality": "required", "max_cardinality": 1,
    })
    assert axiom_sig == answer_sig
    assert exclusions.signature_of_axiom({"kind": "class", "subject": "Order"}) is None
