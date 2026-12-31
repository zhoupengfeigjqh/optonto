"""原子公理推导、规则与用户决定应用（确定性，不调用模型）。

事实（原文强制表述、用户决定）与 AI 推断分开标注；未明确强制的关系默认可空并提供可选的最低数量规则；
暂不确定不删除已知关系或隐式删除强制规则。
"""
from __future__ import annotations

import re
from collections import defaultdict

import contract
from . import exclusions as exclusion_lib
from .reviews import apply_reviews
from .rules import (
    DATA_CHARACTERISTICS, FORBIDDEN_RE, MANDATORY_RE,
    OBJECT_CHARACTERISTICS, atom_questions, norm, normalize_characteristic,
    normalize_restriction_operator, normalize_xsd, parse_restriction_value,
)

# ─── 原子公理推导、规则与决定 ────────────────────────────────────────────────


def _text_is_mandatory(text: str) -> bool:
    return bool(MANDATORY_RE.search(text or ""))


def _text_is_forbidden(text: str) -> bool:
    return bool(FORBIDDEN_RE.search(text or ""))


def _number_pattern(value: int) -> str:
    names = {0: ["零"], 1: ["一"], 2: ["二", "两"], 3: ["三"], 4: ["四"], 5: ["五"],
             6: ["六"], 7: ["七"], 8: ["八"], 9: ["九"], 10: ["十"]}
    parts = [str(value)] + names.get(value, [])
    return "(?:" + "|".join(parts) + ")"


_CLAUSE_SPLIT_RE = re.compile("[，,。；;]")
_QUESTION_CLAUSE_RE = re.compile("是否|不必|不一定|必须吗|[?？]")
_AMBIGUOUS_CLAUSE_RE = re.compile("也可以|并且|同时|或者|以及")
_UPPER_ONE_RE = re.compile(r"只能.{0,8}一|最多.{0,8}一|至多.{0,8}一|单一|唯一")
_ONLY_COUNT_RE = re.compile(
    r"(?:只能|仅能|只允许|仅允许|只可|仅可).{0,8}(?:\d+|[一二两三四五六七八九十]+)[个种件项条名家张份]")


def _clauses(texts) -> list[str]:
    """按标点拆分子句；疑问句和多关系连接词子句不作证据。"""
    result = []
    for text in texts:
        for clause in _CLAUSE_SPLIT_RE.split(text or ""):
            clause = clause.strip()
            if clause and not _QUESTION_CLAUSE_RE.search(clause) and not _AMBIGUOUS_CLAUSE_RE.search(clause):
                result.append(clause)
    return result


def _mentions(clause: str, entity: dict) -> bool:
    return any(label and label in clause
               for label in (entity.get("label"), *(entity.get("aliases") or [])))


def _restriction_evidence(texts, operator, value, subject_label, predicate_label, target_label,
                          *, subject_aliases=(), predicate_aliases=(), target_aliases=()) -> bool:
    """判断原题是否明确给出该限制；未明确时必须交由用户确认。"""
    subject_terms = [subject_label, *(subject_aliases or [])]
    predicate_terms = [predicate_label, *(predicate_aliases or [])]
    target_terms = [target_label, *(target_aliases or [])]
    scope = []
    for text in texts:
        if not any(term and term in (text or "") for term in subject_terms):
            continue
        for clause in _clauses([text]):
            if (any(term and term in clause for term in predicate_terms)
                    or any(term and term in clause for term in target_terms)):
                scope.append(clause)
    if not scope:
        return False
    joined = "；".join(scope)
    if operator == "some":
        return any(_text_is_mandatory(clause) or re.search("存在|至少一|不少于", clause) for clause in scope)
    if operator == "only":
        return any(re.search("只能|仅能|只允许|仅允许|仅限|全部是|均为|都必须是|只可|仅可", clause)
                   and not _ONLY_COUNT_RE.search(clause)
                   for clause in scope)
    if value is None:
        return False
    num = _number_pattern(value)
    if operator == "min":
        if value == 1 and any(_text_is_mandatory(clause) for clause in scope):
            return True
        return bool(re.search(rf"(至少|不少于|最少|不低于).{{0,8}}{num}|(?:>=|≥)\s*{num}", joined))
    if operator == "max":
        if value == 1 and any(_UPPER_ONE_RE.search(clause) for clause in scope):
            return True
        return bool(re.search(rf"(最多|至多|不超过|不多于).{{0,8}}{num}|(?:<=|≤)\s*{num}", joined))
    if operator == "exactly":
        if value == 1 and any(re.search("恰好一|正好一|有且仅有一|唯一一|唯一", clause)
                              for clause in scope):
            return True
        return bool(re.search(rf"(恰好|正好|有且仅有|恰好有|正好有).{{0,8}}{num}", joined))
    return False


def _restriction_question(subject_label, predicate_label, target_text, operator, value) -> str:
    if operator == "some":
        return f"每个「{subject_label}」都必须至少关联一个「{target_text}」吗？"
    if operator == "only":
        return f"「{subject_label}」的「{predicate_label}」是否只能指向「{target_text}」？"
    if operator == "min":
        return f"每个「{subject_label}」是否必须至少关联 {value} 个「{target_text}」？"
    if operator == "max":
        return f"每个「{subject_label}」最多只能关联 {value} 个「{target_text}」吗？"
    return f"每个「{subject_label}」是否必须恰好关联 {value} 个「{target_text}」？"


def _resolve_class(terms: dict, ref: str):
    key = norm(ref)
    for cls in terms.get("classes") or []:
        if not isinstance(cls, dict):
            continue
        if key in {norm(cls.get("local_name")), norm(cls.get("label"))} | {
                norm(a) for a in cls.get("aliases") or []}:
            return cls
    return None


def _resolve_prop(terms: dict, ref: str, kind: str):
    key = norm(ref)
    pool = terms.get("object_properties" if kind == "object_property" else "data_properties") or []
    for prop in pool:
        if not isinstance(prop, dict):
            continue
        if key in {norm(prop.get("local_name")), norm(prop.get("label"))} | {
                norm(a) for a in prop.get("aliases") or []}:
            return prop
    return None


def _as_list(value) -> list:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def _rows(value) -> list:
    return value if isinstance(value, list) else []


def _source_list(value) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value]
    return []


def _clean_terms(terms) -> dict:
    if not isinstance(terms, dict):
        return {}
    cleaned = dict(terms)
    for key in ("classes", "object_properties", "data_properties"):
        value = terms.get(key)
        rows = []
        for row in value if isinstance(value, list) else []:
            if not isinstance(row, dict):
                continue
            item = dict(row)
            for field in ("aliases", "sources", "question_ids"):
                if field in item:
                    item[field] = _as_list(item[field])
            rows.append(item)
        cleaned[key] = rows
    return cleaned


# 需要模型重新生成的校验问题：术语对齐、kind/约束校验、未知来源与缺失来源。
# 结构损坏（not_object）、空澄清、来源歧义与提议无法对齐不触发重试。
REPAIR_REASONS = frozenset({
    "unresolved_term", "domain_range_mismatch", "missing_property",
    "unknown_kind", "invalid_characteristic", "invalid_restriction", "self_reference",
    "unknown_source", "missing_source",
})


def resolve_sources(sources, atoms: list[dict], questions: list[dict]) -> tuple[list[str], list[str]]:
    """把原子CQ或原题编号解析为原题编号，并返回无法识别的来源。"""
    atom_to_q = atom_questions(atoms)
    question_ids = {q["id"] for q in questions or []}
    qids: list[str] = []
    unknown: list[str] = []
    if isinstance(sources, str):
        sources = [sources]
    elif not isinstance(sources, (list, tuple)):
        sources = []
    for raw in sources:
        src = str(raw)
        if src in atom_to_q:
            mapped = [qid for qid in atom_to_q[src] if qid in question_ids]
        elif src in question_ids:
            mapped = [src]
        else:
            mapped = []
        if not mapped:
            if src not in unknown:
                unknown.append(src)
            continue
        for qid in mapped:
            if qid not in qids:
                qids.append(qid)
    return qids, unknown


def repair_issues(derived: dict | None) -> list[dict]:
    """筛选需要模型重新生成的校验问题。"""
    return [row for row in (derived or {}).get("discarded") or []
            if row.get("reason") in REPAIR_REASONS]


def _evidence_texts(sources, atoms, questions, review_context, qids):
    """收集证据文本：原题 + 来源原子题 + 用户已确认事实，并标记来源。"""
    atom_by_id = {str(a.get("id")): a for a in atoms or [] if a.get("id")}
    by_q = defaultdict(list)
    for atom in atoms or []:
        by_q[str(atom.get("cq_id") or "")].append(atom)
    qset = {str(q) for q in qids or [] if q}
    result = []
    seen = set()

    def add(text, confirmed=False):
        value = str(text or "").strip()
        if not value:
            return
        key = (value, confirmed)
        if key in seen:
            return
        seen.add(key)
        result.append((value, confirmed))

    for q in questions or []:
        if str(q.get("id")) in qset:
            add(q.get("text"))
    source_list = [str(s).strip() for s in sources or [] if str(s).strip()]
    atom_ids = set()
    for src in source_list:
        if src in atom_by_id:
            atom_ids.add(src)
        elif src in by_q:
            atom_ids.update(str(a.get("id")) for a in by_q[src] if a.get("id"))
    if not source_list:
        for qid in qset:
            atom_ids.update(str(a.get("id")) for a in by_q.get(qid, []) if a.get("id"))
    for atom in atoms or []:
        if str(atom.get("id")) in atom_ids:
            add(atom.get("text"))
    notes_by_q = review_context if isinstance(review_context, dict) else {}
    for qid in qset:
        notes = notes_by_q.get(qid) or []
        if isinstance(notes, str):
            notes = [notes]
        elif not isinstance(notes, (list, tuple)):
            notes = []
        for note in notes:
            add(note, confirmed=True)
    return result


def _infer_provenance(terms_list, atoms, questions):
    """从已绑定术语的归属推断公理来源；仅当归属唯一时成功。"""
    atom_to_q = atom_questions(atoms)
    valid_q = {str(q.get("id")) for q in questions or [] if q.get("id")}
    qsets, atom_sources = [], []
    for term in terms_list or []:
        if not isinstance(term, dict):
            continue
        qs = {str(q) for q in term.get("question_ids") or [] if str(q) in valid_q}
        srcs = [str(s) for s in term.get("sources") or [] if str(s) in atom_to_q]
        if not qs:
            for src in srcs:
                qs.update(str(q) for q in atom_to_q.get(src, []) if str(q) in valid_q)
        if qs:
            qsets.append(qs)
        for src in srcs:
            if src not in atom_sources:
                atom_sources.append(src)
    if not qsets:
        return [], [], "missing_source"
    inter = set.intersection(*qsets)
    if len(inter) != 1:
        return [], [], "ambiguous_source"
    qids = [next(iter(inter))]
    qid = qids[0]
    allowed_atoms = {aid for aid, qs in atom_to_q.items() if qid in qs}
    sources = [s for s in atom_sources if s in allowed_atoms]
    if not sources:
        sources = sorted(allowed_atoms)
    return sources, qids, ""


def derive_axioms(raw: dict, terms: dict, atoms: list[dict], questions: list[dict],
                  decisions: list[dict] | None = None, review_context: dict | None = None,
                  exclusions=None) -> dict:
    """把模型抽取的公理与澄清规范化为可写入公理、规则与变更说明。"""
    raw = raw if isinstance(raw, dict) else {}
    terms = _clean_terms(terms)
    decisions = decisions if isinstance(decisions, list) else []
    excluded_sigs = exclusion_lib.signature_set(exclusions)
    question_by_id = {q["id"]: q for q in questions}

    axioms, rules, changes = [], [], []
    discarded = []
    seen_key = {}
    rules_by_id = {}

    def merge_duplicate(key, sources, qids):
        if key not in seen_key:
            seen_key[key] = len(axioms)
            return False
        previous = axioms[seen_key[key]]
        previous["sources"] = list(dict.fromkeys(previous["sources"] + sources))
        previous["question_ids"] = list(dict.fromkeys(previous["question_ids"] + qids))
        return True

    clarification_keys = {}

    def add_rule(rule):
        if rule.get("kind") == "clarification":
            key = (rule["question_id"], contract.normalize_text(rule["question"]).rstrip("?。！!"))
            if key in clarification_keys:
                return clarification_keys[key]
            clarification_keys[key] = rule
        if rule["rule_id"] in rules_by_id:
            return rules_by_id[rule["rule_id"]]
        rules_by_id[rule["rule_id"]] = rule
        rules.append(rule)
        return rule

    def question_text(qid):
        return (question_by_id.get(qid) or {}).get("text", "")

    def drop(reason, item, qids=None, detail=""):
        source = item if isinstance(item, dict) else {}
        discarded.append({
            "reason": reason,
            "detail": str(detail or reason),
            "kind": source.get("kind"),
            "subject": source.get("subject"),
            "predicate": source.get("predicate") or source.get("property"),
            "object": source.get("object") or source.get("characteristic"),
            "operator": source.get("operator") or source.get("restriction"),
            "value": source.get("value") if source.get("value") is not None else source.get("count"),
            "sources": _source_list(source.get("sources")),
            "question_ids": list(qids or []),
            "raw": item,
        })

    def append_axiom(kind, key, subject, subject_label, obj, obj_label, sources, qids, rationale):
        if merge_duplicate(key, sources, qids):
            return
        axioms.append({
            "axiom_id": f"ax-{len(axioms) + 1}", "kind": kind,
            "subject": subject, "subject_label": subject_label,
            "predicate": "", "predicate_label": "",
            "object": obj, "object_label": obj_label,
            "cardinality": "optional", "sources": sources, "question_ids": qids,
            "rationale": rationale, "origin": "ai_inferred", "locked": False, "rule_id": None,
        })

    def ensure_sources(term_list, current_sources, current_qids):
        """来源为空时按术语归属唯一性补全；无法唯一归属返回丢弃原因。"""
        if current_qids:
            return current_sources, current_qids, ""
        inferred_sources, inferred_qids, reason = _infer_provenance(term_list, atoms, questions)
        if not inferred_qids:
            return current_sources, current_qids, reason
        merged = list(dict.fromkeys((current_sources or []) + inferred_sources))
        return merged, inferred_qids, ""

    # 1) 对象属性 / 数据属性 / 继承公理
    for item in _rows(raw.get("axioms")):
        if not isinstance(item, dict):
            drop("not_object", item, detail="公理条目不是对象")
            continue
        kind = item.get("kind")
        sources = _source_list(item.get("sources"))
        qids, unknown_sources = resolve_sources(sources, atoms, questions)
        if unknown_sources:
            drop("unknown_source", item, qids,
                 f"来源 {'、'.join(unknown_sources)} 不在允许的原子CQ或原题编号中")
            continue
        rationale = str(item.get("rationale") or "").strip()
        if kind == "subclass":
            sub, sup = _resolve_class(terms, item.get("subject")), _resolve_class(terms, item.get("object"))
            if not sub or not sup:
                drop("unresolved_term", item, qids,
                     f"子类或父类不在术语表：{item.get('subject')} / {item.get('object')}")
                continue
            if sub["local_name"] == sup["local_name"]:
                drop("self_reference", item, qids, f"子类与父类相同：{sub['local_name']}")
                continue
            sources, qids, source_error = ensure_sources([sub, sup], sources, qids)
            if source_error:
                drop(source_error, item, qids, "无法从术语归属确定继承公理来源")
                continue
            key = ("subclass", sub["local_name"], sup["local_name"])
            if merge_duplicate(key, sources, qids):
                continue
            axioms.append({
                "axiom_id": f"ax-{len(axioms) + 1}", "kind": "subclass",
                "subject": sub["local_name"], "subject_label": sub["label"],
                "predicate": "", "predicate_label": "", "object": sup["local_name"],
                "object_label": sup["label"], "cardinality": "optional",
                "sources": sources, "question_ids": qids, "rationale": rationale,
                "origin": "ai_inferred", "locked": False, "rule_id": None,
            })
            continue
        if kind == "data_property":
            subj = _resolve_class(terms, item.get("subject"))
            prop_ref = item.get("predicate") or item.get("subject_property", "")
            prop = _resolve_prop(terms, prop_ref, "data_property")
            if not subj or not prop:
                drop("unresolved_term", item, qids,
                     f"类或数据属性不在术语表：{item.get('subject')} / {prop_ref}")
                continue
            if prop["domain"] != subj["local_name"]:
                drop("domain_range_mismatch", item, qids,
                     f"数据属性 {prop['local_name']} 的 domain 为 {prop['domain']}，与 {subj['local_name']} 不一致")
                continue
            sources, qids, source_error = ensure_sources([subj, prop], sources, qids)
            if source_error:
                drop(source_error, item, qids, "无法从术语归属确定数据属性公理来源")
                continue
            key = ("data_property", subj["local_name"], prop["local_name"])
            if merge_duplicate(key, sources, qids):
                continue
            axioms.append({
                "axiom_id": f"ax-{len(axioms) + 1}", "kind": "data_property",
                "subject": subj["local_name"], "subject_label": subj["label"],
                "predicate": prop["local_name"], "predicate_label": prop["label"],
                "object": prop["range"], "object_label": prop["range"].split(":")[-1],
                "cardinality": "optional", "sources": sources, "question_ids": qids,
                "rationale": rationale, "origin": "ai_inferred", "locked": False, "rule_id": None,
            })
            continue
        if kind == "disjoint" or kind == "equivalent":
            subj = _resolve_class(terms, item.get("subject"))
            obj = _resolve_class(terms, item.get("object"))
            if not subj or not obj:
                drop("unresolved_term", item, qids,
                     f"类不在术语表：{item.get('subject')} / {item.get('object')}")
                continue
            if subj["local_name"] == obj["local_name"]:
                drop("self_reference", item, qids, f"类与自身 {kind}：{subj['local_name']}")
                continue
            sources, qids, source_error = ensure_sources([subj, obj], sources, qids)
            if source_error:
                drop(source_error, item, qids, f"无法从术语归属确定 {kind} 公理来源")
                continue
            key = (kind, *sorted((subj["local_name"], obj["local_name"])))
            append_axiom(kind, key, subj["local_name"], subj["label"],
                         obj["local_name"], obj["label"], sources, qids, rationale)
            continue
        if kind == "subproperty":
            sub_ref = item.get("subject") or item.get("property")
            sup_ref = item.get("object") or item.get("super_property")
            sub = _resolve_prop(terms, sub_ref, "object_property")
            sup = _resolve_prop(terms, sup_ref, "object_property")
            if not sub:
                drop("unresolved_term", item, qids,
                     f"对象属性不在术语表：{sub_ref} / {sup_ref}")
                continue
            if not sup:
                drop("missing_property", item, qids,
                     f"通用属性 {sup_ref} 不在术语表；subproperty 只能使用术语表已有对象属性")
                continue
            if sup["local_name"] == sub["local_name"]:
                drop("self_reference", item, qids, f"子属性与父属性相同：{sub['local_name']}")
                continue
            sources, qids, source_error = ensure_sources([sub, sup], sources, qids)
            if source_error:
                drop(source_error, item, qids, "无法从术语归属确定子属性公理来源")
                continue
            key = ("subproperty", sub["local_name"], sup["local_name"])
            append_axiom(kind, key, sub["local_name"], sub["label"],
                         sup["local_name"], sup["label"], sources, qids, rationale)
            continue
        if kind == "inverse":
            prop_ref = item.get("subject") or item.get("property")
            inv_ref = item.get("object") or item.get("inverse_property")
            prop = _resolve_prop(terms, prop_ref, "object_property")
            inv = _resolve_prop(terms, inv_ref, "object_property")
            if not prop:
                drop("unresolved_term", item, qids,
                     f"对象属性不在术语表：{prop_ref} / {inv_ref}")
                continue
            if not inv:
                drop("missing_property", item, qids,
                     f"反向属性 {inv_ref} 不在术语表；inverse 只能使用术语表已有对象属性")
                continue
            if inv["local_name"] == prop["local_name"]:
                drop("self_reference", item, qids, f"属性与自身互为反向：{prop['local_name']}")
                continue
            sources, qids, source_error = ensure_sources([prop, inv], sources, qids)
            if source_error:
                drop(source_error, item, qids, "无法从术语归属确定反向属性公理来源")
                continue
            key = ("inverse", *sorted((prop["local_name"], inv["local_name"])))
            append_axiom(kind, key, prop["local_name"], prop["label"],
                         inv["local_name"], inv["label"], sources, qids, rationale)
            continue
        if kind == "characteristic":
            raw_char = item.get("object") or item.get("characteristic")
            char = normalize_characteristic(raw_char)
            if not char:
                drop("invalid_characteristic", item, qids, f"不支持的 OWL 特征：{raw_char}")
                continue
            prop_ref = item.get("subject") or item.get("property")
            prop = _resolve_prop(terms, prop_ref, "object_property")
            if not prop:
                data_prop = _resolve_prop(terms, prop_ref, "data_property")
                if not data_prop:
                    drop("unresolved_term", item, qids, f"属性不在术语表：{prop_ref}")
                    continue
                if char not in DATA_CHARACTERISTICS:
                    drop("invalid_characteristic", item, qids,
                         f"数据属性只允许 FunctionalProperty，不支持 {char}")
                    continue
                prop = data_prop
            elif char not in OBJECT_CHARACTERISTICS:
                drop("invalid_characteristic", item, qids, f"对象属性不支持特征 {char}")
                continue
            sources, qids, source_error = ensure_sources([prop], sources, qids)
            if source_error:
                drop(source_error, item, qids, "无法从术语归属确定特征公理来源")
                continue
            key = ("characteristic", prop["local_name"], char)
            append_axiom(kind, key, prop["local_name"], prop["label"],
                         char, char, sources, qids, rationale)
            continue
        if kind == "restriction":
            subj = _resolve_class(terms, item.get("subject"))
            raw_operator = item.get("operator") or item.get("restriction")
            operator = normalize_restriction_operator(raw_operator)
            if not subj:
                drop("unresolved_term", item, qids, f"类不在术语表：{item.get('subject')}")
                continue
            if not operator:
                drop("invalid_restriction", item, qids,
                     f"不支持的算子：{raw_operator}；仅允许 some/only/min/max/exactly")
                continue
            prop_ref = item.get("predicate") or item.get("property")
            obj_prop = _resolve_prop(terms, prop_ref, "object_property")
            data_prop = None if obj_prop else _resolve_prop(terms, prop_ref, "data_property")
            prop = obj_prop or data_prop
            if not prop:
                drop("unresolved_term", item, qids, f"属性不在术语表：{prop_ref}")
                continue
            if prop["domain"] != subj["local_name"]:
                drop("domain_range_mismatch", item, qids,
                     f"属性 {prop['local_name']} 的 domain 为 {prop['domain']}，与 {subj['local_name']} 不一致")
                continue
            if obj_prop:
                target_ref = item.get("object") or obj_prop["range"]
                target_cls = _resolve_class(terms, target_ref)
                if not target_cls or target_cls["local_name"] != obj_prop["range"]:
                    drop("invalid_restriction", item, qids,
                         f"目标 {target_ref} 与对象属性 {prop['local_name']} 的 range {obj_prop['range']} 不一致")
                    continue
                property_kind = "object_property"
                target, target_label = target_cls["local_name"], target_cls["label"]
                target_aliases = target_cls.get("aliases") or []
            else:
                expected = normalize_xsd(data_prop["range"])
                if item.get("object") and normalize_xsd(item.get("object")) != expected:
                    drop("invalid_restriction", item, qids,
                         f"目标数据类型 {item.get('object')} 与数据属性 {prop['local_name']} 的 range xsd:{expected} 不一致")
                    continue
                property_kind = "data_property"
                target, target_label = f"xsd:{expected}", f"xsd:{expected}"
                target_aliases = []
            value = None
            if operator in ("min", "max", "exactly"):
                raw_value = item.get("value")
                if raw_value is None:
                    raw_value = item.get("count")
                value = parse_restriction_value(raw_value)
                if value is None:
                    drop("invalid_restriction", item, qids,
                         f"算子 {operator} 需要非负整数 value，实际为 {raw_value}")
                    continue
            if not qids:
                owners = [q for q in prop.get("question_ids") or [] if q in question_by_id]
                if len(owners) != 1:
                    drop("ambiguous_source", item, qids,
                         f"未提供来源且属性 {prop['local_name']} 归属多题，无法确定原题")
                    continue
                qids = owners
            if not sources:
                sources = sorted(str(a.get("id")) for a in atoms or []
                                 if str(a.get("cq_id")) in qids and a.get("id"))
            target_text = target_label if property_kind == "object_property" else prop["label"]
            evidence = _evidence_texts(sources, atoms, questions, review_context, qids)
            texts = [text for text, _ in evidence]
            confirmed_texts = [text for text, confirmed in evidence if confirmed]
            evidence_kwargs = dict(
                subject_aliases=subj.get("aliases") or [],
                predicate_aliases=prop.get("aliases") or [],
                target_aliases=target_aliases)
            explicit_confirmed = bool(confirmed_texts) and _restriction_evidence(
                confirmed_texts, operator, value, subj["label"], prop["label"], target_text,
                **evidence_kwargs)
            explicit = explicit_confirmed or _restriction_evidence(
                texts, operator, value, subj["label"], prop["label"], target_text,
                **evidence_kwargs)
            key = ("restriction", subj["local_name"], prop["local_name"], target, operator, value)
            if explicit:
                if merge_duplicate(key, sources, qids):
                    continue
                axioms.append({
                    "axiom_id": f"ax-{len(axioms) + 1}", "kind": "restriction",
                    "subject": subj["local_name"], "subject_label": subj["label"],
                    "predicate": prop["local_name"], "predicate_label": prop["label"],
                    "object": target, "object_label": target_label,
                    "property_kind": property_kind, "operator": operator, "value": value,
                    "cardinality": "optional", "sources": sources, "question_ids": qids,
                    "rationale": rationale or "原题明确给出数量或值域限制",
                    "origin": "user_confirmed" if explicit_confirmed else "user_question",
                    "locked": True, "rule_id": None,
                })
                continue
            qid = qids[0] if qids else ""
            qfin = question_by_id.get(qid, {}).get("fingerprint", "")
            text = _restriction_question(subj["label"], prop["label"], target_text, operator, value)
            rule_key = f"{subj['local_name']}|{prop['local_name']}|{target}|{operator}|{value}"
            rule_id = contract.stable_rule_id("clarification", qid, qfin, norm(rule_key + "|" + text))
            proposal = {
                "kind": "restriction",
                "subject": subj["local_name"], "subject_label": subj["label"],
                "predicate": prop["local_name"], "predicate_label": prop["label"],
                "object": target, "object_label": target_label,
                "property_kind": property_kind, "operator": operator, "value": value,
            }
            add_rule({
                "rule_id": rule_id, "kind": "clarification", "question_id": qid,
                "question_fingerprint": qfin, "question_text": question_text(qid),
                "question": text, "proposal": proposal,
                "subject": subj["local_name"], "subject_label": subj["label"],
                "predicate": prop["local_name"], "predicate_label": prop["label"],
                "object": target, "object_label": target_label,
                "operator": operator, "value": value, "property_kind": property_kind,
                "sources": sources, "status": "pending", "decision": None, "supplement": "",
                "rationale": rationale or "AI 推断的数量或值域限制，需用户确认",
                "locked": False, "axiom_id": None,
            })
            continue
        if kind != "object_property":
            drop("unknown_kind", item, qids, f"不支持的 kind：{kind}")
            continue
        subj = _resolve_class(terms, item.get("subject"))
        prop = _resolve_prop(terms, item.get("predicate"), "object_property")
        obj = _resolve_class(terms, item.get("object"))
        if not subj or not prop or not obj:
            drop("unresolved_term", item, qids,
                 f"类或对象属性不在术语表：{item.get('subject')} / {item.get('predicate')} / {item.get('object')}")
            continue
        # 术语表 domain/range 与模型方向不一致时以术语表为准；无法对齐则跳过
        if prop["domain"] != subj["local_name"] or prop["range"] != obj["local_name"]:
            drop("domain_range_mismatch", item, qids,
                 f"关系与术语表 domain/range 不一致：{prop['local_name']} 应为 {prop['domain']} -> {prop['range']}")
            continue
        key = ("object_property", subj["local_name"], prop["local_name"], obj["local_name"])
        if not qids:
            owners = [q for q in prop.get("question_ids") or [] if q in question_by_id]
            if len(owners) != 1:
                drop("ambiguous_source", item, qids,
                     f"未提供来源且属性 {prop['local_name']} 归属多题，无法确定原题")
                continue
            qids = owners
        if not sources:
            sources = sorted(str(a.get("id")) for a in atoms or []
                             if str(a.get("cq_id")) in qids and a.get("id"))
        # 证据来自原题、来源原子题和用户已确认事实；主体与目标需同时出现，子句需含目标及谓词或主体。
        evidence = _evidence_texts(sources, atoms, questions, review_context, qids)
        texts = []
        confirmed_texts = []
        for source_text, confirmed in evidence:
            if not (_mentions(source_text, subj) and _mentions(source_text, obj)):
                continue
            for clause in _clauses([source_text]):
                if _mentions(clause, obj) and (_mentions(clause, prop) or _mentions(clause, subj)):
                    texts.append(clause)
                    if confirmed:
                        confirmed_texts.append(clause)
        mandatory = any(_text_is_mandatory(t) for t in texts)
        forbidden = any(_text_is_forbidden(t) for t in texts)
        mandatory_confirmed = any(_text_is_mandatory(t) for t in confirmed_texts)
        forbidden_confirmed = any(_text_is_forbidden(t) for t in confirmed_texts)
        confirmed_origin = "user_confirmed" if (mandatory_confirmed or forbidden_confirmed) else "user_question"
        upper = any(_UPPER_ONE_RE.search(t) and not contract.UPPER_QUESTION.search(t)
                    for t in texts) and not forbidden
        upper_confirmed = any(_UPPER_ONE_RE.search(t) and not contract.UPPER_QUESTION.search(t)
                              for t in confirmed_texts)
        upper_origin = "user_confirmed" if upper_confirmed else "user_question"
        preview = ("required" if mandatory and not forbidden else
                   "forbidden" if forbidden and not mandatory else "optional")
        dedupe_key = (*key, preview)
        if merge_duplicate(dedupe_key, sources, qids):
            previous = axioms[seen_key[dedupe_key]]
            if upper and previous.get("cardinality") != "forbidden":
                previous["max_cardinality"] = 1
                previous["locked"] = True
                if previous.get("upper_origin") != "user_confirmed":
                    previous["upper_origin"] = upper_origin
            continue
        axiom = {
            "axiom_id": f"ax-{len(axioms) + 1}", "kind": "object_property",
            "subject": subj["local_name"], "subject_label": subj["label"],
            "predicate": prop["local_name"], "predicate_label": prop["label"],
            "object": obj["local_name"], "object_label": obj["label"],
            "cardinality": "optional", "sources": sources, "question_ids": qids,
            "rationale": rationale, "origin": "ai_inferred", "locked": False, "rule_id": None,
        }
        if upper:
            axiom.update(max_cardinality=1, upper_origin=upper_origin, locked=True)
        if mandatory and not forbidden:
            axiom.update(cardinality="required", origin=confirmed_origin, locked=True,
                         rationale=rationale or "原题明确要求最低数量")
            axioms.append(axiom)
            continue
        if forbidden and not mandatory:
            axiom.update(cardinality="forbidden", origin=confirmed_origin, locked=True,
                         rationale=rationale or "原题明确禁止该关系")
            axioms.append(axiom)
            continue
        # 未明确强制：默认保留关系，最低数量只作为可选完善。
        qid = qids[0] if qids else ""
        qfin = question_by_id.get(qid, {}).get("fingerprint", "")
        rule_key = f"{subj['local_name']}|{prop['local_name']}|{obj['local_name']}"
        rule_id = contract.stable_rule_id("cardinality", qid, qfin, rule_key)
        axiom["rule_id"] = rule_id
        rule = {
            "rule_id": rule_id, "kind": "cardinality", "question_id": qid,
            "question_fingerprint": qfin, "question_text": question_text(qid),
            "question": f"每个「{subj['label']}」都必须至少关联一个「{obj['label']}」吗？",
            "subject": subj["local_name"], "subject_label": subj["label"],
            "predicate": prop["local_name"], "predicate_label": prop["label"],
            "object": obj["local_name"], "object_label": obj["label"],
            "default": "optional",
            "status": "pending", "decision": None, "supplement": "",
            "locked": False, "axiom_id": axiom["axiom_id"],
        }
        add_rule(rule)
        axioms.append(axiom)

    # 2) 模型澄清问题 → 澄清规则（可确认/否认/暂不确定/补充）
    for item in _rows(raw.get("clarifications")):
        if not isinstance(item, dict):
            drop("not_object", item, detail="澄清条目不是对象")
            continue
        text = str(item.get("question") or "").strip()
        if not text:
            drop("empty_clarification", item, detail="澄清问题为空")
            continue
        sources = _source_list(item.get("sources"))
        qids, unknown_sources = resolve_sources(sources, atoms, questions)
        if unknown_sources:
            drop("unknown_source", item, qids,
                 f"来源 {'、'.join(unknown_sources)} 不在允许的原子CQ或原题编号中")
            continue
        qids = qids or ([questions[0]["id"]] if len(questions) == 1 else [])
        if not qids:
            drop("ambiguous_source", item, detail="未提供有效来源且无法唯一归属原题")
            continue
        qid = qids[0]
        qfin = question_by_id.get(qid, {}).get("fingerprint", "")
        proposal = item.get("proposal") if isinstance(item.get("proposal"), dict) else None
        normalized_proposal = None
        if proposal:
            subj = _resolve_class(terms, proposal.get("subject"))
            prop = _resolve_prop(terms, proposal.get("predicate"), "object_property")
            obj = _resolve_class(terms, proposal.get("object"))
            if subj and prop and obj and prop["domain"] == subj["local_name"] and prop["range"] == obj["local_name"]:
                normalized_proposal = {
                    "kind": "object_property",
                    "subject": subj["local_name"], "subject_label": subj["label"],
                    "predicate": prop["local_name"], "predicate_label": prop["label"],
                    "object": obj["local_name"], "object_label": obj["label"],
                }
            else:
                drop("unresolved_proposal", item, qids,
                     f"提议关系无法对齐术语表或 domain/range：{proposal.get('subject')} / "
                     f"{proposal.get('predicate')} / {proposal.get('object')}")
        rule_id = contract.stable_rule_id("clarification", qid, qfin, norm(text))
        rule = {
            "rule_id": rule_id, "kind": "clarification", "question_id": qid,
            "question_fingerprint": qfin, "question_text": question_text(qid),
            "question": text, "proposal": normalized_proposal,
            "sources": sources,
            "status": "pending", "decision": None, "supplement": "",
            "rationale": str(item.get("rationale") or "").strip(),
            "locked": False, "axiom_id": None,
        }
        add_rule(rule)

    # 3) 合并同一三元组的关系公理（如“必须产生”与“最多产生一个”来自不同题目）
    merged_into = {}
    merged_axioms = []
    relation_by_triple = {}
    for axiom in axioms:
        if axiom["kind"] != "object_property":
            merged_axioms.append(axiom)
            continue
        triple = (axiom["subject"], axiom["predicate"], axiom["object"])
        kept = relation_by_triple.get(triple)
        if kept is None:
            relation_by_triple[triple] = axiom
            merged_axioms.append(axiom)
            continue
        merged_into[axiom["axiom_id"]] = kept["axiom_id"]
        kept["sources"] = list(dict.fromkeys(kept["sources"] + axiom["sources"]))
        kept["question_ids"] = list(dict.fromkeys(kept["question_ids"] + axiom["question_ids"]))
        kept["locked"] = bool(kept.get("locked") or axiom.get("locked"))
        rank = {"optional": 0, "required": 1, "forbidden": 1}
        if rank.get(axiom.get("cardinality"), 0) > rank.get(kept.get("cardinality"), 0):
            kept["cardinality"] = axiom["cardinality"]
            kept["origin"] = axiom.get("origin", kept.get("origin"))
            kept["rule_id"] = axiom.get("rule_id")
            if axiom["cardinality"] == "forbidden":
                kept.pop("max_cardinality", None)
                kept.pop("upper_origin", None)
        elif (axiom.get("origin") in ("user_question", "user_confirmed")
              and kept.get("origin") not in ("user_question", "user_confirmed")):
            kept["origin"] = axiom["origin"]
        if axiom.get("max_cardinality") == 1 and kept.get("cardinality") != "forbidden":
            kept["max_cardinality"] = 1
            kept["upper_origin"] = axiom.get("upper_origin") or kept.get("upper_origin")
        rationales = [text for text in (kept.get("rationale"), axiom.get("rationale")) if text]
        if rationales:
            kept["rationale"] = "；".join(dict.fromkeys(rationales))
        if kept.get("cardinality") in ("required", "forbidden") and kept.get("origin") in ("user_question", "user_confirmed"):
            kept["rule_id"] = None
    if merged_into:
        axioms = merged_axioms
        for rule in rules:
            if rule.get("axiom_id") in merged_into:
                rule["axiom_id"] = merged_into[rule["axiom_id"]]
    explicit_ids = {a["axiom_id"] for a in axioms if a["kind"] == "object_property"
                    and a.get("cardinality") in ("required", "forbidden")
                    and a.get("origin") in ("user_question", "user_confirmed")}
    if explicit_ids:
        rules[:] = [r for r in rules if not (
            r.get("kind") == "cardinality" and r.get("axiom_id") in explicit_ids)]
        rules_by_id.clear()
        rules_by_id.update({r["rule_id"]: r for r in rules})

    # 4) 无任何术语的题目补一条兜底澄清（保证有操作入口：补充上下文或改写）
    for question in questions:
        qid = question["id"]
        has_term = any(qid in (c.get("question_ids") or []) for c in terms.get("classes") or []) or any(
            qid in (p.get("question_ids") or [])
            for p in (terms.get("object_properties") or []) + (terms.get("data_properties") or [])
        )
        has_rule = any(r["question_id"] == qid for r in rules)
        has_axiom = any(qid in (a.get("question_ids") or []) for a in axioms)
        if not has_term and not has_rule and not has_axiom:
            text = "未从本题提取到有效的领域概念或关系。请补充问题涉及的实体、关系或判定方式，或改写为可回答的封闭问题。"
            fallback = {
                "rule_id": contract.stable_rule_id("clarification", qid, question.get("fingerprint", ""), norm(text)),
                "kind": "clarification", "question_id": qid,
                "question_fingerprint": question.get("fingerprint", ""),
                "question_text": question.get("text", ""), "question": text, "proposal": None,
                "sources": [],
                "status": "pending", "decision": None, "supplement": "",
                "rationale": "未提取到有效领域内容", "locked": False, "axiom_id": None,
            }
            add_rule(fallback)

    rules = apply_reviews(questions, terms, rules, axioms, decisions, changes)
    exclusion_notes = {"requested": sorted(excluded_sigs), "matched": [], "unmatched": []}
    if excluded_sigs:
        matched = set()
        removed_ids = set()
        removed_relation_keys = set()
        kept_axioms = []
        for axiom in axioms:
            sig = exclusion_lib.signature_of_axiom(axiom)
            if sig and sig in excluded_sigs:
                matched.add(sig)
                if axiom.get("axiom_id"):
                    removed_ids.add(axiom["axiom_id"])
                if axiom.get("kind") == "object_property":
                    removed_relation_keys.add((axiom.get("subject"), axiom.get("predicate"), axiom.get("object")))
                continue
            kept_axioms.append(axiom)
        axioms = kept_axioms
        for rule in rules:
            target = rule.get("target") if isinstance(rule.get("target"), dict) else rule
            key = (target.get("subject"), target.get("predicate"), target.get("object"))
            uses_removed = (rule.get("axiom_id") in removed_ids) or (
                rule.get("kind") == "cardinality" and all(key) and key in removed_relation_keys)
            if uses_removed:
                rule["status"] = "excluded"
                rule["decision"] = None
        exclusion_notes = {
            "requested": sorted(excluded_sigs), "matched": sorted(matched),
            "unmatched": sorted(excluded_sigs - matched),
        }
    return {
        "axioms": axioms, "rules": rules,
        "changes": changes, "discarded": discarded,
        "exclusion_notes": exclusion_notes,
    }



def mandatory_constraints(answer: dict, rules: list[dict]) -> list[tuple]:
    """提取不可被修正改动的强制约束（用于校验 OntoCorrection 输出）。"""
    locked_rules = {r["rule_id"]: r for r in rules or [] if r.get("status") == "decided" or r.get("locked")}
    result = set()
    for rel in answer.get("relations") or []:
        if rel.get("locked") or rel.get("origin") in ("user_question", "user_confirmed") or rel.get("rule_id") in locked_rules:
            result.add((rel["subject"], rel["predicate"], rel["object"], rel.get("cardinality", "optional")))
        if rel.get("max_cardinality") == 1:
            result.add(("upper", rel["subject"], rel["predicate"], rel["object"], 1))
    for sub in answer.get("subclasses") or []:
        result.add(("subclass", sub["sub"], sub["sup"]))
    for row in answer.get("restrictions") or []:
        result.add(("restriction", row["subject"], row["predicate"], row["object"],
                    row.get("operator"), row.get("value")))
    return sorted(result)


def constraints_preserved(before: list[tuple], after_answer: dict, rules: list[dict]) -> bool:
    after = set(mandatory_constraints(after_answer, rules))
    return all(item in after for item in before)


