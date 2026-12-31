"""统一事后动作构建（终态快照、报告与前端未决项的唯一来源）与 specification 修改建议。"""
from __future__ import annotations

import contract

SPECIFICATION_SUGGESTION = (
    "该问题询问的是建模或表达方案，不是领域事实。"
    "请改写为领域问题（询问事物类型、关系、属性或取值），或删除该问题后重新生成。"
)

EXCLUDE_TITLE = "排除冲突公理并生成新稿"
DECIDE_TITLE = "确认待定规则"
EDIT_QUESTION_TITLE = "修改 specification 问题"


def _conflict_signatures(conflict: dict) -> list[str]:
    signatures: list[str] = []
    for row in conflict.get("candidates") or []:
        sig = str(row.get("signature") or "")
        if sig and sig not in signatures:
            signatures.append(sig)
    for group in conflict.get("groups") or []:
        for row in group.get("axioms") or []:
            sig = str(row.get("signature") or "")
            if sig and sig not in signatures:
                signatures.append(sig)
    return signatures


def _exclude_action(conflict: dict) -> dict:
    signatures = _conflict_signatures(conflict)
    detail_text = str(conflict.get("detail") or "").strip()
    if signatures:
        detail = (f"检测到 HermiT 逻辑冲突（{detail_text or '已定位候选'}）。可在业务复核中人工排除以下公理后生成新稿；"
                  "系统不会替用户选择。")
    else:
        detail = ("检测到 HermiT 逻辑冲突，但未能定位可人工排除的约束公理"
                  + (f"：{detail_text}" if detail_text else "")
                  + "。可尝试编辑原问题或重新生成；系统不会替用户选择。")
    return {
        "action_id": "exclude_axiom", "kind": "exclude_axiom",
        "title": EXCLUDE_TITLE, "detail": detail, "signatures": signatures,
    }


def build_actions(*, conflict: dict | None = None, question_items: list[dict] | None = None,
                  error: dict | None = None) -> list[dict]:
    """由冲突定位、逐题规则与失败错误构建用户可操作动作（诊断不生成动作）。"""
    actions: list[dict] = []
    if isinstance(conflict, dict):
        actions.append(_exclude_action(conflict))
    seen: set[str] = set()
    for question in question_items or []:
        for rule in question.get("rules") or []:
            if not contract.review_pending(rule):
                continue
            rule_id = str(rule.get("rule_id") or "").strip()
            if not rule_id or rule_id in seen:
                continue
            seen.add(rule_id)
            actions.append({
                "action_id": f"decide:{rule_id}", "kind": "decide",
                "title": DECIDE_TITLE,
                "detail": str(rule.get("question") or "待确认的业务规则").strip(),
                "rule_id": rule_id,
            })
    if isinstance(error, dict) and error.get("code") == "specification_cq":
        question_ids = list(dict.fromkeys(
            str(item.get("cq_id") or "") for item in error.get("details") or [] if item.get("cq_id")))
        actions.append({
            "action_id": "edit_question", "kind": "edit_question",
            "title": EDIT_QUESTION_TITLE, "detail": SPECIFICATION_SUGGESTION,
            "question_ids": question_ids,
        })
    return actions
