"""统一事后动作与报告同源：exclude_axiom / decide / edit_question 与诊断分离。"""
import contract
from app import actions, report

BASE = "https://example.org/demo#"


def test_exclude_action_lists_signatures_and_never_chooses():
    conflict = {"code": "inconsistent", "complete": True, "detail": "已定位 1 条可解除冲突的单条公理",
                "candidates": [{"signature": "sig-a", "text": "A ⊑ ∃p.B"}], "groups": []}
    result = actions.build_actions(conflict=conflict)
    assert [a["kind"] for a in result] == ["exclude_axiom"]
    action = result[0]
    assert action["signatures"] == ["sig-a"]
    assert "系统不会替用户选择" in action["detail"]
    assert set(action) <= {"action_id", "kind", "title", "detail", "signatures"}


def test_unlocated_conflict_action_mentions_alternative_path():
    conflict = {"code": "inconsistent", "complete": False, "detail": "已用完 45 秒定位预算",
                "candidates": [], "groups": []}
    action = actions.build_actions(conflict=conflict)[0]
    assert action["signatures"] == []
    assert "编辑原问题或重新生成" in action["detail"]
    assert "45 秒定位预算" in action["detail"]


def test_decide_actions_follow_review_pending_only():
    items = [{"id": "Q1", "rules": [
        {"rule_id": "card-1", "question": "每个订单都必须至少关联一个任务吗？",
         "status": "pending", "priority": "required", "decision": None},
        {"rule_id": "card-2", "question": "已确认规则", "status": "decided", "priority": "required",
         "decision": "required"},
        {"rule_id": "card-3", "question": "被排除公理关联规则", "status": "excluded",
         "priority": "required", "decision": None},
        {"rule_id": "card-4", "question": "可选项", "status": "pending", "priority": "optional"},
    ]}]
    result = actions.build_actions(question_items=items)
    assert [a["kind"] for a in result] == ["decide"]
    assert result[0]["rule_id"] == "card-1" and result[0]["detail"].startswith("每个订单")


def test_edit_question_action_shares_suggestion_constant():
    error = {"code": "specification_cq", "message": "阻断",
             "details": [{"cq_id": "Q1", "suggestion": actions.SPECIFICATION_SUGGESTION}]}
    result = actions.build_actions(error=error)
    assert len(result) == 1
    action = result[0]
    assert action["kind"] == "edit_question"
    assert action["question_ids"] == ["Q1"]
    assert action["detail"] == actions.SPECIFICATION_SUGGESTION


def test_report_renders_actions_only_in_unresolved_and_diagnostics_separately():
    question = {"id": "Q1", "text": "订单产生任务", "pending_items": ["待确认问题"],
                "coverage": {"state": "missing", "summary": "覆盖不足"},
                "effective_tests": {"state": "failed", "summary": "1 条测试失败"}}
    check_rows = [{"tool": "oops_scan", "kind": "fail", "code": "oops_pitfalls", "summary": "1 项严重陷阱"}]
    md = report.build_report_markdown(
        run_id="r1", status="succeeded", delivery={"delivery_status": "pending_review", "conclusion": "待复核",
                                                   "flags": []},
        error=None, stages=[], question_items=[question], checks=check_rows, derived={},
        corrections=[], provider="online", model="m", mode="standard", base_uri=BASE, aux=None,
        actions=[{"action_id": "decide:x", "kind": "decide", "title": "确认待定规则", "detail": "动作详情"}],
        exclusions=[{"signature": "s1", "text": "A ⊑ ∃p.B", "reason": "other", "note": "说明",
                     "source_run_id": "run-0", "applied": False}],
    )
    unresolved = md.split("## 未决问题与下一步")[1].split("## 诊断信息")[0]
    diagnostics = md.split("## 诊断信息")[1]
    assert "确认待定规则：动作详情" in unresolved
    assert "覆盖不足" not in unresolved and "待确认问题" not in unresolved
    assert "覆盖不足" in diagnostics and "1 条测试失败" in diagnostics and "OOPS! 陷阱未通过" in diagnostics
    assert "未命中（未应用）" in md and "原因：其他" in md and "说明" in md


def test_specification_suggestion_single_definition():
    import pathlib
    root = pathlib.Path(__file__).resolve().parent
    hits = []
    for path in root.glob("*.py"):
        if path.name.startswith("test_"):
            continue
        if any(line.startswith("SPECIFICATION_SUGGESTION =")
               for line in path.read_text(encoding="utf-8").splitlines()):
            hits.append(path.name)
    assert hits == ["actions.py"]
