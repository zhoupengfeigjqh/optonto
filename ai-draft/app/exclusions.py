"""答案约束条目的稳定签名、确定性文本与按签名过滤（纯函数，无 IO）。

人工排除的唯一身份是 ``signature``（语义字段规范化哈希），不含序号、运行 id 与展示文案；
过滤不得修改传入对象。签名、文本与过滤规则在定位、修订、报告与动作中共用这一份实现。
"""
from __future__ import annotations

import hashlib
import json

# 固定分区顺序（候选截断与展示顺序共用）
SECTION_ORDER = (
    ("relations", "relation"),
    ("restrictions", "restriction"),
    ("subclasses", "subclass"),
    ("disjoints", "disjoint"),
    ("equivalents", "equivalent"),
    ("subproperties", "subproperty"),
    ("inverses", "inverse"),
    ("characteristics", "characteristic"),
)
_KIND_TO_SECTION = {kind: section for section, kind in SECTION_ORDER}


def _text(value) -> str:
    return str(value if value is not None else "").strip()


def _label(item: dict, key: str, fallback_key: str) -> str:
    return _text(item.get(f"{key}_label")) or _text(item.get(fallback_key)) or "?"


def _is_constraint_relation(item: dict) -> bool:
    card = _text(item.get("cardinality")).lower() or "optional"
    return card in ("required", "forbidden") or item.get("max_cardinality") is not None


def _canonical(kind: str, item: dict) -> dict:
    """签名的语义字段（不含标签、理由、来源、序号与运行 id）。"""
    if kind == "relation":
        max_card = item.get("max_cardinality")
        return {
            "subject": _text(item.get("subject")), "predicate": _text(item.get("predicate")),
            "object": _text(item.get("object")),
            "cardinality": _text(item.get("cardinality")).lower() or "optional",
            "max_cardinality": max_card if isinstance(max_card, (int, float)) and not isinstance(max_card, bool)
            else (int(max_card) if str(max_card).isdigit() else None),
        }
    if kind == "restriction":
        value = item.get("value")
        return {
            "subject": _text(item.get("subject")), "predicate": _text(item.get("predicate")),
            "object": _text(item.get("object")),
            "property_kind": _text(item.get("property_kind")) or "object_property",
            "operator": _text(item.get("operator")),
            "value": value if isinstance(value, int) and not isinstance(value, bool) else None,
        }
    if kind == "subclass":
        return {"sub": _text(item.get("sub")), "sup": _text(item.get("sup"))}
    return {"subject": _text(item.get("subject")), "object": _text(item.get("object"))}


def signature_of(kind: str, item: dict) -> str:
    payload = json.dumps({"kind": kind, **_canonical(kind, item)}, ensure_ascii=False,
                         sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def constraint_text(kind: str, item: dict) -> str:
    """确定性公理表达式文本（不使用模型文案，不含运行期序号）。"""
    if kind == "relation":
        subj = _label(item, "subject", "subject")
        pred = _label(item, "predicate", "predicate")
        obj = _label(item, "object", "object")
        card = _text(item.get("cardinality")).lower() or "optional"
        max_card = item.get("max_cardinality")
        parts = []
        if card == "required":
            parts.append(f"{subj} ⊑ ∃{pred}.{obj}（至少一个）")
        elif card == "forbidden":
            parts.append(f"{subj} ⊑ ≤0 {pred}.{obj}（禁止）")
        if max_card is not None:
            parts.append(f"{subj} ⊑ ≤{max_card} {pred}.{obj}")
        if not parts:
            return f"{subj} —{pred}→ {obj}"
        return "；".join(parts)
    if kind == "restriction":
        subj = _label(item, "subject", "subject")
        pred = _label(item, "predicate", "predicate")
        obj = _label(item, "object", "object")
        operator = _text(item.get("operator"))
        value = item.get("value")
        if _text(item.get("property_kind")) == "data_property" or obj.startswith("xsd:"):
            target = f"{pred}（{obj}）"
        else:
            target = f"{pred}.{obj}"
        if operator == "some":
            return f"{subj} ⊑ ∃{target}"
        if operator == "only":
            return f"{subj} ⊑ ∀{target}"
        if operator == "min":
            return f"{subj} ⊑ ≥{value} {target}"
        if operator == "max":
            return f"{subj} ⊑ ≤{value} {target}"
        if operator == "exactly":
            return f"{subj} ⊑ ={value} {target}"
        return f"{subj} : {target} ({operator})"
    if kind == "subclass":
        return f"{_label(item, 'sub', 'sub')} ⊑ {_label(item, 'sup', 'sup')}"
    if kind == "disjoint":
        return f"{_label(item, 'subject', 'subject')} ⊥ {_label(item, 'object', 'object')}（互斥）"
    if kind == "equivalent":
        return f"{_label(item, 'subject', 'subject')} ≡ {_label(item, 'object', 'object')}（等价）"
    if kind == "subproperty":
        return f"{_label(item, 'subject', 'subject')} ⊑ {_label(item, 'object', 'object')}（属性）"
    if kind == "inverse":
        return f"{_label(item, 'subject', 'subject')} inverseOf {_label(item, 'object', 'object')}"
    if kind == "characteristic":
        name = _text(item.get("object")) or _text(item.get("object_label"))
        return f"{_label(item, 'subject', 'subject')} : {name}"
    return _text(item.get("text")) or kind


def _sources(item: dict) -> list[str]:
    rows = item.get("sources")
    return [str(q) for q in rows if q] if isinstance(rows, list) else []


def _summary(kind: str, item: dict) -> dict:
    return {
        "signature": signature_of(kind, item),
        "axiom_id": _text(item.get("axiom_id")) or None,
        "kind": kind,
        "text": constraint_text(kind, item),
        "sources": _sources(item),
        "locked": bool(item.get("locked")),
        "origin": _text(item.get("origin")) or "ai_inferred",
    }


def constraint_entries(answer: dict) -> list[dict]:
    """按固定分区顺序枚举 answer 中可排除的约束条目（类/属性声明不可枚举）。"""
    entries: list[dict] = []
    if not isinstance(answer, dict):
        return entries
    for section, kind in SECTION_ORDER:
        for item in answer.get(section) or []:
            if not isinstance(item, dict):
                continue
            if kind == "relation" and not _is_constraint_relation(item):
                continue
            entries.append({"section": section, "kind": kind, "item": item, **_summary(kind, item)})
    return entries


def exclusion_summary(item: dict, kind: str) -> dict:
    """单条约束条目的对外摘要（供动作/快照/测试复用）。"""
    return _summary(kind, item)


def remove_by_signatures(answer: dict, signatures) -> tuple[dict, set[str]]:
    """返回移除命中签名条目后的新答案与命中签名集合；原对象保持不变。"""
    targets = {str(sig) for sig in signatures or [] if sig}
    copied = json.loads(json.dumps(answer or {}, ensure_ascii=False))
    matched: set[str] = set()
    if not targets:
        return copied, matched
    for section, kind in SECTION_ORDER:
        rows = copied.get(section)
        if not isinstance(rows, list):
            continue
        kept = []
        for item in rows:
            if isinstance(item, dict):
                if kind == "relation" and not _is_constraint_relation(item):
                    kept.append(item)
                    continue
                sig = signature_of(kind, item)
                if sig in targets:
                    matched.add(sig)
                    continue
            kept.append(item)
        copied[section] = kept
    return copied, matched


def section_of_kind(kind: str) -> str | None:
    return _KIND_TO_SECTION.get(kind)


_AXIOM_KINDS = {
    "object_property": "relation", "restriction": "restriction", "subclass": "subclass",
    "disjoint": "disjoint", "equivalent": "equivalent", "subproperty": "subproperty",
    "inverse": "inverse", "characteristic": "characteristic",
}


def signature_of_axiom(axiom: dict) -> str | None:
    """推导公理（axioms.py 形态）与答案条目同一签名；声明类公理返回 None。"""
    if not isinstance(axiom, dict):
        return None
    kind = _AXIOM_KINDS.get(str(axiom.get("kind") or ""))
    if not kind:
        return None
    if kind == "subclass":
        return signature_of(kind, {"sub": axiom.get("subject"), "sup": axiom.get("object")})
    return signature_of(kind, axiom)


def signature_set(exclusions) -> set[str]:
    return {str(item.get("signature")) for item in exclusions or []
            if isinstance(item, dict) and item.get("signature")}
