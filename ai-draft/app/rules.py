"""术语表规范化与确定性裁剪（展开、绑定、精炼）。

- 所有模型输出的术语统一在此规范化：local_name 只接受 ASCII 标识，其余生成 ClassN/PropN/DataN；
- normalize_answer 位于 answer.py，原子公理与规则推导位于 axioms.py。
"""
from __future__ import annotations

import re
import unicodedata

MANDATORY_RE = re.compile(r"(必须|至少[一1]个|至少有|不少于|都要|都应|全部都要|不得没有|不允许没有|不可缺少)")
FORBIDDEN_RE = re.compile(r"(禁止|不允许关联|严禁|不得关联|不可关联|不能关联)")
LOCAL_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
XSD_TYPES = {"string", "integer", "decimal", "boolean", "dateTime"}
# OWL 2 数据类型映射不含 xsd:date（HermiT 会报 UnsupportedDatatypeException），归一为最接近的 xsd:dateTime
XSD_ALIASES = {"date": "dateTime"}
XSD_PREFIX = "http://www.w3.org/2001/XMLSchema#"
OBJECT_CHARACTERISTICS = (
    "FunctionalProperty", "InverseFunctionalProperty", "TransitiveProperty",
    "SymmetricProperty", "AsymmetricProperty", "ReflexiveProperty", "IrreflexiveProperty",
)
DATA_CHARACTERISTICS = ("FunctionalProperty",)
RESTRICTION_OPERATORS = ("some", "only", "min", "max", "exactly")
_RESTRICTION_ALIASES = {
    "some": "some", "somevaluesfrom": "some", "exists": "some", "existential": "some",
    "only": "only", "allvaluesfrom": "only", "universal": "only", "forall": "only",
    "min": "min", "mincardinality": "min", "minqualifiedcardinality": "min",
    "atleast": "min", "minimum": "min",
    "max": "max", "maxcardinality": "max", "maxqualifiedcardinality": "max",
    "atmost": "max", "maximum": "max",
    "exactly": "exactly", "exact": "exactly", "cardinality": "exactly",
    "qualifiedcardinality": "exactly", "exactcardinality": "exactly",
}
_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CHARACTERISTIC_ALIASES = {
    "functional": "FunctionalProperty",
    "inversefunctional": "InverseFunctionalProperty",
    "transitive": "TransitiveProperty",
    "symmetric": "SymmetricProperty",
    "asymmetric": "AsymmetricProperty",
    "reflexive": "ReflexiveProperty",
    "irreflexive": "IrreflexiveProperty",
}


def normalize_characteristic(value) -> str:
    key = re.sub(r"[^a-z]", "", str(value or "").casefold())
    if key.startswith("owl"):
        key = key[3:]
    if key.endswith("property"):
        key = key[:-8]
    return _CHARACTERISTIC_ALIASES.get(key, "")


def normalize_restriction_operator(value) -> str:
    text = str(value or "").strip().casefold()
    # 先匹配包含“只能”的完整上限短语，避免“最多只能”被后面的“只能”误判为 only。
    for word, operator in (("最多只能", "max"), ("至多只能", "max"),
                           ("存在", "some"), ("只能", "only"), ("仅能", "only"),
                           ("只允许", "only"), ("仅允许", "only"),
                           ("全部", "only"), ("所有", "only"),
                           ("至少", "min"), ("不少于", "min"), ("最少", "min"), ("不低于", "min"),
                           ("最多", "max"), ("至多", "max"), ("不超过", "max"), ("不多于", "max"),
                           ("恰好", "exactly"), ("正好", "exactly"), ("有且仅有", "exactly")):
        if word in text:
            return operator
    key = re.sub(r"[^a-z]", "", text)
    if key.startswith("owl"):
        key = key[3:]
    return _RESTRICTION_ALIASES.get(key, "")


def parse_restriction_value(value) -> int | None:
    """把限制数量规范为非负整数；非法值返回 None。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    text = str(value if value is not None else "").strip()
    if not text:
        return None
    if re.fullmatch(r"\d+", text):
        return int(text)
    if text in _CN_DIGITS:
        return _CN_DIGITS[text]
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        if (left and left not in _CN_DIGITS) or (right and right not in _CN_DIGITS):
            return None
        return tens * 10 + ones
    return None

def norm(value) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value or ""))).strip().casefold()


TERM_KIND_ALIASES = {
    "class": "class", "类": "class", "对象类": "class",
    "object_property": "object_property", "objectproperty": "object_property",
    "object property": "object_property", "对象属性": "object_property",
    "data_property": "data_property", "dataproperty": "data_property",
    "data property": "data_property", "数据属性": "data_property",
}


def normalize_term_kind(value) -> str:
    return TERM_KIND_ALIASES.get(str(value or "").strip().casefold(), "")


def resolve_source_refs(sources, atoms: list[dict]) -> tuple[list[str], list[str], list[str]]:
    """把术语来源解析为 (原子题ID列表, 原题ID列表, 未知来源列表)，兼容两类编号。"""
    atom_to_q = atom_questions(atoms)
    q_to_atoms = {}
    for aid, qids in atom_to_q.items():
        for qid in qids:
            if qid:
                q_to_atoms.setdefault(qid, []).append(aid)
    if isinstance(sources, str):
        sources = [sources]
    elif not isinstance(sources, (list, tuple)):
        sources = []
    atom_ids, qids, unknown = [], [], []
    for raw in sources:
        src = str(raw).strip()
        if not src:
            if "" not in unknown:
                unknown.append("")
            continue
        if src in atom_to_q:
            if src not in atom_ids:
                atom_ids.append(src)
            for qid in atom_to_q[src]:
                if qid and qid not in qids:
                    qids.append(qid)
        elif src in q_to_atoms:
            for aid in q_to_atoms[src]:
                if aid not in atom_ids:
                    atom_ids.append(aid)
            if src not in qids:
                qids.append(src)
        else:
            if src not in unknown:
                unknown.append(src)
    return atom_ids, qids, unknown


def ascii_local(raw: str, fallback: str) -> str:
    text = str(raw or "").strip()
    if LOCAL_NAME_RE.match(text):
        return text
    return fallback


def normalize_xsd(value: str) -> str:
    text = str(value or "string").split("#")[-1].split(":")[-1].strip()
    text = XSD_ALIASES.get(text, text)
    return text if text in XSD_TYPES else "string"


def atom_questions(atoms: list[dict]) -> dict[str, list[str]]:
    """原子 CQ → 所属原题列表。"""
    mapping: dict[str, list[str]] = {}
    for atom in atoms or []:
        mapping.setdefault(str(atom.get("id", "")), []).append(str(atom.get("cq_id", "")))
    return mapping


def build_binding_terms(identified: dict, atoms: list[dict]) -> dict:
    """TermRefinement 关闭时的确定性绑定（不调用模型）。"""
    atom_to_q = atom_questions(atoms)
    classes, obj_props, data_props = {}, {}, {}
    source_warnings = []
    used = set()

    def unique_local(value, prefix, index):
        base = ascii_local(value, f"{prefix}{index}")
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}{suffix}"
            suffix += 1
        used.add(candidate)
        return candidate

    def qids(sources):
        found = []
        for src in sources or []:
            for qid in atom_to_q.get(src, []):
                if qid and qid not in found:
                    found.append(qid)
        return found

    identified = identified if isinstance(identified, dict) else {}
    raw_terms = identified.get("terms") if isinstance(identified.get("terms"), list) else []

    def merge_sources(entry, src):
        entry["sources"] = list(dict.fromkeys(entry["sources"] + src))
        entry["question_ids"] = qids(entry["sources"])

    def resolve_term_sources(term, label, kind_label):
        atom_ids, _, unknown = resolve_source_refs(
            [term.get("from")] if term.get("from") else [], atoms)
        if unknown:
            source_warnings.append(f"{kind_label}「{label}」忽略未知来源：{'、'.join(unknown)}")
        if not atom_ids:
            source_warnings.append(f"{kind_label}「{label}」缺少有效来源")
        return atom_ids

    for term in raw_terms:
        if not isinstance(term, dict):
            continue
        name = str(term.get("name", "")).strip()
        kind = normalize_term_kind(term.get("kind"))
        if not name:
            continue
        kind_label = {"class": "类", "object_property": "对象属性", "data_property": "数据属性"}.get(kind, "术语")
        src = resolve_term_sources(term, name, kind_label)
        if kind == "class":
            key = norm(name)
            if key in classes:
                merge_sources(classes[key], src)
            else:
                classes[key] = {
                    "local_name": unique_local(term.get("local_name"), "Class", len(classes) + 1),
                    "label": name, "aliases": [], "sources": src, "question_ids": qids(src),
                }
        elif kind in ("object_property", "data_property"):
            key = (norm(name), norm(term.get("domain", "")), norm(term.get("range", "")))
            target = obj_props if kind == "object_property" else data_props
            if key in target:
                merge_sources(target[key], src)
                continue
            target[key] = {
                "label": name, "raw_name": name, "aliases": [],
                "domain_label": str(term.get("domain", "")).strip(),
                "range_label": str(term.get("range", "")).strip(),
                "sources": src, "question_ids": qids(src),
            }
    # 补齐 local_name 与 domain/range 映射
    label_to_local = {norm(c["label"]): c["local_name"] for c in classes.values()}
    for index, prop in enumerate(obj_props.values(), 1):
        prop["local_name"] = unique_local(None, "Prop", index)
        prop["domain"] = label_to_local.get(norm(prop.pop("domain_label")), "")
        prop["range"] = label_to_local.get(norm(prop.pop("range_label")), "")
    for index, prop in enumerate(data_props.values(), 1):
        prop["local_name"] = unique_local(None, "Data", index)
        prop["domain"] = label_to_local.get(norm(prop.pop("domain_label")), "")
        prop["range"] = "xsd:" + normalize_xsd(prop.pop("range_label"))
    return {
        "classes": list(classes.values()),
        "unbound_properties": [p for p in obj_props.values() if not p["domain"] or not p["range"]]
                              + [p for p in data_props.values() if not p["domain"]],
        "object_properties": [p for p in obj_props.values() if p["domain"] and p["range"]],
        "data_properties": [p for p in data_props.values() if p["domain"]],
        "merges": [], "pruned": [], "named_mentions": [], "source_warnings": source_warnings,
    }


def normalize_refined_terms(raw: dict, atoms: list[dict]) -> dict:
    """把 TermRefinement 的模型输出规范为绑定术语表（校验 local_name/domain/range、去重、来源）。"""
    raw = raw if isinstance(raw, dict) else {}
    used = set()
    source_warnings = []

    def rows(value):
        return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []

    def list_value(value):
        return list(value) if isinstance(value, list) else []

    def clean_aliases(item: dict, label: str) -> list[str]:
        value = item.get("aliases")
        if isinstance(value, str):
            alias_values = [value]
        elif isinstance(value, (list, tuple)):
            alias_values = value
        else:
            alias_values = []
        aliases, seen = [], set()
        for alias in alias_values:
            text = str(alias).strip()
            key = norm(text)
            if text and text != label and key not in seen:
                seen.add(key)
                aliases.append(text)
        return aliases

    def merge_unique(*groups):
        merged = []
        for group in groups:
            for value in group or []:
                if value and value not in merged:
                    merged.append(value)
        return merged

    def unique_local(value, prefix, index):
        base = ascii_local(value, f"{prefix}{index}")
        candidate = base
        suffix = 2
        while candidate in used:
            candidate = f"{base}{suffix}"
            suffix += 1
        used.add(candidate)
        return candidate

    def resolve_term_sources(item, label, kind_label):
        atom_ids, qids, unknown = resolve_source_refs(item.get("sources") or [], atoms)
        if unknown:
            source_warnings.append(f"{kind_label}「{label}」忽略未知来源：{'、'.join(unknown)}")
        if not atom_ids:
            source_warnings.append(f"{kind_label}「{label}」缺少有效来源")
        return atom_ids, qids

    classes = []
    class_by_label = {}
    for index, item in enumerate(rows(raw.get("classes")), 1):
        label = str(item.get("label") or item.get("local_name") or "").strip()
        if not label:
            continue
        aliases = clean_aliases(item, label)
        sources, qids = resolve_term_sources(item, label, "类")
        key = norm(label)
        if key in class_by_label:
            entry = class_by_label[key]
            entry["aliases"] = merge_unique(entry["aliases"], aliases)
            entry["sources"] = merge_unique(entry["sources"], sources)
            entry["question_ids"] = merge_unique(entry["question_ids"], qids)
            continue
        local = unique_local(item.get("local_name"), "Class", index)
        entry = {
            "local_name": local, "label": label,
            "aliases": aliases,
            "sources": sources, "question_ids": qids,
        }
        classes.append(entry)
        class_by_label[key] = entry

    class_by_local = {}
    for entry in classes:
        class_by_local[entry["local_name"]] = entry
        class_by_local[norm(entry["local_name"])] = entry
        class_by_local[norm(entry["label"])] = entry
    for entry in classes:
        for alias in entry["aliases"]:
            class_by_local.setdefault(norm(alias), entry)

    def find_class(ref):
        if not ref:
            return None
        entry = class_by_local.get(str(ref)) or class_by_local.get(norm(ref))
        return entry["local_name"] if entry else None

    object_props, data_props, unbound = [], [], []
    obj_seen, data_seen = {}, {}
    for index, item in enumerate(rows(raw.get("object_properties")), 1):
        label = str(item.get("label") or "").strip()
        domain, rng = find_class(item.get("domain")), find_class(item.get("range"))
        if not label or not domain or not rng:
            unbound.append({**item, "label": label or str(item.get("local_name") or "未知对象属性")})
            continue
        aliases = clean_aliases(item, label)
        sources, qids = resolve_term_sources(item, label, "对象属性")
        key = (norm(label), domain, rng)
        if key in obj_seen:
            entry = obj_seen[key]
            entry["aliases"] = merge_unique(entry["aliases"], aliases)
            entry["sources"] = merge_unique(entry["sources"], sources)
            entry["question_ids"] = merge_unique(entry["question_ids"], qids)
            if not entry["description"] and item.get("description"):
                entry["description"] = str(item.get("description")).strip()
            continue
        local = unique_local(item.get("local_name"), "Prop", index)
        entry = {
            "local_name": local, "label": label, "aliases": aliases,
            "domain": domain, "range": rng,
            "sources": sources, "question_ids": qids,
            "description": str(item.get("description") or "").strip(),
        }
        object_props.append(entry)
        obj_seen[key] = entry
    for index, item in enumerate(rows(raw.get("data_properties")), 1):
        label = str(item.get("label") or "").strip()
        domain = find_class(item.get("domain"))
        if not label or not domain:
            unbound.append({**item, "label": label or str(item.get("local_name") or "未知数据属性")})
            continue
        rng = "xsd:" + normalize_xsd(str(item.get("range") or "string").split(":")[-1])
        aliases = clean_aliases(item, label)
        sources, qids = resolve_term_sources(item, label, "数据属性")
        key = (norm(label), domain, rng)
        if key in data_seen:
            entry = data_seen[key]
            entry["aliases"] = merge_unique(entry["aliases"], aliases)
            entry["sources"] = merge_unique(entry["sources"], sources)
            entry["question_ids"] = merge_unique(entry["question_ids"], qids)
            if not entry["description"] and item.get("description"):
                entry["description"] = str(item.get("description")).strip()
            continue
        local = unique_local(item.get("local_name"), "Data", index)
        entry = {
            "local_name": local, "label": label, "aliases": aliases,
            "domain": domain, "range": rng,
            "sources": sources, "question_ids": qids,
            "description": str(item.get("description") or "").strip(),
        }
        data_props.append(entry)
        data_seen[key] = entry
    return {
        "classes": classes, "object_properties": object_props, "data_properties": data_props,
        "unbound_properties": unbound,
        "merges": list_value(raw.get("merges")),
        "pruned": list_value(raw.get("pruned")),
        "named_mentions": list_value(raw.get("named_mentions")),
        "source_warnings": source_warnings,
    }


