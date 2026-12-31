"""冲突公理有界定位：单条反事实、最小冲突集（MUS）、预算/上限/异常降级。"""
from rdflib import Graph, OWL

from app import conflicts, tools

BASE = "https://example.org/demo#"


def _answer(*targets):
    classes = [{"local_name": "A", "label": "A"}]
    restrictions = []
    for index, target in enumerate(targets, 1):
        classes.append({"local_name": target, "label": target})
        restrictions.append({
            "axiom_id": f"ax-{index}", "subject": "A", "subject_label": "A",
            "predicate": "p", "predicate_label": "p", "object": target, "object_label": target,
            "property_kind": "object_property", "operator": "some", "value": None,
            "sources": ["CQ1"], "origin": "ai_inferred", "locked": False,
        })
    return {
        "classes": classes,
        "object_properties": [{"local_name": "p", "label": "p", "domain": "A", "range": "A"}],
        "data_properties": [], "relations": [], "subclasses": [], "disjoints": [],
        "equivalents": [], "subproperties": [], "inverses": [], "characteristics": [],
        "restrictions": restrictions,
    }


def _present(xml):
    graph = Graph().parse(data=xml, format="xml")
    return {str(obj).split("#")[-1] for _s, _p, obj in graph.triples((None, OWL.someValuesFrom, None))}


def _probe(condition, calls=None, result_override=None):
    def probe(xml, timeout):
        if calls is not None:
            calls.append(timeout)
        if result_override is not None:
            return result_override
        if condition(_present(xml)):
            return tools.check("hermit_consistency", "fail", "inconsistent", "冲突")
        return tools.check("hermit_consistency", "pass", "passed", "通过")
    return probe


def test_single_conflict_lists_both_candidates():
    answer = _answer("B", "C")
    result = conflicts.locate_conflicts(answer, BASE, _probe(lambda names: {"B", "C"} <= names),
                                        budget_s=45, max_probes=16, max_candidates=16)
    assert result["code"] == "inconsistent" and result["complete"] is True
    assert [row["text"] for row in result["candidates"]] == ["A ⊑ ∃p.B", "A ⊑ ∃p.C"]
    assert result["groups"] == []


def test_unrelated_entry_is_not_candidate():
    answer = _answer("B", "C", "D")
    result = conflicts.locate_conflicts(answer, BASE,
                                        _probe(lambda names: {"B", "C"} <= names),
                                        budget_s=45, max_probes=16, max_candidates=16)
    assert [row["text"] for row in result["candidates"]] == ["A ⊑ ∃p.B", "A ⊑ ∃p.C"]
    assert result["complete"] is True


def test_no_single_candidate_returns_minimal_conflict_group():
    answer = _answer("B", "C", "D")
    result = conflicts.locate_conflicts(
        answer, BASE, _probe(lambda names: len(names & {"B", "C", "D"}) >= 2),
        budget_s=45, max_probes=32, max_candidates=16)
    assert result["candidates"] == []
    assert result["complete"] is True
    assert len(result["groups"]) == 1
    group = result["groups"][0]
    assert group["group_id"] == "g-1"
    assert len(group["axioms"]) == 2
    assert {row["text"] for row in group["axioms"]} <= {"A ⊑ ∃p.B", "A ⊑ ∃p.C", "A ⊑ ∃p.D"}


def test_probe_cap_stops_and_marks_incomplete():
    answer = _answer("B", "C")
    calls = []
    result = conflicts.locate_conflicts(answer, BASE, _probe(lambda names: {"B", "C"} <= names, calls),
                                        budget_s=45, max_probes=1, max_candidates=16)
    assert len(calls) == 1
    assert result["complete"] is False
    assert "探测次数上限" in result["detail"]


def test_budget_exhaustion_marks_incomplete_without_continuing():
    answer = _answer("B", "C")
    ticks = iter([0.0, 0.0, 10.0, 50.0, 50.0, 50.0, 50.0])
    calls = []
    result = conflicts.locate_conflicts(answer, BASE, _probe(lambda names: {"B", "C"} <= names, calls),
                                        budget_s=45, max_probes=16, max_candidates=16,
                                        now=lambda: next(ticks, 100.0))
    assert result["complete"] is False
    assert "定位预算" in result["detail"]


def test_probe_timeout_passes_remaining_budget():
    answer = _answer("B", "C")
    calls = []
    conflicts.locate_conflicts(answer, BASE, _probe(lambda names: False, calls),
                               budget_s=45, max_probes=16, max_candidates=16)
    assert calls and all(0 < value <= 45 for value in calls)


def test_probe_error_degrades():
    answer = _answer("B", "C")
    result = conflicts.locate_conflicts(
        answer, BASE, _probe(None, result_override=tools.check("hermit_consistency", "error", "tool_unavailable", "不可用")),
        budget_s=45, max_probes=16, max_candidates=16)
    assert result["complete"] is False and result["candidates"] == [] and result["groups"] == []
    assert "探测不可用" in result["detail"]


def test_candidate_cap_truncates_and_marks_incomplete():
    answer = _answer("B", "C", "D")
    result = conflicts.locate_conflicts(answer, BASE, _probe(lambda names: False),
                                        budget_s=45, max_probes=16, max_candidates=2)
    assert result["complete"] is False
    assert "候选条目超过上限" in result["detail"]
    assert all("D" not in row["text"] for row in result["candidates"])


def test_no_constraint_entries_returns_unlocated_conflict():
    answer = {"classes": [{"local_name": "A", "label": "A"}], "restrictions": [],
              "relations": [], "subclasses": [], "disjoints": [], "equivalents": [],
              "subproperties": [], "inverses": [], "characteristics": []}
    result = conflicts.locate_conflicts(answer, BASE, _probe(lambda names: True))
    assert result["complete"] is False and result["candidates"] == [] and result["groups"] == []
    assert "不含可人工排除的约束公理" in result["detail"]


def test_always_conflicting_nonconstraint_has_no_group():
    answer = _answer("B")
    result = conflicts.locate_conflicts(answer, BASE, _probe(lambda names: True),
                                        budget_s=45, max_probes=16, max_candidates=16)
    assert result["candidates"] == [] and result["groups"] == []
    assert result["complete"] is True and "未定位到" in result["detail"]
