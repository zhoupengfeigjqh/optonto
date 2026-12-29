"""单项本地检查执行与结构化事件状态映射（validate 与 package 共用）。"""
from __future__ import annotations

import hashlib
import json

import contract

from . import tools


def _latest_checks(checks: list[dict]) -> dict[str, dict]:
    latest = {}
    for check in checks:
        latest[check.get("tool")] = check
    return latest


def _expectations(working: dict, base_uri: str) -> list[dict]:
    base = base_uri if base_uri.endswith(("#", "/")) else base_uri + "#"
    result = []
    for axiom in working["derived"].get("axioms") or []:
        if axiom.get("kind") == "object_property" and axiom.get("cardinality") == "required":
            result.append({
                "subject": f"{base}{axiom['subject']}",
                "property": f"{base}{axiom['predicate']}",
                "object": f"{base}{axiom['object']}",
                "expected": True,
            })
    return result


def coverage_fingerprint(working: dict) -> str:
    values = [working[key] for key in ("xml", "questions", "atoms", "terms", "identified")]
    return hashlib.sha256(json.dumps(values, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _run_tool_sync(tool: str, working: dict, base_uri: str) -> dict:
    xml, ttl = working["xml"], working["ttl"]
    if tool == "syntax_check":
        return tools.syntax_check(xml, ttl)
    if tool == "tbox_guard":
        return tools.tbox_guard(xml, ttl)
    if tool == "cq_coverage":
        check = tools.cq_coverage(xml, working["questions"], working["atoms"],
                                  working["terms"], working["identified"])
        return {**check, "input_digest": coverage_fingerprint(working)}
    if tool == "oops_scan":
        return tools.oops_scan(xml)
    if tool == "hermit_consistency":
        return tools.hermit_consistency(xml, _expectations(working, base_uri))
    if tool == "themis_test":
        tests_data = working["tests_data"] or {}
        skipped = tests_data.get("skipped_reason")
        if skipped in contract.SKIP_CODES:
            return tools.check("themis_test", "skipped", skipped, contract.SKIP_CODES[skipped] + "（未验证）",
                               data={"results": [], "passed": 0, "total": 0, "effective": 0})
        return tools.themis_test(xml, tests_data.get("tests") or [])
    raise ValueError(f"未知检查工具：{tool}")


def _event_status(kind: str) -> str:
    return {"pass": "passed", "fail": "failed", "skipped": "skipped", "error": "error"}.get(kind, kind)

