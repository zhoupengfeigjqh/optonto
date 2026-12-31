"""package 阶段：最终文件复检、交付判定、报告/溯源与产物打包。"""
from __future__ import annotations

import asyncio
import time

import contract

from . import tools
from .actions import build_actions
from .compiler import answer_stats, has_effective_content
from .conflicts import locate_conflicts
from .context import RunContext
from .coverage import evaluate_coverage
from .engine_checks import _event_status, _latest_checks, _run_tool_sync, coverage_fingerprint
from .report import build_provenance, build_questions, build_report_markdown, final_axioms
from .workspace import now_iso


# ─── package 节点 ────────────────────────────────────────────────────────────


def _mark_remaining_skipped(ctx: RunContext, detail: str) -> None:
    for key in contract.STAGE_KEYS:
        record = ctx.stage_records.get(key)
        if not record or record.get("status") == "wait":
            ctx.stage_records[key] = {
                "key": key, "status": "skip", "started_at": None, "finished_at": None,
                "duration_ms": None, "detail": detail, "warnings": [], "retries": 0,
                "reused_from": None, "outputs": [],
            }


def _artifacts_list(ctx: RunContext, delivery: dict | None, status: str) -> list[dict]:
    kinds = {"draft.owl": "owl", "draft.ttl": "ttl", "report.md": "md", "provenance.json": "json"}
    downloadable = bool(delivery and delivery.get("downloadable")) and status == "succeeded"
    items = []
    for name in ("draft.owl", "draft.ttl", "report.md", "provenance.json"):
        if ctx.ws.exists(name):
            size = len((ctx.ws.read_text(name) or "").encode("utf-8"))
            deliverable = downloadable and name in contract.DELIVERABLE_FILES
            items.append({"name": name, "size": size, "kind": kinds[name],
                          "deliverable": deliverable,
                          "available": deliverable})
    return items


def _exclusion_records(ctx: RunContext, applied_signatures: set[str]) -> list[dict]:
    rows = []
    for item in ctx.exclusions or []:
        rows.append({
            "signature": item.get("signature"),
            "axiom_id": item.get("axiom_id"),
            "kind": item.get("kind"),
            "text": item.get("text", ""),
            "sources": list(item.get("sources") or []),
            "locked": bool(item.get("locked")),
            "origin": item.get("origin") or "ai_inferred",
            "reason": item.get("reason", ""),
            "note": item.get("note", ""),
            "applied": bool(item.get("signature") in applied_signatures),
            "source_run_id": item.get("source_run_id") or ctx.parent_run_id or "",
        })
    return rows


async def _locate_conflict(ctx: RunContext, answer: dict, hermit_check: dict) -> dict:
    """发布前复检出现 HermiT 逻辑冲突时触发有界定位；任何异常降级为未定位结果。"""
    code = str(hermit_check.get("code") or "inconsistent")
    ctx.ws.emit("package", "conflict.started", "package", "running",
                "检测到 HermiT 逻辑冲突，开始定位冲突公理", data={"code": code})
    try:
        conflict = await asyncio.to_thread(
            locate_conflicts, answer, ctx.base_uri,
            lambda xml, timeout: tools.hermit_consistency(xml, timeout=timeout),
            code=code)
    except Exception as error:  # 定位失败不得影响运行终态与交付判定
        conflict = {"code": code, "complete": False,
                    "detail": f"冲突定位执行异常（{type(error).__name__}），未定位到候选公理", "candidates": [], "groups": []}
    ctx.ws.write_json("conflict.json", conflict)
    ctx.ws.emit("package", "conflict.located", "package", "ok" if conflict.get("complete") else "warn",
                "冲突定位完成" if conflict.get("complete") else "冲突定位未完成（已降级）",
                conflict.get("detail", ""),
                data={"complete": bool(conflict.get("complete")),
                      "candidates": len(conflict.get("candidates") or []),
                      "groups": len(conflict.get("groups") or [])})
    return conflict


async def stage_package(ctx: RunContext) -> None:
    ws = ctx.ws
    current_status = ws.read_status().get("status")
    cancelled = ctx.cancelled or ws.cancelled() or current_status == "cancelled"
    failed = ctx.failure is not None or current_status == "failed"
    failed = failed and not cancelled
    started_at = ctx.started_at
    finished_at = now_iso()
    delivery = None
    question_items: list[dict] = []
    derived = ws.read_json("axiom.json") or {}
    answer = ws.read_json("answer.json") or {}
    terms = ws.read_json("cq_refined_terms.json") or {}
    atoms = (ws.read_json("atoms.json") or {}).get("atoms") or []
    identified = ws.read_json("cq_identified_terms.json") or {}
    tests_data = ws.read_json("tests.json") or {"tests": [], "skipped_reason": None}
    final_checks = list(ctx.checks or [])

    if cancelled or failed:
        _mark_remaining_skipped(ctx, "已取消" if cancelled else "未执行")
        detail = "已取消，已保留已完成产物与事件" if cancelled else "已写出诊断报告与溯源"
        ctx.stage_records["package"] = {
            "key": "package", "status": "skip" if cancelled else "finish",
            "started_at": None, "finished_at": finished_at, "duration_ms": 0,
            "detail": detail, "warnings": [], "retries": 0, "reused_from": None,
            "outputs": ["report.md", "provenance.json"],
        }
        error = ctx.failure or (ws.read_status().get("error") if failed else None)
        failure_actions = build_actions(error=error if failed else None)
        failure_exclusions = _exclusion_records(ctx, set())
        report_md = build_report_markdown(
            run_id=ctx.run_id, status="cancelled" if cancelled else "failed",
            delivery=None, error=error if failed else None,
            stages=ctx._stages_snapshot(), question_items=[], checks=final_checks,
            derived=derived, corrections=getattr(ctx, "corrections", []),
            provider=ctx.provider, model=ctx.model, mode=ctx.mode, base_uri=ctx.base_uri,
            aux=ctx.aux, started_at=started_at, finished_at=finished_at,
            scope_note="任务未完成全部校验，不构成通过。",
            conflict=None, exclusions=failure_exclusions, actions=failure_actions,
            revision=ctx.revision,
        )
        ws.write_text("report.md", report_md)
        provenance = build_provenance(
            ctx=ctx, derived=derived, question_items=[], coverage_result={},
            checks=final_checks, corrections=getattr(ctx, "corrections", []),
            final_files={}, delivery={'delivery_status': None, 'flags': []},
            status="cancelled" if cancelled else "failed",
            conflict=None, exclusions=failure_exclusions, actions=failure_actions,
        )
        ws.write_json("provenance.json", provenance)
        artifacts = _artifacts_list(ctx, None, "cancelled" if cancelled else "failed")
        ws.emit("package", "artifact.ready", "package", "ok",
                "已归档诊断信息")
        if failed:
            message = (error or {}).get("message", "运行失败")
            ws.emit("package", "run.failed", "AI初稿引擎", "failed",
                    f"运行失败：{message}", data={"code": (error or {}).get("code", "failed")})
        stats = _compute_stats(ctx, answer, final_checks)
        snapshot = _final_snapshot(ctx, status="cancelled" if cancelled else "failed",
                                   delivery=None, question_items=[], artifacts=artifacts,
                                   stats=stats, error=error if failed else None,
                                   finished_at=finished_at, conflict=None,
                                   exclusions=failure_exclusions, actions=failure_actions)
        ws.write_json("status.json", snapshot)
        return

    ctx.begin_stage("package")
    # 最终文件复检（必须通过才能导出主文件；任何修正后重新检查）
    working = {
        "questions": ctx.questions, "atoms": atoms, "terms": terms, "identified": identified,
        "derived": derived, "answer": answer, "tests_data": tests_data,
        "xml": ws.read_text("draft.owl") or "", "ttl": ws.read_text("draft.ttl") or "",
    }
    last_round = max([c.get("round", 1) for c in final_checks] or [1])
    for tool in contract.MANDATORY_TOOLS:
        ctx.check_cancel()
        check_started, clock = now_iso(), time.monotonic()
        try:
            check = await asyncio.to_thread(_run_tool_sync, tool, working, ctx.base_uri)
        except Exception as error:  # 工具异常不得导致误判通过
            check = tools.check(tool, "error", "tool_unavailable", "发布前复检执行异常（未验证）", str(error))
        check = {**check, "round": last_round, "phase": "final", "attempt": 1,
                 "started_at": check_started, "duration_ms": int((time.monotonic() - clock) * 1000)}
        final_checks.append(check)
        ws.emit("package", "tool.finished", tool, _event_status(check["kind"]),
                f"发布前复检 · {contract.TOOL_LABELS[tool]} · {check['summary']}",
                check.get("detail", ""), data={"phase": "final", "kind": check["kind"], "code": check["code"]})
    ctx.checks = final_checks
    conflict = None
    final_hermit = _latest_checks(final_checks).get("hermit_consistency") or {}
    if final_hermit.get("kind") == "fail" and final_hermit.get("code") in ("inconsistent", "unsatisfiable"):
        conflict = await _locate_conflict(ctx, working["answer"], final_hermit)
    # 只有最终图和覆盖判定的所有上游数据均未变化时才复用。
    last_coverage = _latest_checks(final_checks).get("cq_coverage") or {}
    coverage_result = (last_coverage.get("data") or {}).get("coverage")
    if not coverage_result or last_coverage.get("input_digest") != coverage_fingerprint(working):
        coverage_result = await asyncio.to_thread(
            evaluate_coverage, working["xml"], ctx.questions, atoms, terms, identified)
    # 最后一次异步检查之后重新仲裁，直至终态写入不再让出事件循环。
    if ws.cancelled():
        ctx.cancelled = True
        return await stage_package(ctx)
    finished_at = now_iso()
    themis_check = next((c for c in reversed(final_checks) if c.get("tool") == "themis_test"), None)
    derived = {**derived, "axioms": final_axioms(derived, answer)}
    applied_signatures = set((derived.get("exclusion_notes") or {}).get("matched") or [])
    exclusions = _exclusion_records(ctx, applied_signatures)
    question_items = build_questions(
        questions=ctx.questions, atoms=atoms, terms=terms, derived=derived,
        tests_data=tests_data, themis_check=themis_check,
        coverage_result=coverage_result, answer=answer, claro_lang=ctx.claro_lang,
        exclusions=exclusions,
    )
    has_effective = has_effective_content(answer)
    clarification_required = not has_effective or not (answer.get("classes") or [])
    delivery = contract.determine_delivery(
        checks=final_checks, questions=question_items,
        clarification_required=clarification_required, has_effective_ontology=has_effective)
    downloadable = bool(delivery["downloadable"])
    action_items = build_actions(conflict=conflict, question_items=question_items, error=None)
    report_md = build_report_markdown(
        run_id=ctx.run_id, status="succeeded", delivery=delivery, error=None,
        stages=ctx._stages_snapshot(), question_items=question_items, checks=final_checks,
        derived=derived, corrections=getattr(ctx, "corrections", []),
        provider=ctx.provider, model=ctx.model, mode=ctx.mode, base_uri=ctx.base_uri,
        aux=ctx.aux, started_at=started_at, finished_at=finished_at,
        scope_note=contract.scope_text({"checks": final_checks}),
        coverage_diagnostics=coverage_result.get("diagnostics"),
        conflict=conflict, exclusions=exclusions, actions=action_items, revision=ctx.revision,
    )
    ws.write_text("report.md", report_md)
    provenance = build_provenance(
        ctx=ctx, derived=derived, question_items=question_items,
        coverage_result=coverage_result, checks=final_checks,
        corrections=getattr(ctx, "corrections", []),
        final_files={"draft.owl": working["xml"], "draft.ttl": working["ttl"]},
        delivery=delivery, status="succeeded",
        conflict=conflict, exclusions=exclusions, actions=action_items,
    )
    ws.write_json("provenance.json", provenance)
    artifacts = _artifacts_list(ctx, delivery, "succeeded")
    detail = "已生成 OWL 和 Turtle 本体文档"
    if delivery["delivery_status"] in ("needs_clarification", "not_compliant"):
        detail = "仅生成诊断信息（" + delivery["conclusion"] + "）"
    ws.emit("package", "artifact.ready", "package", "ok", detail)
    stats = _compute_stats(ctx, answer, final_checks)
    snapshot = _final_snapshot(ctx, status="succeeded", delivery=delivery,
                               question_items=question_items, artifacts=artifacts,
                               stats=stats, error=None, finished_at=finished_at,
                               conflict=conflict, exclusions=exclusions, actions=action_items)
    snapshot["summary"] = contract.summary_text(snapshot)
    ws.emit("package", "stage.finished", "package", "ok", "产出打包", detail)
    record = ctx.stage_records["package"]
    started = ctx.phase_starts.get("package")
    record.update(status="finish", finished_at=finished_at,
                  duration_ms=int((time.monotonic() - started) * 1000) if started else 0,
                  detail=detail, outputs=[a["name"] for a in artifacts])
    snapshot["stages"] = ctx._stages_snapshot()
    snapshot["term_calls"] = ctx._term_snapshot()
    snapshot["last_event_id"] = ws.last_seq
    ws.emit("package", "run.finished", "AI初稿引擎",
            "ok" if delivery["delivery_status"] in ("passed_auto",) else "warn",
            f"生成完成 · {delivery['conclusion']}", data={"delivery_status": delivery["delivery_status"]})
    snapshot["last_event_id"] = ws.last_seq
    ws.write_json("steps.json", {"run_id": ctx.run_id, "stages": snapshot["stages"],
                                 "term_calls": snapshot["term_calls"]})
    ws.write_json("status.json", snapshot)


def _compute_stats(ctx: RunContext, answer: dict, checks: list[dict]) -> dict:
    from .context import _empty_stats
    stats = dict(_empty_stats())
    stats.update({k: v for k, v in ctx.stats.items() if k in stats})
    stats.update(answer_stats(answer))
    stats["cq_count"] = len(ctx.questions)
    atoms = (ctx.ws.read_json("atoms.json") or {}).get("atoms") or []
    stats["atomic_cq_count"] = len(atoms)
    tests = (ctx.ws.read_json("tests.json") or {}).get("tests") or []
    stats["test_count"] = len(tests)
    latest = _latest_checks(checks)
    considered = [t for t in contract.TOOL_KEYS if not (ctx.mode == "fast" and t == "themis_test")]
    stats["checks_total"] = len(considered)
    stats["checks_passed"] = sum(1 for t in considered if (latest.get(t) or {}).get("kind") == "pass")
    stats["llm_calls"] = int(ctx.stats.get("llm_calls") or 0)
    stats["corrections"] = int(ctx.stats.get("corrections") or 0)
    stats["elapsed_ms"] = int((time.monotonic() - ctx.started_monotonic) * 1000)
    return stats


def _final_snapshot(ctx: RunContext, *, status: str, delivery: dict | None,
                    question_items: list[dict], artifacts: list[dict], stats: dict,
                    error: dict | None, finished_at: str, conflict: dict | None = None,
                    exclusions: list[dict] | None = None,
                    actions: list[dict] | None = None) -> dict:
    derived = ctx.ws.read_json("axiom.json") or {}
    return {
        "run_id": ctx.run_id, "status": status, "started_at": ctx.started_at,
        "finished_at": finished_at,
        "stage": None, "stages": ctx._stages_snapshot(), "term_calls": ctx._term_snapshot(),
        "stats": stats, "checks": ctx.checks or [], "questions": question_items,
        "conflict": conflict, "exclusions": list(exclusions or []),
        "actions": list(actions or []), "revision": ctx.revision,
        "delivery_status": delivery["delivery_status"] if delivery else None,
        "flags": delivery["flags"] if delivery else ([status] if status != "succeeded" else []),
        "conclusion": delivery["conclusion"] if delivery else ("任务已取消" if status == "cancelled" else "运行失败"),
        "downloadable": bool(delivery["downloadable"]) if delivery else False,
        "artifacts": artifacts, "error": error, "inflight": None,
        "mode": ctx.mode, "options": ctx.options, "provider": ctx.provider,
        "claro_lang": ctx.claro_lang, "model": ctx.model, "base_uri": ctx.base_uri, "parent_run_id": ctx.parent_run_id,
        "changes": derived.get("changes") or [],
        "last_event_id": ctx.ws.last_seq,
        "summary": "",
    }


