"""复核项合并与用户答案应用。只使用已对齐的术语，不从自由文本猜测公理。"""
from __future__ import annotations

import contract
from .rules import norm, normalize_xsd


def _target_matches(target, properties):
    key = contract.review_key(target)
    return all(key) and any((p.get("domain"), p.get("local_name"), p.get("range")) == key
                            for p in properties)


def _find_property(terms, ref):
    for kind, key in (("object_property", "object_properties"), ("data_property", "data_properties")):
        for prop in terms.get(key) or []:
            if prop.get("local_name") == ref:
                return kind, prop
    return None, None


def _restriction_matches(target, terms):
    if not isinstance(target, dict):
        return None
    subject, predicate = target.get("subject"), target.get("predicate")
    classes = {c.get("local_name"): c for c in terms.get("classes") or []}
    if not subject or not predicate or subject not in classes:
        return None
    kind, prop = _find_property(terms, predicate)
    if not prop or prop.get("domain") != subject:
        return None
    if target.get("property_kind") and target["property_kind"] != kind:
        return None
    operator = target.get("operator")
    if operator not in ("some", "only", "min", "max", "exactly"):
        return None
    value = target.get("value")
    if operator in ("min", "max", "exactly"):
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            return None
    else:
        value = None
    if kind == "object_property":
        obj = target.get("object") or prop.get("range")
        if obj != prop.get("range"):
            return None
        obj_label = (classes.get(obj) or {}).get("label") or obj
        target_obj = obj
    else:
        expected = normalize_xsd(prop.get("range") or "string")
        if target.get("object") and normalize_xsd(target.get("object")) != expected:
            return None
        target_obj = f"xsd:{expected}"
        obj_label = target_obj
    return {
        "kind": "restriction",
        "subject": subject, "subject_label": classes[subject].get("label", subject),
        "predicate": predicate, "predicate_label": prop.get("label", predicate),
        "object": target_obj, "object_label": obj_label,
        "property_kind": kind, "operator": operator, "value": value,
    }


def apply_reviews(questions, terms, rules, axioms, decisions, changes):
    owners = {q["id"]: q for q in questions}
    properties = terms.get("object_properties") or []
    relations = [a for a in axioms if a["kind"] == "object_property"]
    by_key = {contract.review_key(a): a for a in relations}
    existing = {r["rule_id"]: r for r in rules}
    answers = {}
    for answer in decisions:
        if not isinstance(answer, dict):
            continue
        q = owners.get(answer.get("question_id"))
        if not q or q.get("fingerprint") != answer.get("question_fingerprint"):
            continue
        rid = answer.get("rule_id")
        if not isinstance(rid, str) or not rid:
            continue
        answers[rid] = answer
        # 重新抽取后，模型不应再次提出已回答的问题。沿用父稿的服务器端规则定义。
        saved = answer.get("review_rule")
        if (not isinstance(saved, dict) or saved.get("rule_id") != rid
                or saved.get("question_id") != q["id"]):
            continue
        if rid in existing:
            # 重抽取同题时不可把原有决定套用到另一个关系上。
            current = existing[rid]
            if saved.get("target") and all(k in saved for k in (
                    "answer_type", "priority", "choices", "choice_labels")):
                current.update(target=saved["target"], proposal=saved.get("proposal"),
                               answer_type=saved["answer_type"], priority=saved["priority"],
                               choices=saved["choices"], choice_labels=saved["choice_labels"])
        elif all(k in saved for k in ("answer_type", "priority", "choices", "choice_labels")):
            existing[rid] = dict(saved, status="pending", decision=None)
            rules.append(existing[rid])

    for q in questions:
        text = q["text"]
        explicit = contract.UPPER_QUESTION if contract.UPPER_QUESTION.search(text) else contract.MIN_QUESTION
        if not explicit.search(text):
            continue
        if any(r.get("question_id") == q["id"] and r.get("kind") == "clarification" and explicit.search(r.get("question", ""))
               for r in rules):
            continue
        rid = contract.stable_rule_id("clarification", q["id"], q.get("fingerprint", ""), norm(text))
        rules.append(dict(rule_id=rid, question_id=q["id"], question_fingerprint=q.get("fingerprint", ""),
                          question_text=text, question=text, kind="clarification", status="pending"))

    for r in rules:
        contract.describe_rule(r, relations)
        if r["answer_type"] in ("minimum", "upper") and r["kind"] == "clarification" and not r.get("target"):
            r["target"] = contract.review_target(r, relations)
        d = answers.get(r["rule_id"])
        if d and d.get("choice") in r["choices"] and r["question_id"] == d["question_id"]:
            r.update(decision=d["choice"], supplement=d.get("supplement", ""))

    result = []
    for r in contract.prepare_reviews(rules, relations):
        kind, choice = r["answer_type"], r.get("decision")
        if kind == "restriction":
            result.append(r)
            if not choice or choice not in r["choices"] or choice in ("review", "uncertain"):
                continue
            qid = r["question_id"]
            target = r.get("target") or r.get("proposal") or {}
            if choice == "deny":
                r["status"] = "decided"
                changes.append(f"{qid}：不采纳该限制")
                continue
            normalized = _restriction_matches(target, terms)
            if not normalized:
                r.update(priority="required", status="pending",
                         binding_error="未能唯一匹配有效属性，请核对原题或补充关系说明。")
                continue
            existing = next((a for a in axioms if a.get("kind") == "restriction"
                             and all(a.get(k) == normalized[k]
                                     for k in ("subject", "predicate", "object", "operator", "value"))), None)
            if not existing:
                existing = {
                    **normalized, "axiom_id": f"ax-{len(axioms) + 1}",
                    "sources": r.get("sources") or [],
                    "question_ids": r.get("related_ids") or [qid],
                    "rationale": r.get("supplement") or r.get("question") or "",
                    "origin": "user_confirmed", "locked": True, "rule_id": r["rule_id"],
                    "cardinality": "optional",
                }
                axioms.append(existing)
            else:
                existing["locked"] = True
                if existing.get("origin") != "user_question":
                    existing["origin"] = "user_confirmed"
            r.update(status="decided", axiom_id=existing["axiom_id"])
            changes.append(f"{qid}：{r.get('question', '')} → {r['choice_labels'].get(choice, choice)}")
            continue
        target = r.get("target") or r
        key = contract.review_key(target)
        row = by_key.get(key)
        if row:
            r["related_ids"] = list(dict.fromkeys((r.get("related_ids") or []) + row["question_ids"]))
        if row and kind == "minimum" and row.get("origin") in ("user_question", "user_confirmed"):
            continue
        if row and kind == "upper" and row.get("upper_origin") in ("user_question", "user_confirmed"):
            continue
        if row and kind == "relation" and not choice:
            continue
        result.append(r)
        if not choice or choice not in r["choices"] or choice in ("review", "uncertain"):
            continue
        if choice == "explain" and not r.get("supplement", "").strip():
            continue
        qid = r["question_id"]
        label = r["choice_labels"][choice]
        if kind in ("semantic", "open"):
            if not relations and not terms.get("classes"):
                r.update(priority="required", status="pending", binding_error="补充后仍无法确定建模结果，请修改原题。")
                continue
            r["status"] = "decided"
            changes.append(f"{qid}：已按业务说明重新提取 · {label}")
            continue
        if choice == "deny":
            r["status"] = "decided"
            changes.append(f"{qid}：不采纳该建议关系")
            continue
        if (not _target_matches(target, properties)
                or (row and row.get("cardinality") == "forbidden")):
            r.update(priority="required", status="pending", binding_error="未能唯一匹配有效关系，请核对原题或补充关系说明。")
            continue
        if not row:
            if not r.get("target") and r["kind"] == "cardinality":
                r.update(priority="required", status="pending", binding_error="原关系已变化，请重新核对。")
                continue
            row = {k: target[k] for k in ("subject", "predicate", "object", "subject_label",
                                         "predicate_label", "object_label") if k in target}
            row.update(axiom_id="review-" + r["rule_id"], kind="object_property", cardinality="optional",
                       question_ids=r.get("related_ids") or [qid], sources=r.get("sources") or [],
                       rule_id=r["rule_id"])
            axioms.append(row)
            by_key[key] = row
        r.update(status="decided", axiom_id=row["axiom_id"])
        if kind == "upper":
            row["max_cardinality"] = 1 if choice == "one" else None
            row["upper_origin"] = "user_confirmed"
        elif kind == "minimum":
            row["cardinality"] = choice
        if row.get("origin") != "user_question":
            row.update(origin="user_confirmed", rationale=r.get("supplement") or r["question"])
        row["locked"] = True
        if kind == "minimum":
            row["rule_id"] = r["rule_id"]
        effect = "，新增最低数量约束" if choice == "required" else ""
        changes.append(f"{qid}：{r.get('question', '')} → {label}{effect}")
    return result
