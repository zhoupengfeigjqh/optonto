"""LangGraph 状态图：八阶段顺序执行 + 校验闭环 + 打包交付。

- 阶段键与顺序来自共享契约 contract；
- 每个节点只读上游明确声明的阶段产物，失败/取消统一路由到 package 写诊断报告；
- 校验闭环：6 项本地检查独立记录，可修正缺陷触发 OntoCorrection（不改已确认强制约束），
  默认单轮闭环：每工具最多修正 1 次（TOOL_RETRIES=1），修正后全量 verify 复检一轮即结束（LOOP_ROUNDS=1）。
"""
from __future__ import annotations

import asyncio
import time
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

import contract

from . import config
from .agents import (
    change_summary, correct_answer, stage_atomize, stage_axioms, stage_generate,
    stage_input, stage_terms, stage_tests,
)
from .compiler import compile_answer
from .context import RunContext
from .engine_checks import _event_status, _latest_checks, _run_tool_sync
from .package import stage_package
from .workspace import CancelledError, StageError, now_iso


class GraphState(TypedDict, total=False):
    ctx: RunContext


async def _check_with_corrections(ctx: RunContext, tool: str, round_no: int, phase: str,
                                  working: dict, corrections: list[dict],
                                  allow_correction: bool, max_corrections: int) -> dict:
    """对齐 MASEO：max_corrections 表示最大修正次数（检查次数最多为其 +1）。"""
    corrections_done = 0
    while True:
        ctx.check_cancel()
        started = now_iso()
        t0 = time.monotonic()
        attempt_no = corrections_done + 1
        check = await asyncio.to_thread(_run_tool_sync, tool, working, ctx.base_uri)
        check = {**check, "round": round_no, "phase": phase, "attempt": attempt_no,
                 "started_at": started, "duration_ms": int((time.monotonic() - t0) * 1000)}
        ctx.checks.append(check)
        ctx.ws.emit("validate", "tool.finished", tool, _event_status(check["kind"]),
                    f"{contract.TOOL_LABELS[tool]} · {check['summary']}", check.get("detail", ""),
                    data={"round": round_no, "phase": phase, "attempt": attempt_no,
                          "kind": check["kind"], "code": check["code"]})
        ctx._persist()
        if check["kind"] != "fail" or not allow_correction or corrections_done >= max_corrections:
            return check
        try:
            candidate = await correct_answer(ctx, check, round_no, attempt_no, working["answer"],
                                             working["derived"], working["terms"])
        except StageError as error:
            if error.code in ("timeout", "invalid_checkpoint"):
                raise
            ctx.ws.emit("validate", "agent.failed", "OntoCorrection", "warn",
                        "模型修正调用失败，保留诊断继续检查", error.message)
            return check
        if not candidate:
            return check
        changes = change_summary(working["answer"], candidate)
        try:
            new_xml, new_ttl = compile_answer(candidate, ctx.base_uri)
        except ValueError as error:
            ctx.ws.emit("validate", "agent.failed", "OntoCorrection", "warn",
                        "修正结果无法序列化，已拒绝", str(error))
            return check
        working["answer"] = candidate
        working["xml"], working["ttl"] = new_xml, new_ttl
        ctx.ws.write_json("answer.json", candidate)
        ctx.ws.write_text("draft.owl", new_xml)
        ctx.ws.write_text("draft.ttl", new_ttl)
        ctx.stats["corrections"] = int(ctx.stats.get("corrections") or 0) + 1
        corrections.append({
            "round": round_no, "tool": tool, "attempt": attempt_no + 1,
            "changes": changes, "rationale": check.get("summary", ""),
        })
        ctx.ws.write_json("corrections.json", corrections)
        ctx.checkpoint(["answer.json", "draft.owl", "draft.ttl", "corrections.json"])
        ctx.ws.emit("validate", "correction.applied", "OntoCorrection", "ok",
                    "已按诊断修正：" + "；".join(changes[:3]),
                    f"触发工具：{tool}\n变更：{'；'.join(changes)}")
        corrections_done += 1


# ─── validate 节点 ───────────────────────────────────────────────────────────


async def stage_validate(ctx: RunContext) -> None:
    ctx.begin_stage("validate")
    ctx.check_revision_reuse()
    deterministic_revision = (ctx.revision or {}).get("kind") == "exclusions"
    allow_correction = not deterministic_revision
    ctx.checks = []
    working = {
        "questions": ctx.questions,
        "atoms": (ctx.ws.read_json("atoms.json") or {}).get("atoms") or [],
        "terms": ctx.ws.read_json("cq_refined_terms.json") or {},
        "identified": ctx.ws.read_json("cq_identified_terms.json") or {},
        "derived": ctx.ws.read_json("axiom.json") or {},
        "answer": ctx.ws.read_json("answer.json") or {},
        "tests_data": ctx.ws.read_json("tests.json") or {"tests": [], "skipped_reason": None},
        "xml": ctx.ws.read_text("draft.owl") or "",
        "ttl": ctx.ws.read_text("draft.ttl") or "",
    }
    corrections = ctx.corrections
    max_rounds = max(1, int(config.LOOP_ROUNDS))
    max_corrections = max(0, int(config.TOOL_RETRIES))
    round_no = 1
    while True:
        ctx.check_cancel()
        ctx.ws.emit("validate", "loop.round", "validate", "running", f"本地校验闭环 · 第 {round_no} 轮")
        loop_start = len(ctx.checks)
        for tool in contract.VALIDATION_ORDER:
            await _check_with_corrections(ctx, tool, round_no, "loop", working, corrections,
                                          allow_correction=allow_correction, max_corrections=max_corrections)
        # 对齐 MASEO 的 round_failed：本轮 loop 中只要出现过一次 fail（即使随后被修正），就做一次全量 verify。
        round_failed = any(c.get("kind") == "fail" for c in ctx.checks[loop_start:])
        if not round_failed:
            break
        ctx.ws.emit("validate", "loop.round", "validate", "running",
                    f"第 {round_no} 轮存在未通过项 → 全量 verify 复检")
        for tool in contract.VALIDATION_ORDER:
            await _check_with_corrections(ctx, tool, round_no, "verify", working, corrections,
                                          allow_correction=False, max_corrections=0)
        latest = _latest_checks(ctx.checks)
        if all(c.get("kind") != "fail" for c in latest.values()):
            break
        if round_no >= max_rounds:
            ctx.ws.emit("validate", "loop.round", "validate", "warn",
                        f"第 {round_no} 轮 verify 仍未全部通过，轮数耗尽（loop_rounds={max_rounds}）")
            break
        ctx.ws.emit("validate", "loop.round", "validate", "warn",
                    f"verify 复检仍有未通过项 → 进入第 {round_no + 1} 轮（loop_rounds={max_rounds}）")
        round_no += 1
    latest = _latest_checks(ctx.checks)
    failed = [t for t, c in latest.items() if c.get("kind") == "fail"]
    errored = [t for t, c in latest.items() if c.get("kind") == "error"]
    skipped = [t for t, c in latest.items() if c.get("kind") == "skipped"]
    parts = [f"{round_no} 轮", f"修正 {len(corrections)} 次"]
    if not failed and not errored:
        parts.append("verify 通过")
        if skipped:
            parts.append(f"{len(skipped)} 项未执行/跳过")
        ev_status = "warn" if skipped else "ok"
    else:
        if failed:
            parts.append("仍有未通过：" + "、".join(contract.TOOL_LABELS[t] for t in failed))
        if errored:
            parts.append("工具不可用：" + "、".join(contract.TOOL_LABELS[t] for t in errored))
        ev_status = "warn"
    ctx.corrections = corrections
    ctx.finish_stage("validate", " · ".join(parts), event_status=ev_status,
                     outputs=["answer.json", "draft.owl", "draft.ttl"])



# ─── 图构建 ──────────────────────────────────────────────────────────────────


STAGE_BODIES = {
    "input": stage_input,
    "atomize": stage_atomize,
    "terms": stage_terms,
    "axioms": stage_axioms,
    "tests": stage_tests,
    "generate": stage_generate,
    "validate": stage_validate,
    "package": stage_package,
}


def _make_node(key: str):
    body = STAGE_BODIES[key]

    async def node(state: GraphState) -> dict:
        ctx: RunContext = state["ctx"]
        ctx.route = None
        if key != "package" and ctx.stage_done(key):
            return {"ctx": ctx}
        ctx.check_cancel()
        try:
            await body(ctx)
        except CancelledError:
            ctx.cancelled = True
            ctx.route = "package"
        except StageError as error:
            ctx.failure = {"code": error.code, "message": error.message}
            if error.details:
                ctx.failure["details"] = error.details
            still_running = next((r["key"] for r in ctx._stages_snapshot() if r.get("status") == "process"), key)
            ctx.fail_stage(still_running, error.message, code=error.code)
            ctx.route = "package"
        except Exception as error:  # 兜底：不让异常静默，保留诊断
            message = f"阶段执行异常（{type(error).__name__}），请重试或联系管理员"
            ctx.failure = {"code": "stage_failed", "message": message}
            still_running = next((r["key"] for r in ctx._stages_snapshot() if r.get("status") == "process"), key)
            ctx.fail_stage(still_running, message, code="stage_failed")
            ctx.route = "package"
        return {"ctx": ctx}

    return node


def _next_router(key: str, next_key: str | None):
    def route(state: GraphState) -> str:
        ctx: RunContext = state["ctx"]
        if ctx.route == "package" and key != "package":
            return "package"
        if ctx.route == "end" or not next_key:
            return END
        return next_key
    return route


def build_graph():
    builder = StateGraph(GraphState)
    for key in contract.STAGE_KEYS:
        builder.add_node(key, _make_node(key))
    builder.add_edge(START, contract.STAGE_KEYS[0])
    for index, key in enumerate(contract.STAGE_KEYS):
        next_key = contract.STAGE_KEYS[index + 1] if index + 1 < len(contract.STAGE_KEYS) else None
        mapping = {"package": "package"} if key != "package" else {}
        if next_key:
            mapping[next_key] = next_key
        mapping[END] = END
        builder.add_conditional_edges(key, _next_router(key, next_key), mapping)
    return builder.compile()


_GRAPH = None


def get_graph():
    global _GRAPH
    if _GRAPH is None:
        _GRAPH = build_graph()
    return _GRAPH


async def run_workflow(ctx: RunContext) -> None:
    """执行一次完整工作流；未捕获异常统一转为失败状态与诊断报告。"""
    ctx.ws.patch_status(status="running", started_at=ctx.started_at, stages=ctx._stages_snapshot(),
                        term_calls=ctx._term_snapshot(), stats=ctx.stats, checks=ctx.checks,
                        last_event_id=ctx.ws.last_seq)
    if ctx.ws.read_status().get("status") == "running":
        ctx.ws.emit("input", "run.started", "AI初稿引擎", "running",
                    f"开始处理 {len(ctx.questions)} 条 CQ（模式：{contract.MODE_LABELS.get(ctx.mode, ctx.mode)}）")
    graph = get_graph()
    try:
        await graph.ainvoke({"ctx": ctx})
    except Exception as error:  # 图级兜底
        if not ctx.ws.read_status().get("status") in contract.TERMINAL_STATUSES:
            ctx.failure = {"code": "workflow_failed", "message": "工作流执行异常，请重试"}
            await stage_package(ctx)
        return
    if not ctx.ws.read_status().get("status") in contract.TERMINAL_STATUSES:
        # 理论上 package 已写终态；兜底避免永久 running
        ctx.failure = ctx.failure or {"code": "workflow_incomplete", "message": "工作流未正常结束"}
        await stage_package(ctx)
