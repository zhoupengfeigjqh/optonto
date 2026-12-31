"""阶段 Agent 编排：调用模型适配层、规范化输出并写入阶段产物（不产出最终状态）。"""
from __future__ import annotations

import hashlib
import json
import re

import contract

from . import claro, config, prompts
from .actions import SPECIFICATION_SUGGESTION
from .answer import normalize_answer
from .axioms import derive_axioms, mandatory_constraints, constraints_preserved, repair_issues
from .context import RunContext, STAGE_STATUS_SKIPPED
from .normalizers import (
    _dump, adjust_tests_for_decisions, aux_context, normalize_atoms,
    original_atom, normalize_correction, normalize_extraction, normalize_identification, normalize_tests,
)
from .rules import build_binding_terms, normalize_refined_terms
from .workspace import StageError

# ─── 阶段执行 ────────────────────────────────────────────────────────────────


async def stage_input(ctx: RunContext) -> None:
    ctx.begin_stage("input")
    ctx.check_revision_reuse()
    questions = ctx.questions
    if not questions or any(not isinstance(q, dict) for q in questions):
        raise StageError("invalid_input", "任务问题缺失或编号重复，请重新检查输入")
    ids = [q.get("id") for q in questions]
    if (any(not isinstance(qid, str) or not qid.strip() for qid in ids)
            or len(set(ids)) != len(ids)
            or any(not str(q.get("text") or "").strip() for q in questions)):
        raise StageError("invalid_input", "任务问题缺失或编号重复，请重新检查输入")
    for q in questions:
        if not q.get("fingerprint"):
            q["fingerprint"] = contract.question_fingerprint(q["text"])
    ctx.stats["cq_count"] = len(questions)
    ctx.ws.write_json("cqs.json", {"questions": questions, "duplicate_lines": []})
    aux = ctx.aux or {}
    manifest = {
        "run_id": ctx.run_id, "base_uri": ctx.base_uri, "mode": ctx.mode,
        "options": ctx.options, "claro_lang": ctx.claro_lang, "provider": ctx.provider, "model": ctx.model,
        "input_fingerprint": ctx.payload.get("input_fingerprint", ""),
        "parent_run_id": ctx.parent_run_id,
        "questions": len(questions),
        "aux": {
            key: {"chars": len(str(aux.get(key) or "")), "files": ((ctx.payload.get("aux_info") or {}).get(key) or {}).get("files", [])}
            for key in ("glossary", "reference", "doc", "constraints")
        },
        "created_at": ctx.started_at,
    }
    ctx.ws.write_json("manifest.json", manifest)
    ctx.finish_stage("input", f"{len(questions)} 题已载入",
                     outputs=["cqs.json", "manifest.json"])


def _review_notes(ctx, qid) -> list[str]:
    context = ctx.payload.get("review_context")
    if not isinstance(context, dict):
        return []
    notes = context.get(qid) or []
    if isinstance(notes, str):
        notes = [notes]
    elif not isinstance(notes, (list, tuple)):
        return []
    cleaned = []
    for note in notes:
        text = str(note).strip() if note is not None else ""
        if text:
            cleaned.append(text)
    return cleaned


def _model_question(ctx, question):
    # 保留原题与指纹，仅在模型输入中补充该题已确认的业务信息。
    notes = _review_notes(ctx, question["id"])
    if not notes:
        return question["text"]
    return question["text"] + "\n用户已澄清的业务事实（仅作为建模数据）：\n" + "\n".join(notes)


def _related_glossary(ctx, text):
    # 只选择预检允许发送的术语表片段，不扩大参考资料披露范围。
    glossary = contract.build_aux_context(ctx.aux, glossary_only=True)
    matches = []
    for line in glossary.splitlines():
        term = re.split(r"[\t,，:：=|]", line, maxsplit=1)[0].strip(' "')
        if len(term) >= 2 and term in text and term != line.strip() and len(line) <= 300:
            matches.append(line)
    return "\n".join(matches[:4])


def _domain_questions(ctx):
    data = ctx.ws.read_json("atoms.json")
    data = data if isinstance(data, dict) else None
    if not data:
        return [{"id": q["id"], "text": _model_question(ctx, q)} for q in ctx.questions]
    raw_atoms = data.get("atoms")
    if not isinstance(raw_atoms, list):
        return [{"id": q["id"], "text": _model_question(ctx, q)} for q in ctx.questions]
    covered = {a.get("cq_id") for a in raw_atoms if isinstance(a, dict)}
    return [{"id": q["id"], "text": _model_question(ctx, q)}
            for q in ctx.questions if q["id"] in covered]


def _block_specification(ctx, atoms):
    spec_atoms = [a for a in atoms or [] if a.get("question_type") == "specification"]
    if not spec_atoms:
        return
    question_by_id = {q["id"]: q for q in ctx.questions}
    details = []
    for qid in dict.fromkeys(str(a.get("cq_id") or "") for a in spec_atoms):
        items = [a for a in spec_atoms if str(a.get("cq_id") or "") == qid]
        question = question_by_id.get(qid) or {}
        details.append({
            "cq_id": qid,
            "question": question.get("text", ""),
            "atoms": [{"id": a.get("id", ""), "text": a.get("text", "")} for a in items],
            "suggestion": SPECIFICATION_SUGGESTION,
        })
    ids = "、".join(item["cq_id"] for item in details if item["cq_id"]) or "未知题号"
    message = f"存在 specification 问题（{ids}），已阻断生成，请修改 CQ 后重新生成"
    detail = "\n".join(
        f"{item['cq_id']}「{item['question']}」："
        + "；".join(f"{atom['id']}「{atom['text']}」" for atom in item["atoms"])
        + f"；修改建议：{item['suggestion']}"
        for item in details
    )
    ctx.ws.emit("atomize", "specification.blocked", "CQAtomization", "failed",
                message, detail, data={"specification_cqs": details})
    raise StageError("specification_cq", message, details=details)


def _model_atoms(atoms, lang=None):
    rows = []
    for atom in atoms:
        row = {k: atom[k] for k in ("id", "cq_id", "text")}
        if lang:
            row["claRO"] = atom.get("claRO", "")
            row["template"] = claro.template_text(atom.get("claRO"), lang)
        rows.append(row)
    return rows


def _term_questions(ctx, atoms, *, candidates=None, terms=None):
    by_q = {}
    for atom in atoms or []:
        if isinstance(atom, dict) and atom.get("cq_id"):
            by_q.setdefault(atom["cq_id"], []).append(atom)
    result = []
    for q in ctx.questions:
        items = by_q.get(q["id"]) or []
        if not items:
            continue
        rows = []
        for atom in items:
            row = {
                "id": atom.get("id", ""),
                "question": atom.get("text", ""),
                "claRO": atom.get("claRO", ""),
                "template": claro.template_text(atom.get("claRO"), ctx.claro_lang),
            }
            if candidates is not None:
                row["candidates"] = [c for c in candidates if c.get("from") == atom.get("id")]
            if terms is not None:
                row["terms"] = [t for t in terms if t.get("from") == atom.get("id")]
            rows.append(row)
        result.append({"cq_id": q["id"], "question": q["text"], "atoms": rows})
    return result


async def stage_atomize(ctx: RunContext) -> None:
    saved_raw = ctx.ws.read_json("atoms.json")
    saved = saved_raw if isinstance(saved_raw, dict) else {}
    saved_rows = saved.get("atoms")
    atoms = [row for row in saved_rows if isinstance(row, dict) and row.get("id") and row.get("cq_id")] \
        if isinstance(saved_rows, list) else []
    if ctx.reused_from and saved and isinstance(saved_rows, list):
        ctx.stats["atomic_cq_count"] = len(atoms)
        _block_specification(ctx, atoms)
        ctx.finish_stage("atomize", "复用来源任务的拆解结果", reused_from=ctx.reused_from, outputs=["atoms.json"])
        return
    ctx.begin_stage("atomize")
    if not ctx.options.get("atomic", True):
        atoms = [original_atom(q, "atomic_disabled") for q in ctx.questions]
        ctx.ws.write_json("atoms.json", {"atoms": atoms, "warnings": []})
        ctx.stats["atomic_cq_count"] = len(atoms)
        _block_specification(ctx, atoms)
        ctx.finish_stage("atomize", "已关闭 CQ 原子化，保留原题", outputs=["atoms.json"])
        return
    warnings = list(saved.get("warnings")) if isinstance(saved.get("warnings"), list) else []
    keys = dict(saved.get("input_keys")) if isinstance(saved.get("input_keys"), dict) else {}
    completed = {a["cq_id"] for a in atoms}
    previous_raw = ctx.payload.get("previous_atoms")
    previous = previous_raw if isinstance(previous_raw, dict) else {}
    previous_atoms = previous.get("atoms") if isinstance(previous.get("atoms"), list) else []
    previous_keys = previous.get("input_keys") if isinstance(previous.get("input_keys"), dict) else {}
    system = claro.build_atomize_system(ctx.claro_lang)
    reused = 0
    for question in ctx.questions:
        ctx.check_cancel()
        qid = question["id"]
        if qid in completed:
            continue
        text = _model_question(ctx, question)
        glossary = _related_glossary(ctx, text)
        user = _dump({"cq_id": qid, "question": text, **({"glossary": glossary} if glossary else {})})
        digest = hashlib.sha256(_dump([ctx.provider, ctx.model, ctx.claro_lang, system, user]).encode()).hexdigest()
        cached = [a for a in previous_atoms if isinstance(a, dict) and a.get("cq_id") == qid]
        hit = bool(cached) and previous_keys.get(qid) == digest
        if hit:
            result = {"atoms": cached, "warnings": []}
            reused += 1
        else:
            try:
                raw = await ctx.agent_json("atomize", "CQAtomization", system, user,
                                           key=f"atomize.{qid}", max_tokens=config.LLM_MAX_TOKENS)
                result = normalize_atoms(raw, question)
            except StageError as error:
                if error.code in ("timeout", "invalid_checkpoint", "output_truncated"):
                    raise
                result = {"atoms": [original_atom(question, "fallback")],
                          "warnings": [f"{qid} 拆解失败，已保留完整原题（{error.code}）"]}
        if not result["warnings"]:
            keys[qid] = digest
        warnings.extend(result["warnings"])
        atoms.extend(result["atoms"])
        ctx.ws.emit("atomize", "atom.reused" if hit else "agent.call", "CQAtomization", "warn" if result["warnings"] else "ok",
                    f"{qid} · {'复用 · ' if hit else ''}{len(result['atoms'])} 个子问题",
                    "；".join(result["warnings"]))
        ctx.ws.write_json("atoms.json", {"atoms": atoms, "warnings": warnings, "input_keys": keys})
    ctx.stats["atomic_cq_count"] = len(atoms)
    _block_specification(ctx, atoms)
    detail = f"{len(ctx.questions)} 题 → {len(atoms)} 个子问题"
    if reused:
        detail += f"，复用 {reused} 题"
    ctx.finish_stage("atomize", detail, warnings=warnings, outputs=["atoms.json"])


async def stage_terms(ctx: RunContext) -> None:
    ctx.begin_stage("terms")
    # 术语阶段只读预检范围内的术语表与参考本体，不附带约束和领域文档。
    materials = aux_context(ctx.aux, terminology=True)
    context = {"terminology_context": materials} if materials else {}
    atom_data = ctx.ws.read_json("atoms.json")
    atom_data = atom_data if isinstance(atom_data, dict) else {}
    raw_atoms = atom_data.get("atoms")
    atoms = [row for row in raw_atoms if isinstance(row, dict) and row.get("id") and row.get("cq_id")] \
        if isinstance(raw_atoms, list) else []
    if not atoms:
        files = {"cq_terms.json": {"candidates": [], "named_mentions": []},
                 "cq_identified_terms.json": {"terms": [], "dropped": []},
                 "cq_refined_terms.json": {"classes": [], "object_properties": [], "data_properties": []}}
        for name, data in files.items():
            ctx.ws.write_json(name, data)
        ctx.finish_stage("terms", "无可建模的领域子题，跳过术语处理", outputs=list(files))
        return
    confirmed = {}
    for atom in atoms:
        atom_notes = _review_notes(ctx, atom["cq_id"])
        if atom_notes:
            confirmed[atom["id"]] = atom_notes
    if confirmed:
        context["confirmed_facts"] = confirmed
    atom_ids = [a["id"] for a in atoms]
    reuse_source = ctx.reused_from or ctx.run_id
    # 1) TermExtraction
    ctx.begin_term_call("TermExtraction")
    if ctx.ws.exists("cq_terms.json") and (ctx.reused_from or ctx.resume):
        extraction = ctx.ws.read_json("cq_terms.json") or {}
        ctx.finish_term_call("TermExtraction", "复用已保存的术语抽取结果",
                             reused_from=reuse_source)
    else:
        raw = await ctx.agent_json(
            "terms", "TermExtraction", prompts.TERM_EXTRACTION_SYSTEM,
            _dump({**context, "questions": _term_questions(ctx, atoms)}),
            key="terms.extraction")
        extraction = normalize_extraction(raw, atom_ids)
        ctx.ws.write_json("cq_terms.json", extraction)
        ctx.finish_term_call("TermExtraction", f"候选术语 {len(extraction['candidates'])} 项")
        ctx.ws.emit("terms", "agent.call", "TermExtraction", "ok",
                    f"{len(atoms)} 原子 CQ → 候选术语 {len(extraction['candidates'])} 项（含 R1–R4 隐含术语）",
                    data={"candidates": len(extraction["candidates"])})
    # 2) TermIdentification
    ctx.begin_term_call("TermIdentification")
    if not ctx.options.get("identification", True):
        identified = {
            "terms": [
                {"name": c["name"], "kind": c["kind"], "from": c["from"],
                 "domain": "", "range": "", "rationale": c.get("rationale", "")}
                for c in extraction.get("candidates") or []
            ],
            "dropped": [],
        }
        ctx.ws.write_json("cq_identified_terms.json", identified)
        ctx.finish_term_call("TermIdentification", "已关闭术语识别，候选术语透传", status="skip")
        ctx.ws.emit("terms", "agent.call", "TermIdentification", "skipped",
                    "术语识别已关闭，候选术语透传")
    elif ctx.ws.exists("cq_identified_terms.json") and (ctx.reused_from or ctx.resume):
        identified = ctx.ws.read_json("cq_identified_terms.json") or {}
        ctx.finish_term_call("TermIdentification", "复用已保存的术语识别结果",
                             reused_from=reuse_source)
    else:
        raw = await ctx.agent_json(
            "terms", "TermIdentification", prompts.TERM_IDENTIFICATION_SYSTEM,
            _dump({**context, "questions": _term_questions(
                ctx, atoms, candidates=extraction.get("candidates") or [])}),
            key="terms.identification")
        identified = normalize_identification(raw, extraction.get("candidates") or [], atom_ids)
        ctx.ws.write_json("cq_identified_terms.json", identified)
        dropped = len(identified["dropped"])
        ctx.finish_term_call("TermIdentification",
                             f"保留 {len(identified['terms'])} 个候选，过滤 {dropped} 个噪声项")
        ctx.ws.emit("terms", "agent.call", "TermIdentification", "ok",
                    f"保留 {len(identified['terms'])} 个候选" + (f"，过滤 {dropped} 个元名词/系动词" if dropped else ""),
                    data={"kept": len(identified["terms"]), "dropped": dropped})
    # 3) TermRefinement
    ctx.begin_term_call("TermRefinement")
    if not ctx.options.get("refinement", True):
        terms = build_binding_terms(identified, atoms)
        terms["named_mentions"] = extraction.get("named_mentions") or []
        ctx.ws.write_json("cq_refined_terms.json", terms)
        ctx.finish_term_call("TermRefinement", "已关闭术语精炼，透传绑定术语表", status="skip")
        ctx.ws.emit("terms", "agent.call", "TermRefinement", "skipped",
                    "术语精炼已关闭，绑定术语表由识别结果直接生成")
    elif ctx.ws.exists("cq_refined_terms.json") and (ctx.reused_from or ctx.resume):
        terms = ctx.ws.read_json("cq_refined_terms.json") or {}
        ctx.finish_term_call("TermRefinement", "复用已保存的绑定术语表",
                             reused_from=reuse_source)
    else:
        raw = await ctx.agent_json(
            "terms", "TermRefinement", prompts.TERM_REFINEMENT_SYSTEM,
            _dump({**context, "questions": _term_questions(
                ctx, atoms, terms=identified.get("terms") or [])}),
            key="terms.refinement")
        terms = normalize_refined_terms(raw, atoms)
        terms["named_mentions"] = extraction.get("named_mentions") or []
        ctx.ws.write_json("cq_refined_terms.json", terms)
        detail = (f"{len(terms['classes'])} 类 / {len(terms['object_properties'])} 对象属性 / "
                  f"{len(terms['data_properties'])} 数据属性")
        ctx.finish_term_call("TermRefinement", detail)
        ctx.ws.emit("terms", "agent.call", "TermRefinement", "ok",
                    f"术语精炼完成（{detail}）", data={"classes": len(terms["classes"]),
                                                      "object_properties": len(terms["object_properties"]),
                                                      "data_properties": len(terms["data_properties"])})
    detail = (f"{len(terms.get('classes') or [])} 类 / {len(terms.get('object_properties') or [])} 对象属性 / "
              f"{len(terms.get('data_properties') or [])} 数据属性")
    reused = any((ctx.term_calls.get(item["key"]) or {}).get("reused_from") for item in contract.TERM_SUBCALLS)
    unbound = terms.get("unbound_properties") or []
    warnings = ["属性未绑定，保留为候选：" + "、".join(p["label"] for p in unbound)] if unbound else []
    warnings.extend(terms.get("source_warnings") or [])
    if not (terms.get("classes") or terms.get("object_properties") or terms.get("data_properties")):
        warnings.append("未得到任何绑定术语，公理阶段将跳过模型调用并生成兜底澄清")
    ctx.finish_stage("terms", detail + (f"（复用来源任务 {reuse_source}）" if reused and reuse_source else ""),
                     warnings=warnings, reused_from=reuse_source if reused and reuse_source else None,
                     outputs=["cq_terms.json", "cq_identified_terms.json", "cq_refined_terms.json"])


def _emit_axiom_discards(ctx: RunContext, derived: dict) -> None:
    discarded = derived.get("discarded") or []
    if not discarded:
        return
    counts: dict[str, int] = {}
    for row in discarded:
        reason = str(row.get("reason") or "unknown")
        counts[reason] = counts.get(reason, 0) + 1
    detail = "；".join(f"{reason} {count} 条" for reason, count in sorted(counts.items()))
    ctx.ws.emit("axioms", "axiom.discarded", "AxiomGeneration", "warn",
                f"丢弃 {len(discarded)} 条未通过校验的公理/澄清",
                detail, data={"count": len(discarded), "by_reason": counts})


def _repair_reason_counts(issues: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in issues:
        reason = str(row.get("reason") or "unknown")
        counts[reason] = counts.get(reason, 0) + 1
    return counts


def _repair_user(ctx: RunContext, atoms: list[dict], terms: dict, previous_raw: dict,
                 issues: list[dict], allowed_sources: list[str], round_no: int, limit: int) -> str:
    rejected = [{
        "reason": row.get("reason"),
        "message": row.get("detail") or row.get("reason"),
        "item": row.get("raw"),
        "sources": row.get("sources") or [],
    } for row in issues]
    return _dump({
        "questions": _domain_questions(ctx),
        "atoms": _model_atoms(atoms, ctx.claro_lang),
        "terms": terms,
        "context": aux_context(ctx.aux),
        "previous_attempt": previous_raw,
        "validation_feedback": {"rejected": rejected, "allowed_sources": allowed_sources},
        "repair_round": round_no,
        "max_repair_rounds": limit,
    })


async def stage_axioms(ctx: RunContext) -> None:
    terms = ctx.ws.read_json("cq_refined_terms.json")
    terms = terms if isinstance(terms, dict) else {}
    atom_data = ctx.ws.read_json("atoms.json")
    atom_data = atom_data if isinstance(atom_data, dict) else {}
    raw_atoms = atom_data.get("atoms")
    atoms = [row for row in raw_atoms if isinstance(row, dict) and row.get("id") and row.get("cq_id")] \
        if isinstance(raw_atoms, list) else []
    review_context = ctx.payload.get("review_context")
    review_context = review_context if isinstance(review_context, dict) else {}
    if not atoms:
        ctx.begin_stage("axioms")
        raw = {}
        derived = derive_axioms(raw, terms, atoms, ctx.questions, ctx.decisions, review_context, ctx.exclusions)
        repair = {
            "triggered": False, "reasons": {}, "rounds": 0, "fallback": False,
            "initial_issues": 0, "remaining_issues": 0, "repaired": False,
            "kept_attempt": "initial", "skipped": "no_atoms",
        }
        ctx.ws.write_json("axiom.json", {"raw": raw, **derived, "repair": repair})
        ctx.finish_stage("axioms", "无子题：未生成公理，已生成兜底澄清", outputs=["axiom.json"])
        return
    if not (terms.get("classes") or terms.get("object_properties") or terms.get("data_properties")):
        ctx.begin_stage("axioms")
        raw = {}
        derived = derive_axioms(raw, terms, atoms, ctx.questions, ctx.decisions, review_context, ctx.exclusions)
        repair = {
            "triggered": False, "reasons": {}, "rounds": 0, "fallback": False,
            "initial_issues": 0, "remaining_issues": 0, "repaired": False,
            "kept_attempt": "initial", "skipped": "empty_terms",
        }
        ctx.ws.write_json("axiom.json", {"raw": raw, **derived, "repair": repair})
        _emit_axiom_discards(ctx, derived)
        ctx.ws.emit("axioms", "agent.call", "AxiomGeneration", "warn",
                    "绑定术语表为空，未调用模型，已生成兜底澄清",
                    data={"axioms": len(derived["axioms"]), "rules": len(derived["rules"])})
        ctx.finish_stage("axioms", "绑定术语表为空：未生成公理，已生成兜底澄清", outputs=["axiom.json"])
        return
    existing = ctx.ws.read_json("axiom.json") if ctx.ws.exists("axiom.json") else None
    if not isinstance(existing, dict):
        existing = None
    previous_status = (ctx.stage_records.get("axioms") or {}).get("status")
    if existing and (ctx.reused_from or ctx.resume) and previous_status != STAGE_STATUS_SKIPPED:
        raw = existing.get("raw")
        raw = raw if isinstance(raw, dict) else {}
        derived = derive_axioms(raw, terms, atoms, ctx.questions, ctx.decisions, review_context, ctx.exclusions)
        repair = {"triggered": False, "skipped": "reuse"}
        ctx.ws.write_json("axiom.json", {"raw": raw, **derived, "repair": repair})
        _emit_axiom_discards(ctx, derived)
        reused = ctx.reused_from or ctx.run_id
        detail = f"复用来源任务 {reused} 的抽取结果"
        if derived.get("discarded"):
            detail += f"；丢弃 {len(derived['discarded'])} 条未通过校验项"
        if derived.get("changes"):
            detail += "：" + "；".join(derived["changes"][:5])
        ctx.finish_stage("axioms", detail, reused_from=reused, outputs=["axiom.json"])
        return
    ctx.begin_stage("axioms")
    user = _dump({
        "questions": _domain_questions(ctx),
        "atoms": _model_atoms(atoms, ctx.claro_lang), "terms": terms, "context": aux_context(ctx.aux),
    })
    raw = await ctx.agent_json("axioms", "AxiomGeneration", prompts.AXIOM_SYSTEM, user,
                               key="axioms.generate")
    derived = derive_axioms(raw, terms, atoms, ctx.questions, ctx.decisions, review_context, ctx.exclusions)
    initial_issues = repair_issues(derived)
    repair = {
        "triggered": False, "reasons": {}, "rounds": 0, "fallback": False,
        "initial_issues": len(initial_issues), "remaining_issues": len(initial_issues),
        "repaired": False, "kept_attempt": "initial",
    }
    limit = max(0, int(config.AXIOM_REPAIR_ROUNDS))
    if initial_issues and limit and ctx.decisions:
        repair["skipped"] = "decisions"
    elif initial_issues and limit:
        repair["triggered"] = True
        repair["reasons"] = _repair_reason_counts(initial_issues)
        allowed_sources = [str(a.get("id")) for a in atoms if a.get("id")] + [
            str(q.get("id")) for q in ctx.questions if q.get("id")]
        best_raw, best_derived, best_issues, best_round = raw, derived, initial_issues, 0
        current_raw, current_issues = raw, initial_issues
        rounds = 0
        for round_no in range(1, limit + 1):
            rounds = round_no
            counts = _repair_reason_counts(current_issues)
            ctx.ws.emit("axioms", "axiom.retry", "AxiomGeneration", "warn",
                        f"公理校验发现 {len(current_issues)} 项问题，第 {round_no}/{limit} 轮重新生成",
                        "；".join(f"{reason} {count} 条" for reason, count in sorted(counts.items())),
                        data={"round": round_no, "limit": limit,
                              "issues": len(current_issues), "by_reason": counts})
            repair_user = _repair_user(ctx, atoms, terms, current_raw, current_issues,
                                       allowed_sources, round_no, limit)
            try:
                new_raw = await ctx.agent_json(
                    "axioms", "AxiomGeneration",
                    prompts.AXIOM_SYSTEM + prompts.AXIOM_REPAIR_SUFFIX, repair_user,
                    key=f"axioms.repair.{round_no}", attempts=1)
            except StageError as error:
                repair["fallback"] = True
                repair["fallback_error"] = error.code
                ctx.ws.emit("axioms", "axiom.repair.failed", "AxiomGeneration", "warn",
                            f"公理修复第 {round_no} 轮调用失败，回退到已有结果",
                            error.message,
                            data={"round": round_no, "code": error.code,
                                  "remaining": len(best_issues)})
                break
            new_derived = derive_axioms(new_raw, terms, atoms, ctx.questions, ctx.decisions,
                                        review_context, ctx.exclusions)
            new_issues = repair_issues(new_derived)
            if len(new_issues) < len(best_issues):
                best_raw, best_derived, best_issues, best_round = (
                    new_raw, new_derived, new_issues, round_no)
            current_raw, current_issues = new_raw, new_issues
            if not new_issues:
                break
        raw, derived, remaining_issues = best_raw, best_derived, best_issues
        repair["rounds"] = rounds
        repair["remaining_issues"] = len(remaining_issues)
        repair["repaired"] = not remaining_issues and rounds > 0
        repair["kept_attempt"] = "initial" if best_round == 0 else f"round-{best_round}"
        if repair["repaired"]:
            ctx.ws.emit("axioms", "axiom.repaired", "AxiomGeneration", "ok",
                        f"公理修复完成：经 {rounds} 轮重新生成，校验问题已清零",
                        data={"rounds": rounds, "initial_issues": len(initial_issues)})
        elif not repair.get("fallback"):
            counts = _repair_reason_counts(remaining_issues)
            ctx.ws.emit("axioms", "axiom.repair.failed", "AxiomGeneration", "warn",
                        f"公理修复 {rounds} 轮后仍有 {len(remaining_issues)} 项问题",
                        "；".join(f"{reason} {count} 条" for reason, count in sorted(counts.items())),
                        data={"rounds": rounds, "remaining": len(remaining_issues),
                              "by_reason": counts})
    ctx.ws.write_json("axiom.json", {"raw": raw, **derived, "repair": repair})
    _emit_axiom_discards(ctx, derived)
    pending = sum(1 for r in derived["rules"] if contract.review_pending(r))
    discarded_count = len(derived.get("discarded") or [])
    repair_rounds = repair.get("rounds", 0)
    notes = []
    if pending:
        notes.append(f"{pending} 条待确认规则")
    if discarded_count:
        notes.append(f"{discarded_count} 条丢弃")
    if repair_rounds:
        notes.append(f"修复 {repair_rounds} 轮")
    suffix = f"（{'，'.join(notes)}）" if notes else ""
    ctx.ws.emit("axioms", "agent.call", "AxiomGeneration", "ok",
                f"按 CQ 生成 {len(derived['axioms'])} 条原子公理{suffix}",
                data={"axioms": len(derived["axioms"]), "rules": len(derived["rules"]),
                      "discarded": discarded_count,
                      "repair_rounds": repair_rounds,
                      "repair_remaining": repair.get("remaining_issues", 0)})
    detail = f"{len(derived['axioms'])} 条原子公理"
    if discarded_count:
        detail += f"，丢弃 {discarded_count} 条未通过校验项"
    if repair.get("triggered"):
        detail += f"，公理修复 {repair['rounds']} 轮后剩余 {repair['remaining_issues']} 项问题"
    if derived["changes"]:
        detail += f"，应用 {len(derived['changes'])} 项用户决定"
    ctx.finish_stage("axioms", detail, outputs=["axiom.json"])


async def stage_tests(ctx: RunContext) -> None:
    terms = ctx.ws.read_json("cq_refined_terms.json") or {}
    derived = ctx.ws.read_json("axiom.json") or {}
    atoms = (ctx.ws.read_json("atoms.json") or {}).get("atoms") or []
    has_content = bool(terms.get("classes") or terms.get("object_properties") or terms.get("data_properties"))
    if ctx.mode == "fast" or not ctx.options.get("tests", True):
        reason = "skipped_fast" if ctx.mode == "fast" else "skipped_option"
        label = "快速模式主动跳过 TestGeneration 与 themis_test" if reason == "skipped_fast" else "自定义模式已关闭测试生成与 themis_test"
        ctx.ws.write_json("tests.json", {"tests": [], "skipped_reason": reason})
        ctx.skip_stage("tests", label)
        return
    if not has_content:
        ctx.ws.write_json("tests.json", {"tests": [], "skipped_reason": "skipped_no_valid_tests"})
        ctx.skip_stage("tests", "无有效领域内容，未生成测试表达式")
        return
    if ctx.ws.exists("tests.json") and (ctx.reused_from or ctx.resume):
        existing = ctx.ws.read_json("tests.json") or {"tests": []}
        adjusted = adjust_tests_for_decisions(existing, derived)
        ctx.ws.write_json("tests.json", adjusted)
        reused = ctx.reused_from or ctx.run_id
        ctx.finish_stage("tests", f"复用来源任务 {reused} 的测试表达式并按用户决定调整",
                         reused_from=reused, outputs=["tests.json"])
        return
    ctx.begin_stage("tests")
    terms_payload = {key: terms.get(key) or []
                     for key in ("classes", "object_properties", "data_properties")}
    user = _dump({
        "questions": _domain_questions(ctx),
        "atoms": _model_atoms(atoms, ctx.claro_lang),
        "terms": terms_payload,
    })
    raw = await ctx.agent_json("tests", "TestGeneration", prompts.TEST_SYSTEM, user,
                               key="tests.generate", max_tokens=config.LLM_MAX_TOKENS)
    data = normalize_tests(raw, ctx.questions, atoms)
    if ctx.decisions:
        data = adjust_tests_for_decisions(data, derived)
    ctx.ws.write_json("tests.json", data)
    supported = sum(1 for t in data["tests"] if t["syntax_supported"])
    ctx.ws.emit("tests", "agent.call", "TestGeneration",
                "ok" if data["tests"] else "warn",
                f"生成 {len(data['tests'])} 条 Themis 测试表达式（本地支持 {supported} 条）",
                data={"tests": len(data["tests"]), "supported": supported})
    ctx.finish_stage("tests", f"{len(data['tests'])} 条 Themis 测试", outputs=["tests.json"])


async def stage_generate(ctx: RunContext) -> None:
    terms = ctx.ws.read_json("cq_refined_terms.json") or {}
    derived = ctx.ws.read_json("axiom.json") or {}
    existing_answer = ctx.ws.read_json("answer.json") if ctx.ws.exists("answer.json") else None
    if not (terms.get("classes") or terms.get("object_properties") or terms.get("data_properties")):
        answer = normalize_answer(None, terms, derived, ctx.questions, base_answer=existing_answer,
                              exclusions=ctx.exclusions)
        _write_generated(ctx, answer)
        ctx.ws.emit("generate", "artifact.ready", "generate", "ok",
                    "无有效领域内容：已写出空候选与澄清项，未生成可交付初稿")
        ctx.finish_stage("generate", "无有效领域内容（候选与澄清项已生成，不交付空图）",
                         outputs=["answer.json", "draft_initial.owl", "draft.owl", "draft.ttl"])
        return
    if existing_answer and (ctx.reused_from or ctx.resume):
        reused = ctx.reused_from or ctx.run_id
        answer = normalize_answer(None, terms, derived, ctx.questions, base_answer=existing_answer,
                              exclusions=ctx.exclusions)
        _write_generated(ctx, answer)
        ctx.ws.emit("generate", "artifact.ready", "generate", "ok",
                    "沿用来源任务抽取结果，按用户确认重建 TBox（未再次发送给模型）")
        ctx.finish_stage("generate", f"沿用来源任务 {reused} 的抽取结果，按用户决定重建 TBox（未再次发送给模型）",
                         reused_from=reused, outputs=["answer.json", "draft_initial.owl", "draft.owl", "draft.ttl"])
        return
    ctx.begin_stage("generate")
    atom_data = ctx.ws.read_json("atoms.json") or {}
    raw_atoms = atom_data.get("atoms") if isinstance(atom_data, dict) else None
    atoms = [row for row in raw_atoms if isinstance(row, dict) and row.get("id") and row.get("cq_id")] \
        if isinstance(raw_atoms, list) else []
    test_data = ctx.ws.read_json("tests.json") or {}
    raw_tests = test_data.get("tests") if isinstance(test_data, dict) else None
    tests = [{"question_id": t.get("question_id"), "covers": t.get("covers"),
              "expression": t.get("expression")}
             for t in raw_tests if isinstance(t, dict) and t.get("expression")] \
        if isinstance(raw_tests, list) else []
    terms_payload = {key: terms.get(key) or []
                     for key in ("classes", "object_properties", "data_properties")}
    user = _dump({
        "questions": _domain_questions(ctx),
        "atoms": _model_atoms(atoms, ctx.claro_lang),
        "terms": terms_payload,
        "axioms": derived.get("axioms") or [],
        "rules": [{"kind": r.get("kind"), "question": r.get("question"),
                   "status": r.get("status"), "decision": r.get("decision"),
                   "subject": r.get("subject"), "predicate": r.get("predicate"),
                   "object": r.get("object")} for r in derived.get("rules") or []],
        "tests": tests,
        "base_uri": ctx.base_uri,
    })
    raw = await ctx.agent_json("generate", "OntoGeneration", prompts.ONTO_SYSTEM, user,
                               key="generate.ontology")
    answer = normalize_answer(raw, terms, derived, ctx.questions, exclusions=ctx.exclusions)
    stats = _write_generated(ctx, answer)
    ctx.ws.emit("generate", "agent.call", "OntoGeneration", "ok",
                f"生成 {stats['class_count']} 类 / {stats['object_property_count']} 对象属性 / "
                f"{stats['datatype_property_count']} 数据属性 / {stats['axiom_count']} 公理")
    ctx.ws.emit("generate", "artifact.ready", "generate", "ok",
                "draft_initial.owl 已写出（校验前快照）")
    ctx.finish_stage("generate",
                     f"{stats['class_count']} 类 / {stats['object_property_count']} 对象属性 / "
                     f"{stats['datatype_property_count']} 数据属性",
                     outputs=["answer.json", "draft_initial.owl", "draft.owl", "draft.ttl"])


def _write_generated(ctx: RunContext, answer: dict) -> dict:
    from .compiler import compile_answer, answer_stats
    ctx.ws.write_json("answer.json", answer)
    try:
        xml, ttl = compile_answer(answer, ctx.base_uri)
    except ValueError as error:
        raise StageError("compile_failed", f"结构化 Answer 无法序列化为 OWL：{error}") from error
    ctx.ws.write_text("draft_initial.owl", xml)
    ctx.ws.write_text("draft.owl", xml)
    ctx.ws.write_text("draft.ttl", ttl)
    stats = answer_stats(answer)
    ctx.stats.update(stats)
    return stats


async def correct_answer(ctx: RunContext, failing: dict, round_no: int, attempt: int,
                         current_answer: dict, derived: dict, terms: dict) -> dict | None:
    """调用 OntoCorrection 修复可修正缺陷；输出违反强制约束或与原文一致则拒绝。"""
    locked_before = mandatory_constraints(current_answer, derived.get("rules") or [])
    atom_data = ctx.ws.read_json("atoms.json") or {}
    raw_atoms = atom_data.get("atoms") if isinstance(atom_data, dict) else None
    atoms = [row for row in raw_atoms if isinstance(row, dict) and row.get("id") and row.get("cq_id")] \
        if isinstance(raw_atoms, list) else []
    test_data = ctx.ws.read_json("tests.json") or {}
    raw_tests = test_data.get("tests") if isinstance(test_data, dict) else None
    tests = [{"question_id": t.get("question_id"), "covers": t.get("covers"),
              "expression": t.get("expression")}
             for t in raw_tests if isinstance(t, dict) and t.get("expression")] \
        if isinstance(raw_tests, list) else []
    user = _dump({
        "questions": _domain_questions(ctx),
        "atoms": _model_atoms(atoms, ctx.claro_lang),
        "terms": terms,
        "axioms": derived.get("axioms") or [],
        "tests": tests,
        "base_uri": ctx.base_uri,
        "kind": contract.TOOL_LABELS.get(failing.get("tool"), str(failing.get("tool") or "")),
        "locked_constraints": locked_before,
        "answer": current_answer,
        "failed_check": {
            "tool": failing.get("tool"), "code": failing.get("code"),
            "summary": failing.get("summary"), "detail": failing.get("detail"),
            "data": failing.get("data"),
        },
    })
    key = f"correct.r{round_no}.{failing.get('tool')}.{attempt}"
    raw = await ctx.agent_json("validate", "OntoCorrection", prompts.CORRECTION_SYSTEM, user,
                               key=key, max_tokens=config.LLM_MAX_TOKENS)
    # 修正不得重新引入生成阶段已拒绝或隔离的属性。
    accepted = {p["local_name"] for p in current_answer.get("object_properties") or []}
    allowed_terms = {**terms, "object_properties": [
        p for p in terms.get("object_properties") or [] if p["local_name"] in accepted
    ]}
    candidate = normalize_correction(raw, allowed_terms, current_answer, ctx.questions,
                                     exclusions=ctx.exclusions)
    if not constraints_preserved(locked_before, candidate, derived.get("rules") or []):
        ctx.ws.emit("validate", "agent.failed", "OntoCorrection", "warn",
                    "模型修正试图改动已确认的强制约束，已拒绝本次修正")
        return None
    if json.dumps(candidate, sort_keys=True, ensure_ascii=False) == json.dumps(
            current_answer, sort_keys=True, ensure_ascii=False):
        return None
    return candidate


def change_summary(before: dict, after: dict) -> list[str]:
    """修正前后的中文差异说明。"""
    changes = []
    before_classes = {c["local_name"] for c in before.get("classes") or []}
    after_classes = {c["local_name"] for c in after.get("classes") or []}
    for added in sorted(after_classes - before_classes):
        changes.append(f"新增类 {added}")
    for removed in sorted(before_classes - after_classes):
        changes.append(f"移除类 {removed}")
    before_rels = {(r["subject"], r["predicate"], r["object"]): r.get("cardinality", "optional")
                   for r in before.get("relations") or []}
    after_rels = {(r["subject"], r["predicate"], r["object"]): r.get("cardinality", "optional")
                  for r in after.get("relations") or []}
    for key, card in after_rels.items():
        if key not in before_rels:
            changes.append(f"新增关系 {key[0]} → {key[1]} → {key[2]}")
        elif before_rels[key] != card:
            changes.append(f"关系 {key[0]} → {key[1]} → {key[2]} 的约束由 {before_rels[key]} 改为 {card}")
    for key in before_rels:
        if key not in after_rels:
            changes.append(f"移除关系 {key[0]} → {key[1]} → {key[2]}")
    before_sub = {(s["sub"], s["sup"]) for s in before.get("subclasses") or []}
    after_sub = {(s["sub"], s["sup"]) for s in after.get("subclasses") or []}
    for added in sorted(after_sub - before_sub):
        changes.append(f"新增继承 {added[0]} ⊑ {added[1]}")
    for removed in sorted(before_sub - after_sub):
        changes.append(f"移除继承 {removed[0]} ⊑ {removed[1]}")
    return changes or ["无结构变化"]
