"""AI 初稿事后修改（人工排除）的请求解析、服务端绑定与继承合并。

纯逻辑模块（不依赖 HTTP、不直接读写存储）：校验请求中的排除项；以父稿快照的
``conflict`` 候选/组与父稿请求中已继承的排除为唯一可信源绑定公理元数据；
续写新稿时按父稿有效排除自动继承。客户端提交的文本、来源、锁定状态等一律忽略。
"""
from __future__ import annotations

import json

from errors import UnprocessableError
from services.draft_contract import contract

_UNKNOWN_SIGNATURE = "待排除公理不在当前稿的冲突定位结果中，请重新打开初稿"
_PARENT_REQUIRED = "排除公理需基于原稿生成新稿"
_PARENT_REQUIRED_EDIT = "排除公理需基于原稿生成新稿；修改问题后请重新生成"
_DUPLICATE = "同一公理不能重复排除"


def parse_exclusions(raw) -> list[dict]:
    """解析并校验排除请求；返回去重后的 ``[{signature, reason, note}]``。"""
    if raw in (None, "", [], {}):
        return []
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            raise UnprocessableError("exclusions 必须是有效 JSON 数组") from None
    else:
        data = raw
    if not isinstance(data, list):
        raise UnprocessableError("exclusions 必须是有效 JSON 数组")
    seen: dict[str, dict] = {}
    for index, item in enumerate(data, 1):
        if not isinstance(item, dict):
            raise UnprocessableError(f"exclusions 第 {index} 项缺少公理签名或排除原因")
        signature = str(item.get("signature") or "").strip()
        reason = str(item.get("reason") or "").strip()
        note = str(item.get("note") or "").strip()
        if not signature or not reason:
            raise UnprocessableError(f"exclusions 第 {index} 项缺少公理签名或排除原因")
        if reason not in contract.EXCLUSION_REASONS:
            raise UnprocessableError(f"exclusions 第 {index} 项排除原因不支持")
        if len(note) > contract.MAX_EXCLUSION_NOTE:
            raise UnprocessableError(f"exclusions 第 {index} 项说明超过 {contract.MAX_EXCLUSION_NOTE} 字符")
        if reason == "other" and not note:
            raise UnprocessableError("排除原因为「其他」时请填写说明")
        row = {"signature": signature, "reason": reason, "note": note}
        if signature in seen:
            if seen[signature]["reason"] != reason or seen[signature]["note"] != note:
                raise UnprocessableError(_DUPLICATE)
            continue
        seen[signature] = row
    if len(seen) > contract.MAX_EXCLUSIONS:
        raise UnprocessableError(f"单次最多排除 {contract.MAX_EXCLUSIONS} 条公理")
    return list(seen.values())


def _parent_candidates(parent_snapshot: dict) -> dict[str, dict]:
    conflict = (parent_snapshot or {}).get("conflict")
    if not isinstance(conflict, dict):
        return {}
    rows: dict[str, dict] = {}
    for row in conflict.get("candidates") or []:
        if isinstance(row, dict) and row.get("signature"):
            rows.setdefault(str(row["signature"]), row)
    for group in conflict.get("groups") or []:
        for row in (group or {}).get("axioms") or []:
            if isinstance(row, dict) and row.get("signature"):
                rows.setdefault(str(row["signature"]), row)
    return rows


def _inherited_index(parent_request: dict | None) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    for item in (parent_request or {}).get("exclusions") or []:
        if isinstance(item, dict) and item.get("signature"):
            rows.setdefault(str(item["signature"]), item)
    return rows


def _metadata_row(signature: str, source: dict, submitted: dict, source_run_id):
    return {
        "signature": signature,
        "axiom_id": source.get("axiom_id"),
        "kind": source.get("kind"),
        "text": source.get("text", ""),
        "sources": list(source.get("sources") or []),
        "locked": bool(source.get("locked")),
        "origin": source.get("origin") or "ai_inferred",
        "reason": submitted["reason"],
        "note": submitted.get("note", ""),
        "source_run_id": source_run_id,
    }


def bind_exclusions(parent_snapshot: dict | None, parent_request: dict | None,
                    submitted: list[dict],
                    source_run_id: str | None = None) -> list[dict]:
    """把本次提交绑定到父稿已定位的候选/组；未知、过期、父稿运行中一律 422。"""
    if not submitted:
        return []
    candidates = _parent_candidates(parent_snapshot or {})
    inherited = _inherited_index(parent_request)
    bound = []
    for item in submitted:
        signature = item["signature"]
        if signature in inherited:
            raise UnprocessableError(_DUPLICATE)
        source = candidates.get(signature)
        if not source:
            raise UnprocessableError(_UNKNOWN_SIGNATURE)
        bound.append(_metadata_row(signature, source, item, source_run_id))
    return bound


def merge_inherited(parent_request: dict | None, submitted_bound: list[dict]) -> list[dict]:
    """继承父请求的有效排除，再追加本次新增（保持继承顺序，签名不重复）。"""
    merged: list[dict] = []
    seen: set[str] = set()
    for item in (parent_request or {}).get("exclusions") or []:
        if not isinstance(item, dict) or not item.get("signature"):
            continue
        signature = str(item["signature"])
        if signature in seen:
            continue
        seen.add(signature)
        merged.append(dict(item))
    for item in submitted_bound or []:
        signature = str(item.get("signature") or "")
        if not signature or signature in seen:
            continue
        seen.add(signature)
        merged.append(dict(item))
    return merged


def effective_exclusions(exclusions: list[dict] | None) -> list[dict]:
    """按签名排序的稳定列表（供请求指纹、引擎载荷与落库共用）。"""
    rows = [dict(item) for item in exclusions or [] if isinstance(item, dict) and item.get("signature")]
    return sorted(rows, key=lambda item: str(item.get("signature")))


def prepare_submission(*, raw, parent_run_id, has_new_inputs: bool,
                       parent_snapshot: dict | None = None,
                       parent_request: dict | None = None,
                       source_run_id: str | None = None) -> dict:
    """create_run 的单次调用入口：解析 → 父稿/新输入约束 → 绑定 → 继承合并。"""
    submitted = parse_exclusions(raw)
    if not submitted:
        if parent_run_id and not has_new_inputs and isinstance(parent_request, dict):
            return {"submitted": [], "exclusions": merge_inherited(parent_request, [])}
        return {"submitted": [], "exclusions": []}
    if not parent_run_id:
        raise UnprocessableError(_PARENT_REQUIRED)
    if has_new_inputs:
        raise UnprocessableError(_PARENT_REQUIRED_EDIT)
    bound = bind_exclusions(parent_snapshot, parent_request, submitted, source_run_id)
    return {"submitted": submitted,
            "exclusions": merge_inherited(parent_request, bound)}
