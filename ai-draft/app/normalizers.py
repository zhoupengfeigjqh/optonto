"""阶段输出规范化与辅助上下文（纯函数，不调用模型、不写文件）。"""
from __future__ import annotations

import json
import re

import contract

from . import claro, config
from .rules import DATA_CHARACTERISTICS, OBJECT_CHARACTERISTICS, norm, normalize_term_kind



def aux_context(aux: dict, limit: int | None = None, *, terminology=False) -> str:
    from .workspace import StageError
    try:
        budget = min(limit or config.AUX_PREVIEW_CHARS, contract.AUX_PROMPT_BUDGET_CHARS)
        return contract.build_aux_context(aux, budget, terminology=terminology)
    except ValueError as error:
        raise StageError("constraints_over_budget", str(error)) from None


def _dump(data) -> str:
    return json.dumps(data, ensure_ascii=False)


# ─── 输出规范化 ──────────────────────────────────────────────────────────────


def original_atom(cq, reason):
    return {"id": f"{cq['id']}_a", "cq_id": cq["id"], "text": cq["text"],
            "claRO": "T0", "claRO_reason": reason, "question_type": "domain"}


def normalize_atoms(raw, cq: dict) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    qid = cq["id"]
    atoms, warnings = [], []
    rows = raw.get("atoms") or []
    seen = set()
    for item in rows:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        key = contract.normalize_text(text).rstrip("?")
        if not key or key in seen:
            continue
        seen.add(key)
        qtype = "specification" if str(item.get("question_type")).strip().lower() == "specification" else "domain"
        atom_id = f"{qid}_{chr(97 + len(atoms))}"
        raw_cla = str(item.get("claRO") if item.get("claRO") is not None else "").strip()
        template_id, reason = claro.normalize_claro(raw_cla)
        if reason == "compound":
            warnings.append(f"{atom_id}: CLaRO 模板 {raw_cla} 为 compound 模板，已记 T0")
        elif reason == "invalid":
            warnings.append(f"{atom_id}: CLaRO 编号「{raw_cla[:20]}」不在 atomic 模板列表中，已记 T0")
        atoms.append({
            "id": atom_id,
            "cq_id": qid,
            "text": text,
            "claRO": template_id,
            **({"claRO_reason": reason} if reason and reason != "none" else {}),
            "question_type": qtype,
        })
    if len(atoms) > 6:
        spec_atoms = [a for a in atoms if a["question_type"] == "specification"]
        if spec_atoms:
            warnings.append(f"{qid} 有效子题超过 6 条，保留 specification 原子用于阻断提示")
            atoms = spec_atoms
        else:
            warnings.append(f"{qid} 有效子题超过 6 条，已保留完整原题")
            atoms = [original_atom(cq, "fallback")]
    elif not atoms:
        warnings.append(f"{qid} 未返回有效子题，已保留完整原题")
        atoms = [original_atom(cq, "fallback")]
    elif len(atoms) == 1 and atoms[0]["claRO"] == "T0":
        atoms[0]["text"] = cq["text"]
    return {"atoms": atoms, "warnings": warnings}


def normalize_extraction(raw, atom_ids: list[str]) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    valid = set(atom_ids)
    candidates, named, seen = [], [], set()
    for item in raw.get("candidates") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        kind = normalize_term_kind(item.get("kind"))
        src = str(item.get("from") or "").strip()
        if src not in valid and len(atom_ids) == 1:
            src = atom_ids[0]
        if not name or not kind or src not in valid:
            continue
        key = (kind, norm(name), src)
        if key in seen:
            continue
        seen.add(key)
        candidates.append({
            "name": name, "kind": kind, "from": src,
            "implicit": str(item.get("implicit") or "").strip(),
            "rationale": str(item.get("rationale") or "").strip(),
        })
    for item in raw.get("named_mentions") or []:
        if isinstance(item, dict):
            text = str(item.get("text") or "").strip()
            src = str(item.get("from") or "").strip()
            if text:
                named.append({"text": text, "from": src if src in valid else ""})
    return {"candidates": candidates, "named_mentions": named}


def normalize_identification(raw, candidates: list[dict], atom_ids: list[str]) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    valid = set(atom_ids)
    origins = {}
    for candidate in candidates:
        if candidate.get("from") in valid:
            origins.setdefault(norm(candidate["name"]), set()).add(candidate["from"])
    terms, seen = [], set()
    for item in raw.get("terms") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        kind = normalize_term_kind(item.get("kind"))
        if not name or not kind or norm(name) not in origins:
            continue
        src = str(item.get("from") or "").strip()
        sources = origins[norm(name)]
        if not src and len(sources) == 1:
            src = next(iter(sources))
        if src not in sources:
            continue
        key = (kind, norm(name), src)
        if key in seen:
            continue
        seen.add(key)
        terms.append({
            "name": name, "kind": kind, "from": src,
            "domain": str(item.get("domain") or "").strip(),
            "range": str(item.get("range") or "").strip(),
            "rationale": str(item.get("rationale") or "").strip(),
        })
    dropped = []
    for item in raw.get("dropped") or []:
        if isinstance(item, dict) and str(item.get("name") or "").strip():
            dropped.append({"name": str(item["name"]).strip(),
                            "reason": str(item.get("reason") or "").strip()})
    return {"terms": terms, "dropped": dropped}


def normalize_tests(raw, questions: list[dict], atoms: list[dict]) -> dict:
    """兼容 MASEO 分组输出 {cq_id, tests: [...]} 与历史扁平 {question_id, expression}。"""
    raw = raw if isinstance(raw, dict) else {}
    valid_q = {q["id"] for q in questions or []}
    atom_to_q = {str(a.get("id")): str(a.get("cq_id")) for a in atoms or []}
    rows = raw.get("tests")
    rows = rows if isinstance(rows, list) else []
    tests, seen = [], set()

    def add(qid, covers, expression, rationale=""):
        if not expression or qid not in valid_q:
            return
        key = (qid, expression)
        if key in seen:
            return
        seen.add(key)
        tests.append({
            "test_id": f"t-{len(tests) + 1}", "question_id": qid,
            "covers": covers, "expression": expression,
            "rationale": str(rationale or "").strip(),
            "syntax_supported": contract.themis_syntax_supported(expression),
        })

    for item in rows:
        if not isinstance(item, dict):
            continue
        grouped = item.get("tests")
        if isinstance(grouped, str):
            grouped = [grouped]
        if isinstance(grouped, list):
            raw_qid = str(item.get("cq_id") or item.get("question_id") or "").strip()
            qid = raw_qid if raw_qid in valid_q else atom_to_q.get(raw_qid, "")
            rationale = str(item.get("rationale") or "").strip()
            for statement in grouped:
                if not isinstance(statement, str):
                    continue
                add(qid, "", " ".join(statement.split()), rationale)
            continue
        expression = " ".join(str(item.get("expression") or "").split())
        covers = str(item.get("covers") or "").strip()
        qid = str(item.get("question_id") or "").strip()
        if qid not in valid_q:
            qid = atom_to_q.get(covers, "")
        if covers in atom_to_q and atom_to_q[covers] != qid:
            continue
        add(qid, covers, expression, item.get("rationale"))
    return {"tests": tests, "skipped_reason": None}


def adjust_tests_for_decisions(existing: dict, derived: dict) -> dict:
    """修改稿复用父任务测试：按用户决定增删最低数量测试，不重新调用模型。"""
    tests = [dict(t) for t in (existing or {}).get("tests") or [] if t.get("expression")]
    used_ids = {item.get("test_id") for item in tests}
    rules = derived.get("rules") or []
    min_pattern = re.compile(r"^(\w+) subClassOf (\w+) min \d+ (\w+)$", re.I)
    for rule in rules:
        if rule.get("answer_type") == "minimum" and rule.get("target"):
            rule = {**rule, **rule["target"], "kind": "cardinality"}
        if rule.get("kind") != "cardinality":
            continue
        key_expr = f"{rule['subject']} subClassOf {rule['predicate']} min 1 {rule['object']}"
        if rule.get("status") == "decided" and rule.get("decision") == "required":
            if not any(t.get("question_id") == rule["question_id"] and t["expression"] == key_expr for t in tests):
                tests.append({
                    "test_id": "", "question_id": rule["question_id"], "covers": "",
                    "expression": key_expr,
                    "rationale": "根据用户确认的最低数量规则补充测试",
                    "syntax_supported": True,
                })
        elif rule.get("status") == "decided" and rule.get("decision") == "optional":
            def keep(item):
                if item.get("question_id") != rule["question_id"]:
                    return True
                match = min_pattern.match(item.get("expression", ""))
                return not (match and (match.group(1), match.group(2), match.group(3))
                            == (rule["subject"], rule["predicate"], rule["object"]))
            tests = [t for t in tests if keep(t)]
    for index, item in enumerate(tests, 1):
        if not item.get("test_id"):
            while f"t-{index}" in used_ids:
                index += 1
            item["test_id"] = f"t-{index}"
            used_ids.add(item["test_id"])
        item["syntax_supported"] = contract.themis_syntax_supported(item.get("expression", ""))
    return {"tests": tests, "skipped_reason": None, "adjusted_for_decisions": True}


def normalize_correction(raw, terms: dict, current: dict,
                         questions: list[dict], exclusions=None) -> dict:
    """修正输出规范化：只能修复结构/覆盖缺陷，不得删除或新增未确认的强制约束。"""
    raw = raw if isinstance(raw, dict) else {}
    valid_q = {q["id"] for q in questions or []}
    class_map = {c["local_name"]: c for c in terms.get("classes") or []}
    obj_map = {p["local_name"]: p for p in terms.get("object_properties") or []}
    data_map = {p["local_name"]: p for p in terms.get("data_properties") or []}

    classes = {c["local_name"]: dict(c) for c in current.get("classes") or []}
    for item in raw.get("classes") or []:
        if not isinstance(item, dict):
            continue
        local = item.get("local_name")
        if local in class_map and local not in classes:
            base = class_map[local]
            classes[local] = {
                "local_name": local, "label": base["label"],
                "aliases": list(base.get("aliases") or []),
                "comment": str(item.get("comment") or "").strip(),
                "sources": [q for q in (item.get("sources") or []) if q in valid_q] or list(base.get("question_ids") or []),
            }
        elif local in classes and item.get("comment"):
            classes[local]["comment"] = str(item.get("comment")).strip()
    # 保留术语表中应有但被误删的实体（不得删除已提取术语）
    for local, base in class_map.items():
        if local not in classes:
            classes[local] = {
                "local_name": local, "label": base["label"], "aliases": list(base.get("aliases") or []),
                "comment": "", "sources": list(base.get("question_ids") or []),
            }

    object_properties = {p["local_name"]: dict(p) for p in current.get("object_properties") or []}
    for local, base in obj_map.items():
        if local not in object_properties:
            object_properties[local] = {
                "local_name": local, "label": base["label"], "aliases": list(base.get("aliases") or []),
                "domain": base["domain"], "range": base["range"],
                "rationale": str(base.get("description") or ""),
                "sources": list(base.get("question_ids") or []),
            }
    for item in raw.get("object_properties") or []:
        if isinstance(item, dict) and item.get("local_name") in object_properties and item.get("rationale"):
            object_properties[item["local_name"]]["rationale"] = str(item["rationale"]).strip()

    data_properties = {p["local_name"]: dict(p) for p in current.get("data_properties") or []}
    for local, base in data_map.items():
        if local not in data_properties:
            data_properties[local] = {
                "local_name": local, "label": base["label"], "aliases": list(base.get("aliases") or []),
                "domain": base["domain"], "range": base["range"],
                "rationale": str(base.get("description") or ""),
                "sources": list(base.get("question_ids") or []),
            }
    for item in raw.get("data_properties") or []:
        if isinstance(item, dict) and item.get("local_name") in data_properties and item.get("rationale"):
            data_properties[item["local_name"]]["rationale"] = str(item["rationale"]).strip()

    subclasses = {("subclass", s["sub"], s["sup"]): dict(s) for s in current.get("subclasses") or []}
    for item in raw.get("subclasses") or []:
        if not isinstance(item, dict):
            continue
        sub, sup = item.get("sub"), item.get("sup")
        if sub in classes and sup in classes and sub != sup and ("subclass", sub, sup) not in subclasses:
            subclasses[("subclass", sub, sup)] = {
                "sub": sub, "sup": sup, "origin": "ai_corrected",
                "axiom_id": f"fix-sub-{len(subclasses) + 1}",
                "sources": [q for q in (item.get("sources") or []) if q in valid_q],
                "rationale": str(item.get("rationale") or "").strip(),
            }

    relations = {}
    for rel in current.get("relations") or []:
        relations[(rel["subject"], rel["predicate"], rel["object"])] = dict(rel)
    for item in raw.get("relations") or []:
        if not isinstance(item, dict):
            continue
        subj, pred, obj = item.get("subject"), item.get("predicate"), item.get("object")
        if subj not in classes or obj not in classes or pred not in object_properties:
            continue
        base = obj_map.get(pred)
        if not base or base["domain"] != subj or base["range"] != obj:
            continue
        key = (subj, pred, obj)
        if key in relations:
            continue
        # 新增关系一律为可空关系：模型修正不得新增未确认的强制数量限制
        relations[key] = {
            "axiom_id": f"fix-{len(relations) + 1}", "subject": subj,
            "subject_label": classes[subj].get("label", subj),
            "predicate": pred, "predicate_label": object_properties[pred].get("label", pred),
            "object": obj, "object_label": classes[obj].get("label", obj),
            "cardinality": "optional", "sources": [q for q in (item.get("sources") or []) if q in valid_q],
            "rationale": str(item.get("rationale") or "").strip(),
            "origin": "ai_corrected", "locked": False, "rule_id": None,
        }
    # 已确认/原题强制的约束按当前记录锁定，修正不得改动
    for rel in current.get("relations") or []:
        if rel.get("locked") or rel.get("origin") in ("user_question", "user_confirmed"):
            relations[(rel["subject"], rel["predicate"], rel["object"])] = dict(rel)

    obj_props = object_properties
    data_props = data_properties
    prop_labels = {p: row.get("label", p) for p, row in obj_props.items()}
    prop_labels.update({p: row.get("label", p) for p, row in data_props.items()})

    def sources_of(item: dict) -> list[str]:
        rows = item.get("sources")
        return [q for q in rows if q in valid_q] if isinstance(rows, list) else []

    restrictions = [dict(r) for r in current.get("restrictions") or []]

    def rest_key(sub, pred, obj, op, value):
        return (sub, pred, str(obj or "").replace("xsd:", ""), op, value)

    rest_keys = {rest_key(r.get("subject"), r.get("predicate"), r.get("object"),
                          r.get("operator"), r.get("value")) for r in restrictions}
    allowed_xsd = ("string", "integer", "decimal", "boolean", "dateTime")
    for item in raw.get("restrictions") or []:
        if not isinstance(item, dict):
            continue
        sub, pred, op = item.get("subject"), item.get("predicate"), item.get("operator")
        if sub not in classes or op not in ("some", "only"):
            continue
        if pred in obj_props:
            kind = "object_property"
            obj = item.get("object")
            if obj not in classes:
                continue
        elif pred in data_props:
            kind = "data_property"
            raw_xsd = str(item.get("object") or data_props[pred].get("range") or "")
            raw_xsd = raw_xsd.split(":")[-1].split("#")[-1].strip()
            if raw_xsd not in allowed_xsd:
                continue
            obj = f"xsd:{raw_xsd}"
        else:
            continue
        key = rest_key(sub, pred, obj, op, None)
        if key in rest_keys:
            continue
        rest_keys.add(key)
        restrictions.append({
            "axiom_id": f"fix-rest-{len(restrictions) + 1}", "subject": sub,
            "subject_label": classes[sub].get("label", sub), "predicate": pred,
            "predicate_label": prop_labels.get(pred, pred), "object": obj,
            "object_label": obj, "property_kind": kind, "operator": op, "value": None,
            "sources": sources_of(item), "rationale": str(item.get("rationale") or "").strip(),
            "origin": "ai_corrected", "locked": False,
        })

    def pair_labels(sub, obj):
        return (classes.get(sub, {}).get("label") or prop_labels.get(sub) or sub,
                classes.get(obj, {}).get("label") or prop_labels.get(obj) or obj)

    def merge_pairs(field: str, prefix: str, valid_pair, *, symmetric=True, exclude_pairs=None):
        rows = [dict(r) for r in current.get(field) or []]
        seen = {(frozenset((r["subject"], r["object"])) if symmetric
                 else (r["subject"], r["object"])) for r in rows}
        exclude_pairs = exclude_pairs or set()
        for item in raw.get(field) or []:
            if not isinstance(item, dict):
                continue
            sub, obj = item.get("subject"), item.get("object")
            if sub == obj or not valid_pair(sub, obj):
                continue
            key = frozenset((sub, obj)) if symmetric else (sub, obj)
            if key in seen or key in exclude_pairs:
                continue
            seen.add(key)
            slabel, olabel = pair_labels(sub, obj)
            rows.append({
                "axiom_id": f"fix-{prefix}-{len(rows) + 1}", "subject": sub, "subject_label": slabel,
                "object": obj, "object_label": olabel, "sources": sources_of(item),
                "rationale": str(item.get("rationale") or "").strip(), "origin": "ai_corrected",
            })
        return rows

    def class_pair(sub, obj):
        return sub in classes and obj in classes

    def subprop_pair(sub, obj):
        return (sub in obj_props and obj in obj_props) or (sub in data_props and obj in data_props)

    current_equiv_pairs = {frozenset((r["subject"], r["object"]))
                          for r in current.get("equivalents") or []}
    disjoints = merge_pairs("disjoints", "dis", class_pair, exclude_pairs=current_equiv_pairs)
    disjoint_pairs = {frozenset((r["subject"], r["object"])) for r in disjoints}
    equivalents = merge_pairs("equivalents", "eq", class_pair, exclude_pairs=disjoint_pairs)

    subproperties = merge_pairs("subproperties", "subp", subprop_pair, symmetric=False)
    inverses = merge_pairs("inverses", "inv", lambda s, o: s in obj_props and o in obj_props)

    characteristics = [dict(r) for r in current.get("characteristics") or []]
    char_keys = {(r.get("subject"), r.get("object")) for r in characteristics}
    for item in raw.get("characteristics") or []:
        if not isinstance(item, dict):
            continue
        sub = item.get("subject")
        name = str(item.get("object") or "").strip()
        if sub not in obj_props and sub not in data_props:
            continue
        if name not in OBJECT_CHARACTERISTICS:
            continue
        if sub not in obj_props and name not in DATA_CHARACTERISTICS:
            continue
        if (sub, name) in char_keys:
            continue
        char_keys.add((sub, name))
        characteristics.append({
            "axiom_id": f"fix-char-{len(characteristics) + 1}", "subject": sub,
            "subject_label": prop_labels.get(sub, sub), "object": name, "object_label": name,
            "sources": sources_of(item), "rationale": str(item.get("rationale") or "").strip(),
            "origin": "ai_corrected",
        })

    result = {
        "classes": list(classes.values()),
        "object_properties": list(object_properties.values()),
        "data_properties": list(data_properties.values()),
        "subclasses": list(subclasses.values()),
        "relations": list(relations.values()),
        "disjoints": disjoints, "equivalents": equivalents,
        "subproperties": subproperties, "inverses": inverses,
        "characteristics": characteristics, "restrictions": restrictions,
    }
    from . import exclusions as exclusion_lib
    signatures = exclusion_lib.signature_set(exclusions)
    if signatures:
        result, _matched = exclusion_lib.remove_by_signatures(result, signatures)
    return result
