"""结构化 Answer 归一化：把绑定术语表与最终公理合并为 Answer（模型只能补充注释/别名）。"""
from __future__ import annotations

from . import exclusions as exclusion_lib



# ─── 结构化 Answer 归一化 ────────────────────────────────────────────────────


def normalize_answer(llm_answer: dict | None, terms: dict, derived: dict, questions: list[dict],
                     base_answer: dict | None = None, exclusions=None) -> dict:
    """把绑定术语表与最终公理合并为结构化 Answer；模型只能补充注释/别名，不能删减约束。"""
    llm_answer = llm_answer if isinstance(llm_answer, dict) else {}
    base_answer = base_answer if isinstance(base_answer, dict) else {}
    valid_qids = {q["id"] for q in questions or []}

    def find_llm(section: str, local: str):
        for source in (llm_answer, base_answer):
            for item in source.get(section) or []:
                if isinstance(item, dict) and item.get("local_name") == local:
                    return item
        return None

    def qids_of(sources, fallback):
        found = [q for q in (sources or []) if q in valid_qids]
        return found or list(fallback or [])

    def merged_aliases(base: dict, enriched: dict, label: str) -> list[str]:
        aliases = []
        for alias in list(base.get("aliases") or []) + list(enriched.get("aliases") or []):
            alias = str(alias).strip()
            if alias and alias not in aliases and alias != label:
                aliases.append(alias)
        return aliases

    classes = []
    for cls in terms.get("classes") or []:
        enriched = find_llm("classes", cls["local_name"]) or {}
        classes.append({
            "local_name": cls["local_name"], "label": cls["label"],
            "aliases": merged_aliases(cls, enriched, cls["label"]),
            "comment": str(enriched.get("comment") or "").strip(),
            "sources": qids_of(cls.get("question_ids"), []),
        })

    object_properties, data_properties, subclasses, relations = [], [], [], []
    disjoints, equivalents, subproperties, inverses, characteristics = [], [], [], [], []
    restrictions = []
    # 未接受的提议不能仅靠精炼词表写入图。保留有其他公理支持的属性。
    excluded = {r["proposal"]["predicate"] for r in derived.get("rules") or []
                if r.get("proposal") and r.get("decision") != "confirm"
                and r["proposal"].get("kind") != "restriction"}
    excluded.difference_update(a["predicate"] for a in derived.get("axioms") or []
                               if a.get("kind") == "object_property")
    for prop in terms.get("object_properties") or []:
        if prop["local_name"] in excluded:
            continue
        enriched = find_llm("object_properties", prop["local_name"]) or {}
        object_properties.append({
            "local_name": prop["local_name"], "label": prop["label"],
            "aliases": merged_aliases(prop, enriched, prop["label"]),
            "domain": prop["domain"], "range": prop["range"],
            "rationale": str(prop.get("description") or enriched.get("rationale") or "").strip(),
            "sources": qids_of(prop.get("question_ids"), []),
        })
    for prop in terms.get("data_properties") or []:
        enriched = find_llm("data_properties", prop["local_name"]) or {}
        data_properties.append({
            "local_name": prop["local_name"], "label": prop["label"],
            "aliases": merged_aliases(prop, enriched, prop["label"]),
            "domain": prop["domain"], "range": prop["range"],
            "rationale": str(prop.get("description") or enriched.get("rationale") or "").strip(),
            "sources": qids_of(prop.get("question_ids"), []),
        })
    for axiom in derived.get("axioms") or []:
        qids = qids_of(axiom.get("question_ids"), [])
        if axiom["kind"] == "subclass":
            subclasses.append({
                "sub": axiom["subject"], "sup": axiom["object"],
                "axiom_id": axiom.get("axiom_id"), "origin": axiom.get("origin", "ai_inferred"),
                "sources": qids, "rationale": axiom.get("rationale", ""),
            })
        elif axiom["kind"] == "object_property":
            relations.append({
                "axiom_id": axiom["axiom_id"], "subject": axiom["subject"], "subject_label": axiom.get("subject_label", ""),
                "predicate": axiom["predicate"], "predicate_label": axiom.get("predicate_label", ""),
                "object": axiom["object"], "object_label": axiom.get("object_label", ""),
                "cardinality": axiom.get("cardinality", "optional"),
                "max_cardinality": axiom.get("max_cardinality"),
                "sources": qids, "rationale": axiom.get("rationale", ""),
                "origin": axiom.get("origin", "ai_inferred"), "locked": bool(axiom.get("locked")),
                "rule_id": axiom.get("rule_id"),
            })
        elif axiom["kind"] == "data_property":
            for entry in data_properties:
                if entry["local_name"] == axiom["predicate"] and not entry["rationale"]:
                    entry["rationale"] = axiom.get("rationale", "")
        elif axiom["kind"] == "restriction":
            restrictions.append({
                "axiom_id": axiom.get("axiom_id"), "subject": axiom["subject"],
                "subject_label": axiom.get("subject_label", ""),
                "predicate": axiom["predicate"], "predicate_label": axiom.get("predicate_label", ""),
                "object": axiom["object"], "object_label": axiom.get("object_label", ""),
                "property_kind": axiom.get("property_kind", "object_property"),
                "operator": axiom.get("operator"), "value": axiom.get("value"),
                "sources": qids, "rationale": axiom.get("rationale", ""),
                "origin": axiom.get("origin", "ai_inferred"),
                "locked": bool(axiom.get("locked")),
            })
        elif axiom["kind"] in ("disjoint", "equivalent", "subproperty", "inverse", "characteristic"):
            bucket = {
                "disjoint": disjoints, "equivalent": equivalents, "subproperty": subproperties,
                "inverse": inverses, "characteristic": characteristics,
            }[axiom["kind"]]
            bucket.append({
                "axiom_id": axiom.get("axiom_id"), "subject": axiom["subject"],
                "subject_label": axiom.get("subject_label", ""),
                "object": axiom["object"], "object_label": axiom.get("object_label", ""),
                "sources": qids, "rationale": axiom.get("rationale", ""),
                "origin": axiom.get("origin", "ai_inferred"),
            })
    result = {
        "classes": classes, "object_properties": object_properties,
        "data_properties": data_properties, "subclasses": subclasses,
        "relations": relations, "disjoints": disjoints, "equivalents": equivalents,
        "subproperties": subproperties, "inverses": inverses,
        "characteristics": characteristics, "restrictions": restrictions,
    }
    signatures = exclusion_lib.signature_set(exclusions)
    if signatures:
        result, _matched = exclusion_lib.remove_by_signatures(result, signatures)
    return result

