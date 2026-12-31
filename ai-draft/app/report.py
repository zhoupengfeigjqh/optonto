"""报告与溯源：逐题结论、provenance.json、report.md（严格区分业务事实/AI 推断/用户确认/技术验证）。"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import datetime

import contract

from . import claro
from .coverage import diagnostic_lines as _coverage_diagnostic_lines

ORIGIN_LABELS = {
    "user_question": "原题明确表述",
    "user_confirmed": "用户确认",
    "ai_inferred": "AI 推断",
    "ai_corrected": "自动修正",
    "user": "业务事实（原题）",
}
def _atom_claro_label(atom: dict) -> str:
    """报告/快照里的 CLaRO 展示文案：新编号型 #n · 模板原文，T0 区分跳过/未匹配，旧值原样。"""
    value = str(atom.get("claRO") or "").strip()
    if value.isdigit():
        text = str(atom.get("claRO_text") or "").strip()
        return f"CLaRO #{value}" + (f" · {text}" if text else "")
    if value == "T0":
        reason = str(atom.get("claRO_reason") or "").strip()
        return "跳过原子化" if reason == "atomic_disabled" else "未匹配"
    return value or "—"


def axiom_text(axiom: dict) -> str:
    kind = axiom.get("kind")
    if kind == "subclass":
        return f"{axiom.get('subject_label')} ⊑ {axiom.get('object_label')}"
    if kind == "disjoint":
        return f"{axiom.get('subject_label')} ⊥ {axiom.get('object_label')}（互斥）"
    if kind == "equivalent":
        return f"{axiom.get('subject_label')} ≡ {axiom.get('object_label')}（等价）"
    if kind == "subproperty":
        return f"{axiom.get('subject_label')} ⊑ {axiom.get('object_label')}（属性）"
    if kind == "inverse":
        return f"{axiom.get('subject_label')} inverseOf {axiom.get('object_label')}"
    if kind == "characteristic":
        return f"{axiom.get('subject_label')} : {axiom.get('object_label') or axiom.get('object')}"
    if kind == "restriction":
        subj = axiom.get("subject_label") or axiom.get("subject")
        pred = axiom.get("predicate_label") or axiom.get("predicate")
        obj = axiom.get("object_label") or axiom.get("object") or ""
        target = f"{pred}（{obj}）" if (axiom.get("property_kind") == "data_property"
                                        or str(obj).startswith("xsd:")) else f"{pred}.{obj}"
        op, value = axiom.get("operator"), axiom.get("value")
        if op == "some":
            return f"{subj} ⊑ ∃{target}"
        if op == "only":
            return f"{subj} ⊑ ∀{target}"
        if op == "min":
            return f"{subj} ⊑ ≥{value} {target}"
        if op == "max":
            return f"{subj} ⊑ ≤{value} {target}"
        if op == "exactly":
            return f"{subj} ⊑ ={value} {target}"
    if kind == "data_property":
        return f"{axiom.get('subject_label')} · {axiom.get('predicate_label')} → {axiom.get('object_label')}"
    card = axiom.get("cardinality", "optional")
    subj, pred, obj = axiom.get("subject_label") or axiom.get("subject"), axiom.get("predicate_label") or axiom.get("predicate"), axiom.get("object_label") or axiom.get("object")
    if axiom.get("max_cardinality") == 1:
        bound = "恰好一个" if card == "required" else "最多一个，可为空"
        return f"{subj} ⊑ ≤1 {pred}.{obj}（{bound}）"
    if card == "required":
        return f"{subj} ⊑ ∃{pred}.{obj}（至少一个）"
    if card == "forbidden":
        return f"{subj} 禁止 {pred} {obj}（最大数量 0）"
    return f"{subj} —{pred}→ {obj}（只保留关系，未加最低数量限制）"


def final_axioms(derived: dict, answer: dict) -> list[dict]:
    """按最终编译输入重建公理清单，保留原题证据和修正来源。"""
    labels = {c["local_name"]: c["label"] for c in answer.get("classes") or []}
    original = {a["axiom_id"]: a for a in derived.get("axioms") or []}
    result = []
    for row in answer.get("subclasses") or []:
        sub, sup = row["sub"], row["sup"]
        if sub == sup or sub not in labels or sup not in labels:
            continue
        source = original.get(row.get("axiom_id"), {})
        result.append({**source, "axiom_id": row.get("axiom_id") or f"sub-{sub}-{sup}",
                       "kind": "subclass", "subject": sub, "subject_label": labels[sub],
                       "object": sup, "object_label": labels[sup], "predicate": "",
                       "origin": row.get("origin", "ai_inferred"), "rationale": row.get("rationale", ""),
                       "question_ids": row.get("sources") or []})
    properties = {p["local_name"] for p in answer.get("object_properties") or []}
    for row in answer.get("relations") or []:
        if row["predicate"] not in properties or row["subject"] not in labels or row["object"] not in labels:
            continue
        source = original.get(row.get("axiom_id"), {})
        result.append({**source, **row, "kind": "object_property",
                       "sources": source.get("sources", row.get("sources", [])),
                       "question_ids": row.get("sources") or []})
    data = {(p["domain"], p["local_name"], p["range"]) for p in answer.get("data_properties") or []}
    result.extend(a for a in original.values() if a["kind"] == "data_property"
                  and (a["subject"], a["predicate"], a["object"]) in data)
    for kind, key in (("disjoint", "disjoints"), ("equivalent", "equivalents"),
                      ("subproperty", "subproperties"), ("inverse", "inverses"),
                      ("characteristic", "characteristics")):
        for row in answer.get(key) or []:
            source = original.get(row.get("axiom_id"), {})
            result.append({**source, **row, "kind": kind,
                           "sources": source.get("sources", row.get("sources", [])),
                           "question_ids": row.get("sources") or []})
    for row in answer.get("restrictions") or []:
        source = original.get(row.get("axiom_id"), {})
        result.append({**source, **row, "kind": "restriction",
                       "sources": source.get("sources", row.get("sources", [])),
                       "question_ids": row.get("sources") or []})
    return result


def build_questions(*, questions: list[dict], atoms: list[dict], terms: dict, derived: dict,
                    tests_data: dict | None, themis_check: dict | None,
                    coverage_result: dict | None, answer: dict, claro_lang="zh",
                    exclusions: list[dict] | None = None) -> list[dict]:
    """逐题生成结构化结论（前端、历史、报告共用同一份结果）。"""
    atoms_by_q = defaultdict(list)
    for atom in atoms or []:
        atoms_by_q[atom.get("cq_id")].append(atom)
    rules_by_q = defaultdict(list)
    for rule in derived.get("rules") or []:
        rules_by_q[rule.get("question_id")].append(rule)
    coverage_q = (coverage_result or {}).get("questions") or {}
    tests_list = (tests_data or {}).get("tests") or []
    themis_results = ((themis_check or {}).get("data") or {}).get("results") or []
    results_by_q = defaultdict(list)
    for row in themis_results:
        results_by_q[row.get("question_id")].append(row)
    skipped_reason = (tests_data or {}).get("skipped_reason") or ((themis_check or {}).get("code"))

    output = []
    compiled_properties = {p["local_name"] for p in answer.get("object_properties") or []}
    for question in questions or []:
        qid = question["id"]
        q_atoms = atoms_by_q.get(qid, [])
        atom_ids = {a["id"] for a in q_atoms}
        q_terms_classes = [
            {"local_name": c["local_name"], "label": c["label"], "aliases": c.get("aliases") or []}
            for c in terms.get("classes") or []
            if atom_ids & set(c.get("sources") or []) or qid in (c.get("question_ids") or [])
        ]
        q_terms_obj = [
            {"local_name": p["local_name"], "label": p["label"], "aliases": p.get("aliases") or [],
             "domain": p.get("domain"), "range": p.get("range")}
            for p in terms.get("object_properties") or []
            if p["local_name"] in compiled_properties
            if atom_ids & set(p.get("sources") or []) or qid in (p.get("question_ids") or [])
        ]
        q_terms_data = [
            {"local_name": p["local_name"], "label": p["label"], "aliases": p.get("aliases") or [],
             "domain": p.get("domain"), "range": p.get("range")}
            for p in terms.get("data_properties") or []
            if atom_ids & set(p.get("sources") or []) or qid in (p.get("question_ids") or [])
        ]
        rules = []
        pending_items = []
        decision_parts = []
        for rule in rules_by_q.get(qid, []):
            item = dict(rule)
            rules.append(item)
            if contract.review_pending(rule):
                text = rule.get("question", "")
                pending_items.append(text)
            elif rule.get("decision"):
                piece = f"{rule.get('question', '')} → {(rule.get('choice_labels') or {}).get(rule['decision']) or contract.choice_label(rule['kind'], rule['decision'])}"
                if rule.get("supplement"):
                    piece += f"（补充：{rule['supplement']}）"
                decision_parts.append(piece)
        written = []
        for axiom in derived.get("axioms") or []:
            if qid not in (axiom.get("question_ids") or []):
                continue
            written.append({
                "axiom_id": axiom.get("axiom_id"), "kind": axiom.get("kind"),
                "text": axiom_text(axiom), "max_cardinality": axiom.get("max_cardinality"), "cardinality": axiom.get("cardinality"),
                "origin": axiom.get("origin"), "origin_label": ORIGIN_LABELS.get(axiom.get("origin"), "AI 推断"),
                "rationale": axiom.get("rationale", ""),
            })
        coverage = coverage_q.get(qid) or {"state": "missing", "atoms": [], "missing_terms": [],
                                           "missing_relations": [], "summary": "未评估覆盖"}
        q_tests = [t for t in tests_list if t.get("question_id") == qid]
        q_results = results_by_q.get(qid, [])
        merged_tests = []
        for row in q_results:
            merged_tests.append({
                "test_id": row.get("test_id"), "expression": row.get("expression"),
                "verdict": row.get("verdict"), "outcome": row.get("outcome"),
                "reason": row.get("reason") or "", "executed": bool(row.get("executed")),
            })
        for test in q_tests:
            if not any(r.get("test_id") == test.get("test_id") or r.get("expression") == test.get("expression")
                       for r in merged_tests):
                merged_tests.append({
                    "test_id": test.get("test_id"), "expression": test.get("expression"),
                    "verdict": None, "outcome": "not_executed", "reason": "", "executed": False,
                })
        effective = sum(1 for t in merged_tests if t.get("executed") and t.get("verdict") in contract.THEMIS_VERDICTS)
        passed = sum(1 for t in merged_tests if t.get("outcome") == "passed")
        failed = sum(1 for t in merged_tests if t.get("outcome") == "failed")
        errors = sum(1 for t in merged_tests if t.get("outcome") == "error")
        unsupported = sum(1 for t in merged_tests if t.get("outcome") == "unsupported")
        if failed:
            test_state = "failed"
            test_summary = f"{passed}/{effective} 条有效测试通过，{failed} 条未通过"
        elif effective and passed == effective and not errors and not unsupported:
            test_state = "passed"
            test_summary = f"{passed}/{effective} 条有效测试通过"
        elif effective:
            test_state = "partial"
            test_summary = f"{passed}/{effective} 条有效测试通过，另有 {errors + unsupported} 条未执行/语法不支持"
        else:
            test_state = "unverified"
            reason_text = contract.SKIP_CODES.get(skipped_reason, "未执行或未生成有效测试")
            test_summary = f"无有效测试（{reason_text}），业务规则未验证"
        extracted = bool(q_atoms or q_terms_classes or q_terms_obj or q_terms_data)
        pending_confirmation = any(map(contract.review_pending, rules))
        confirmed = (not pending_confirmation) and any(r.get("status") == "decided" for r in rules)
        written_flag = bool(written) or any(qid in (item.get("sources") or [])
            for pool in ("classes", "object_properties", "data_properties") for item in answer.get(pool) or [])
        verified = test_state == "passed"
        verified_scope_parts = []
        if verified:
            verified_scope_parts.append("该题有效 Themis 测试全部通过（仅覆盖已建模的类与关系）")
        elif test_state == "failed":
            verified_scope_parts.append("该题存在 Themis 测试未通过，规则待修正")
        else:
            verified_scope_parts.append("该题未获得有效测试判定，业务规则未验证")
        if coverage.get("state") in ("partial", "missing"):
            verified_scope_parts.append("覆盖不足：" + coverage.get("summary", ""))
        output.append({
            "id": qid, "original_id": question.get("original_id"), "line": question.get("line"),
            "text": question.get("text", ""), "fingerprint": question.get("fingerprint", ""),
            "atoms": [{"id": a["id"], "text": a.get("text", ""), "claRO": a.get("claRO", ""),
                       "claRO_text": a.get("claRO_text") or claro.template_text(a.get("claRO"), claro_lang),
                       "claRO_reason": a.get("claRO_reason", ""),
                       "question_type": a.get("question_type", "domain")} for a in q_atoms],
            "terms": {"classes": q_terms_classes, "object_properties": q_terms_obj,
                      "data_properties": q_terms_data},
            "rules": rules,
            "pending_items": pending_items,
            "decision_text": "；".join(decision_parts) if decision_parts else "无用户确认的变更",
            "axioms_written": written,
            "coverage": {
                "state": coverage.get("state"),
                "terms_checked": coverage.get("terms_checked") or [],
                "missing_terms": coverage.get("missing_terms") or [],
                "summary": coverage.get("summary", ""),
            },
            "effective_tests": {
                "count": effective, "passed": passed, "failed": failed,
                "state": test_state, "summary": test_summary, "tests": merged_tests,
            },
            "statuses": {
                "extracted": extracted, "pending_confirmation": pending_confirmation,
                "confirmed": confirmed, "written": written_flag, "verified": verified,
            },
            "verification_scope": "；".join(verified_scope_parts),
            "exclusions": [
                {"signature": item.get("signature"), "axiom_id": item.get("axiom_id"),
                 "text": item.get("text", ""), "reason": item.get("reason", "")}
                for item in exclusions or []
                if qid in (item.get("sources") or [])
            ],
        })
    return output


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_provenance(*, ctx, derived: dict, question_items: list[dict],
                     coverage_result: dict, checks: list[dict],
                     corrections: list[dict], final_files: dict[str, str],
                     delivery: dict, status: str, conflict: dict | None = None,
                     exclusions: list[dict] | None = None, actions: list[dict] | None = None) -> dict:
    tested = []
    for item in question_items:
        for test in (item.get("effective_tests") or {}).get("tests") or []:
            tested.append({
                "question_id": item["id"], **test,
            })
    return {
        "run_id": ctx.run_id,
        "status": status,
        "delivery_status": delivery.get("delivery_status"),
        "flags": delivery.get("flags") or [],
        "base_uri": ctx.base_uri,
        "mode": ctx.mode, "options": ctx.options,
        "claro_lang": ctx.claro_lang,
        "coverage_diagnostics": coverage_result.get("diagnostics") or {},
        "provider": ctx.provider, "model": ctx.model,
        "created_at": ctx.started_at,
        "parent_run_id": ctx.parent_run_id,
        "conflict": conflict,
        "exclusions": exclusions or [],
        "actions": actions or [],
        "changes": derived.get("changes") or [],
        "questions": [
            {"id": q["id"], "text": q["text"], "fingerprint": q["fingerprint"],
             "atoms": q.get("atoms"), "rules": q.get("rules"),
             "statuses": q.get("statuses"), "coverage": q.get("coverage"),
             "axioms_written": q.get("axioms_written")}
            for q in question_items
        ],
        "terms": {
            "classes": ctx.ws.read_json("cq_refined_terms.json") or {},
            "identified": ctx.ws.read_json("cq_identified_terms.json") or {},
        },
        "axioms": derived.get("axioms") or [],
        "tests": tested,
        "corrections": corrections,
        "checks": checks,
        "evidence_notes": [
            "业务事实（原题/原句强制表述）、AI 推断、用户确认与工具技术验证分别标注，不互相替代。",
            "溯源单独记录于 provenance.json，不生成含个体的溯源本体。",
        ],
        "final_files": {name: _sha256(content) for name, content in final_files.items()},
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def _status_table(question_items: list[dict]) -> list[str]:
    def mark(flag: bool) -> str:
        return "是" if flag else "—"
    lines = ["| 题号 | 已提取 | 待确认 | 已确认 | 已写入 | 已验证 | 覆盖 |",
             "|---|---|---|---|---|---|---|"]
    for q in question_items:
        s = q.get("statuses") or {}
        lines.append(
            f"| {q['id']} | {mark(s.get('extracted'))} | {mark(s.get('pending_confirmation'))} | "
            f"{mark(s.get('confirmed'))} | {mark(s.get('written'))} | {mark(s.get('verified'))} | "
            f"{(q.get('coverage') or {}).get('state', '—')} |"
        )
    return lines


def build_report_markdown(*, run_id: str, status: str, delivery: dict | None,
                          error: dict | None, stages: list[dict], question_items: list[dict],
                          checks: list[dict], derived: dict, corrections: list[dict],
                          provider: str, model: str, mode: str, base_uri: str,
                          aux: dict | None, started_at: str = "", finished_at: str = "",
                          scope_note: str = "",
                          coverage_diagnostics: dict | None = None,
                          conflict: dict | None = None, exclusions: list[dict] | None = None,
                          actions: list[dict] | None = None,
                          revision: dict | None = None) -> str:
    lines = ["# AI 初稿报告", ""]
    lines.append(f"- 任务：`{run_id}`")
    lines.append(f"- 状态：{status}")
    if delivery:
        lines.append(f"- 交付结论：**{delivery.get('conclusion') or contract.DELIVERY_STATUSES.get(delivery.get('delivery_status'), {}).get('label', '')}**")
        flags = delivery.get("flags") or []
        if flags:
            lines.append(f"- 问题标记：{', '.join(flags)}")
    lines.append(f"- 模型：{contract.PROVIDER_LABELS.get(provider, provider)} · `{model}`")
    lines.append(f"- 模式：{contract.MODE_LABELS.get(mode, mode)}；Base URI：`{base_uri}`")
    if started_at:
        lines.append(f"- 时间：{started_at}" + (f" → {finished_at}" if finished_at else ""))
    lines.append("")
    lines.append("## 结论与边界")
    if error:
        lines.append(f"任务未完成：{error.get('message', '')}（错误码：{error.get('code', '')}）。")
        details = error.get("details") or []
        if details:
            lines.append("")
            lines.append("### 存在 specification 的 CQ（已阻断）")
            for item in details:
                lines.append(f"- {item.get('cq_id', '')}：{item.get('question', '')}")
                for atom in item.get("atoms") or []:
                    lines.append(f"  - {atom.get('id', '')}：{atom.get('text', '')}")
                if item.get("suggestion"):
                    lines.append(f"  - 修改建议：{item['suggestion']}")
        lines.append("")
        lines.append("本报告为诊断报告；未完成全部校验，不构成任何通过结论。已保留输入、已完成阶段产物与事件，可重新运行。")
    elif delivery and delivery.get("delivery_status") == "needs_clarification":
        lines.append("原题缺少必要信息或没有有效领域内容，**需要澄清**。仅提供候选解释、澄清问题与诊断，未生成可交付主文件。")
        lines.append("")
        lines.append("请在「业务复核」中按问题作答，或改写问题后重新生成；补充上下文后可再次生成初稿。")
    elif delivery and delivery.get("delivery_status") == "not_compliant":
        lines.append("最终文件未满足必须通过的格式、TBox/个体、OWL 2 DL 结构或逻辑一致性检查（或必要工具不可用），**未生成合规文件**。仅提供诊断，不提供主文件下载。")
        lines.append("")
        lines.append("请根据下方失败原因修改输入或重试；任何修正后都会重新检查。")
    elif delivery and delivery.get("delivery_status") == "pending_review":
        lines.append("已生成合规 TBox 初稿，但**仍存在业务歧义、缺失关系或测试失败**（有待确认项）。请先查看具体问题，确认后修改并重新生成新稿；原稿与选择依据保留。")
    elif delivery and delivery.get("delivery_status") == "partial_checks":
        lines.append("已生成 TBox 初稿，但**部分检查未执行或缺少有效测试**。受影响题目与原因见下方；可下载审阅，但未验证内容不得视为通过。")
    elif delivery and delivery.get("delivery_status") == "passed_auto":
        lines.append("全部应执行检查通过，且无待确认项。**已通过自动检查，建议业务复核**；技术检查不能替代业务确认。")
    else:
        lines.append("任务未成功完成校验，仅提供诊断。")
    lines.append("")
    lines.append("数据边界：本初稿仅含 TBox（类、对象属性、数据属性及其公理），不含实例或命名个体；不写入 ontology.yaml，不合并或部署版本。文档下载 ZIP 仅收录 draft.owl 和 draft.ttl，不含原件、初始快照与日志。报告含业务内容，分享前请复核。")
    if scope_note:
        lines.append("")
        lines.append("验证范围：" + scope_note)
    if aux:
        pieces = [f"{contract.AUX_CATEGORIES[k]['label']} {len(str(aux.get(k) or ''))} 字符"
                  for k in contract.AUX_CATEGORIES if str(aux.get(k) or "").strip()]
        if pieces:
            lines.append("")
            lines.append("辅助资料（本地解析量，实际发送受预算和阶段复用限制）：" + "；".join(pieces))
    lines.append("")
    lines.append("## 逐题状态汇总")
    lines.extend(_status_table(question_items) if question_items else ["（无题目）"])
    diag_lines = _coverage_diagnostic_lines(coverage_diagnostics)
    if diag_lines:
        lines.append("")
        lines.append("## 覆盖诊断")
        lines.extend(f"- {line}" for line in diag_lines)
    lines.append("")
    lines.append("## 逐题审阅")
    for q in question_items:
        lines.append(f"### {q['id']}：{q['text']}")
        lines.append(f"- 业务事实（原题）：{q['text']}" + (f"（原行号 {q['line']}）" if q.get("line") else ""))
        if q.get("atoms"):
            lines.append("- 原子 CQ（AI 拆解）：" + "；".join(
                f"{a['id']} {a['text']}（{_atom_claro_label(a)}，{a['question_type']}）" for a in q["atoms"]))
        terms = q.get("terms") or {}
        term_texts = ([f"类：{c['label']}" for c in terms.get("classes") or []]
                      + [f"对象属性：{p['label']}" for p in terms.get("object_properties") or []]
                      + [f"数据属性：{p['label']}" for p in terms.get("data_properties") or []])
        lines.append("- 术语绑定：" + ("、".join(term_texts) if term_texts else "未提取到术语"))
        lines.append(f"- 用户确认：{q.get('decision_text')}")
        pending = q.get("pending_items") or []
        lines.append("- 待确认项：" + ("；".join(pending) if pending else "无"))
        if q.get("axioms_written"):
            lines.append("- 实际写入公理：")
            for axiom in q["axioms_written"]:
                lines.append(f"  - {axiom['text']}（依据：{axiom.get('origin_label', 'AI 推断')}"
                             + (f"；理由：{axiom['rationale']}" if axiom.get("rationale") else "") + "）")
        else:
            lines.append("- 实际写入公理：无")
        lines.append(f"- 覆盖：{q['coverage'].get('summary', '')}")
        lines.append(f"- 测试与技术验证：{q['effective_tests'].get('summary', '')}")
        if q.get("effective_tests", {}).get("tests"):
            for test in q["effective_tests"]["tests"]:
                verdict = test.get("verdict") or test.get("outcome")
                lines.append(f"  - `{test.get('expression')}` → {verdict}"
                             + (f"（{test.get('reason')}）" if test.get("reason") else ""))
        lines.append(f"- 验证范围：{q.get('verification_scope', '')}")
        lines.append("")
    lines.append("## 校验矩阵与未执行原因")
    if checks:
        latest = {}
        for check in checks:
            latest[check.get("tool")] = check
        for tool in contract.TOOL_KEYS:
            check = latest.get(tool)
            if not check:
                lines.append(f"- {contract.TOOL_LABELS[tool]}：未执行")
                continue
            lines.append(f"- {contract.TOOL_LABELS[tool]}：{check.get('kind')} / {check.get('code')} — {check.get('summary', '')}")
            if check.get("detail") and check.get("tool") != "oops_scan":
                for row in str(check["detail"]).splitlines()[:8]:
                    lines.append(f"  - {str(row).lstrip('- ')}")
            findings = (check.get("data") or {}).get("findings") or []
            for finding in findings[:12]:
                label = finding.get("code") or f"P{finding.get('rule')}"
                target = "、".join(finding.get("resources") or []) or finding.get("accomp") or "本体层面"
                lines.append(f"  - {label} [{finding.get('importance')}] {finding.get('title')}：{target}")
    else:
        lines.append("未进入校验阶段。")
    lines.append("")
    lines.append("## 自动修正记录")
    if corrections:
        for item in corrections:
            lines.append(f"- 第 {item.get('round')} 轮 · 触发工具 {contract.TOOL_LABELS.get(item.get('tool'), item.get('tool'))}"
                         f"（第 {item.get('attempt')} 次尝试）：{'；'.join(item.get('changes') or [])}")
    else:
        lines.append("无自动修正。")
    lines.append("")
    lines.append("## 阶段执行情况")
    for stage in stages:
        if stage.get("status") == "wait":
            continue
        reused = f"（复用：{stage.get('reused_from')}）" if stage.get("reused_from") else ""
        duration = f"，耗时 {stage.get('duration_ms')} ms" if stage.get("duration_ms") is not None else ""
        lines.append(f"- {contract.STAGE_LABELS.get(stage.get('key'), stage.get('key'))}：{stage.get('status')}{reused}{duration} — {stage.get('detail', '')}")
    lines.append("")
    if conflict is not None:
        lines.append("## 冲突定位")
        complete_text = "完整" if conflict.get("complete") else "未完成或降级"
        lines.append(f"- 冲突类型：{conflict.get('code', '')}；完整度：{complete_text}")
        if conflict.get("detail"):
            lines.append(f"- 说明：{conflict['detail']}")
        for row in conflict.get("candidates") or []:
            warning = ""
            if row.get("locked") or row.get("origin") in contract.LOCKED_ORIGINS:
                warning = "（用户确认/原文强制，排除前请确认）"
            lines.append(f"- 单条候选：{row.get('text', '')}{warning}")
        for group in conflict.get("groups") or []:
            lines.append(f"- 冲突集 {group.get('group_id', '')}：")
            for row in group.get("axioms") or []:
                lines.append(f"  - {row.get('text', '')}")
        lines.append("")
    lines.append("## 事后修改记录")
    if revision and revision.get("kind") == "exclusions":
        lines.append(f"- 本次为确定性排除修订：复用任务 `{revision.get('source_run_id', '')}`，未调用模型。")
    if exclusions:
        for item in exclusions:
            applied = "已应用（命中）" if item.get("applied") else "未命中（未应用）"
            note = f"；说明：{item.get('note')}" if item.get("note") else ""
            reason = contract.EXCLUSION_REASON_LABELS.get(item.get("reason"), item.get("reason", ""))
            lines.append(
                f"- {item.get('text', '')}（来源：{item.get('source_run_id', '') or '—'}；"
                f"原因：{reason}{note}；{applied}）")
    else:
        lines.append("无人工排除。")
    lines.append("")
    lines.append("## 未决问题与下一步")
    legacy_mode = actions is None
    if not legacy_mode:
        for action in actions or []:
            lines.append(f"- {action.get('title', '')}：{action.get('detail', '')}")
        if not actions:
            lines.append("- 无未决项。")
    else:
        unresolved = []
        for q in question_items:
            for item in q.get("pending_items") or []:
                unresolved.append(f"{q['id']}：{item}")
            if (q.get("coverage") or {}).get("state") in ("partial", "missing"):
                unresolved.append(f"{q['id']}：{(q.get('coverage') or {}).get('summary', '')}")
            if (q.get("effective_tests") or {}).get("state") == "failed":
                unresolved.append(f"{q['id']}：{(q.get('effective_tests') or {}).get('summary', '')}")
        latest_by_tool = {row.get("tool"): row for row in checks or [] if row.get("tool")}
        for tool in contract.VALIDATION_ORDER:
            row = latest_by_tool.get(tool)
            if tool not in contract.MANDATORY_TOOLS and row and row.get("kind") == "fail":
                unresolved.append(f"{contract.TOOL_LABELS.get(tool, tool)}未通过：{row.get('summary', '')}")
        lines.extend(f"- {item}" for item in unresolved) if unresolved else lines.append("- 无未决项。")
    lines.append("")
    lines.append("## 诊断信息")
    diagnostics = []
    if not legacy_mode:
        for q in question_items:
            if (q.get("coverage") or {}).get("state") in ("partial", "missing"):
                diagnostics.append(f"{q['id']}：{(q.get('coverage') or {}).get('summary', '')}")
            if (q.get("effective_tests") or {}).get("state") == "failed":
                diagnostics.append(f"{q['id']}：{(q.get('effective_tests') or {}).get('summary', '')}")
        latest_by_tool = {row.get("tool"): row for row in checks or [] if row.get("tool")}
        for tool in contract.VALIDATION_ORDER:
            row = latest_by_tool.get(tool)
            if tool not in contract.MANDATORY_TOOLS and row and row.get("kind") == "fail":
                diagnostics.append(f"{contract.TOOL_LABELS.get(tool, tool)}未通过：{row.get('summary', '')}")
    discarded = (derived or {}).get("discarded") or []
    if discarded:
        counts = {}
        for row in discarded:
            reason = str(row.get("reason") or "unknown")
            counts[reason] = counts.get(reason, 0) + 1
        discarded_line = (
            f"已丢弃未通过校验的公理/澄清：{len(discarded)} 条（"
            + "、".join(f"{reason} {count} 条" for reason, count in sorted(counts.items()))
            + "），明细见 axiom.json")
        if legacy_mode:
            lines.append(f"- {discarded_line}")
        else:
            diagnostics.append(discarded_line)
    repair = (derived or {}).get("repair") or {}
    if repair.get("triggered"):
        reason_counts = repair.get("reasons") or {}
        reason_text = "、".join(f"{reason} {count} 项" for reason, count in sorted(reason_counts.items()))
        line = (f"公理修复：触发 {repair.get('initial_issues', 0)} 项（{reason_text}）"
                f"→ 重试 {repair.get('rounds', 0)} 轮后剩余 {repair.get('remaining_issues', 0)} 项")
        if repair.get("fallback"):
            line += "（修复调用失败，已回退到上一版结果）"
        if legacy_mode:
            lines.append(f"- {line}")
        else:
            diagnostics.append(line)
    if diagnostics:
        lines.extend(f"- {line}" for line in diagnostics)
    else:
        lines.append("- 无诊断项。")
    lines.append("")
    return "\n".join(lines) + "\n"
