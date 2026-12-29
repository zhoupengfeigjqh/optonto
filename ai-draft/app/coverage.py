"""按原子题、识别术语与最终声明核对业务覆盖，来源引用只作诊断。"""
from __future__ import annotations

import re
import unicodedata

from rdflib import Graph, OWL, RDF, RDFS, SKOS, URIRef

_DC_SOURCE_NS = "http://purl.org/dc/elements/1.1/"
_CQ_CITED_RE = re.compile(r"\(\s*competency_question\s*\)\s*([A-Za-z][\w\-]*)", re.IGNORECASE)


def _norm(value) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"\s+", " ", text).strip()


class _Declared:
    """最终 OWL 图中实际声明的实体与关系索引（只认声明，不认注释来源）。"""

    def __init__(self, graph: Graph):
        self.class_names: set[str] = set()
        self.class_labels: set[str] = set()
        self.props: dict[str, dict] = {}
        self.relations: set[tuple[str, str, str]] = set()
        self.subclasses: set[tuple[str, str]] = set()
        self.cited_questions: set[str] = set()
        for cls in graph.subjects(RDF.type, OWL.Class):
            if not isinstance(cls, URIRef):
                continue
            local = str(cls).split("#")[-1].split("/")[-1]
            self.class_names.add(local)
            for label in graph.objects(cls, RDFS.label):
                self.class_labels.add(_norm(label))
            for alias in graph.objects(cls, SKOS.altLabel):
                self.class_labels.add(_norm(alias))
        for prop_type, kind in ((OWL.ObjectProperty, "object"), (OWL.DatatypeProperty, "data")):
            for prop in graph.subjects(RDF.type, prop_type):
                if not isinstance(prop, URIRef):
                    continue
                local = str(prop).split("#")[-1].split("/")[-1]
                domain = next((str(d).split("#")[-1].split("/")[-1] for d in graph.objects(prop, RDFS.domain)), None)
                rng = next((str(r).split("#")[-1].split("/")[-1] for r in graph.objects(prop, RDFS.range)), None)
                labels = {_norm(v) for v in graph.objects(prop, RDFS.label)}
                self.props[local] = {"local": local, "kind": kind, "domain": domain,
                                     "range": rng, "labels": labels}
                if kind == "object" and domain and rng:
                    self.relations.add((domain, local, rng))
                if kind == "data" and domain:
                    self.relations.add((domain, local, "datatype"))
        for sub, sup in graph.subject_objects(RDFS.subClassOf):
            if isinstance(sub, URIRef) and isinstance(sup, URIRef):
                self.subclasses.add((str(sub).split("#")[-1], str(sup).split("#")[-1]))
        # 零术语来源诊断：dc:source "(competency_question) <CQ id>"
        for _, value in graph.subject_objects(URIRef(_DC_SOURCE_NS + "source")):
            self.cited_questions.update(_CQ_CITED_RE.findall(str(value)))

    def has_class(self, local: str, label: str = "", aliases: list[str] | None = None) -> bool:
        if local and local in self.class_names:
            return True
        for value in [label, *(aliases or [])]:
            if value and _norm(value) in self.class_labels:
                return True
        return False

def _build_mapping(terms: dict) -> dict:
    """识别术语名（归一化）→ 精炼实体映射（label / local_name / aliases / merges）。"""
    mapping: dict[tuple[str, str], dict] = {}
    names_by_kind: dict[str, set[str]] = {}
    for kind, key in (("class", "classes"),
                      ("object_property", "object_properties"),
                      ("data_property", "data_properties")):
        names: set[str] = set()
        for entity in terms.get(key) or []:
            candidates = {_norm(entity.get("local_name")), _norm(entity.get("label"))}
            candidates |= {_norm(alias) for alias in entity.get("aliases") or []}
            for name in candidates - {""}:
                mapping[(kind, name)] = entity
                names.add(name)
        names_by_kind[kind] = names
    for merge in terms.get("merges") or []:
        kept = _norm(merge.get("kept"))
        if not kept:
            continue
        for kind, names in names_by_kind.items():
            if kept not in names:
                continue
            entity = mapping.get((kind, kept))
            if not entity:
                continue
            for merged in merge.get("merged") or []:
                key = _norm(merged)
                if key:
                    mapping[(kind, key)] = entity
    return mapping


def _question_ids_of(item: dict, atom_to_q: dict[str, str], valid_q: set[str]) -> list[str]:
    found = [str(q) for q in (item.get("question_ids") or []) if str(q) in valid_q]
    if found:
        return found
    for src in item.get("sources") or []:
        qid = atom_to_q.get(str(src))
        if qid and qid not in found:
            found.append(qid)
    return found


def evaluate_coverage(xml: str, questions: list[dict], atoms: list[dict], terms: dict,
                      identified: dict | None = None) -> dict:
    """核对逐题业务覆盖；解析失败时所有题目标记为 missing。"""
    questions = list(questions or [])
    try:
        graph = Graph().parse(data=xml, format="xml")
        declared = _Declared(graph)
    except Exception:
        return {
            "covered": 0, "missing": len(questions), "total": len(questions),
            "questions": {
                q["id"]: {"state": "missing", "terms_checked": [], "missing_terms": [],
                          "summary": "最终文件无法解析，未评估覆盖"}
                for q in questions
            },
            "diagnostics": {
                "identified_unrefined": [], "pruned": [], "non_modeling_atoms": [],
                "relations_missing": [], "zero_term_cited": [],
            },
            "parse_error": True,
        }

    terms = terms or {}
    identified = identified or {}
    valid_q = {str(q["id"]) for q in questions}
    atom_to_q = {str(a.get("id")): str(a.get("cq_id")) for a in atoms or []}
    mapping = _build_mapping(terms)

    pools = (
        ("class", "classes"),
        ("object_property", "object_properties"),
        ("data_property", "data_properties"),
    )
    expected_by_q: dict[str, list[tuple[str, dict]]] = {qid: [] for qid in valid_q}
    seen: dict[str, set] = {qid: set() for qid in valid_q}
    for kind, key in pools:
        for entity in terms.get(key) or []:
            for qid in _question_ids_of(entity, atom_to_q, valid_q):
                ident = (kind, entity.get("local_name") or entity.get("label"))
                if ident in seen[qid]:
                    continue
                seen[qid].add(ident)
                expected_by_q[qid].append((kind, entity))

    result_questions = {}
    covered_count = missing_count = 0
    zero_term_cited: list[str] = []

    # ── 诊断（逐题核对遗漏的术语与原子题）────────────────────────────
    identified_terms = identified.get("terms") or []
    pruned = [{"label": str(item.get("label") or ""), "reason": str(item.get("reason") or "")}
              for item in terms.get("pruned") or [] if isinstance(item, dict) and item.get("label")]
    # 精炼已登记裁剪的候选属正常丢弃：既不算丢失，也不降级覆盖状态。
    pruned_names = {_norm(item["label"]) for item in pruned}
    identified_unrefined = []
    for term in identified_terms:
        kind = term.get("kind")
        name = str(term.get("name") or "").strip()
        if not name or kind not in ("class", "object_property", "data_property"):
            continue
        if (kind, _norm(name)) not in mapping and _norm(name) not in pruned_names:
            identified_unrefined.append({"kind": kind, "name": name,
                                         "from": str(term.get("from") or "")})

    identified_from = {str(t.get("from") or "") for t in identified_terms}
    bound_atoms = {str(src) for pool in ("object_properties", "data_properties")
                   for prop in terms.get(pool) or [] for src in (prop.get("sources") or [])}
    non_modeling_atoms = []
    for atom in atoms or []:
        aid = str(atom.get("id") or "")
        if aid and aid not in identified_from and aid not in bound_atoms:
            non_modeling_atoms.append({"id": aid, "text": str(atom.get("text") or "")})

    for question in questions:
        qid = str(question["id"])
        expected = expected_by_q.get(qid) or []
        terms_checked: list[str] = []
        missing_terms: list[str] = []
        q_atom_ids = {str(a.get("id")) for a in atoms or [] if str(a.get("cq_id")) == qid}
        q_unrefined = [t["name"] for t in identified_unrefined if t["from"] in q_atom_ids]
        q_non_modeling = [a for a in non_modeling_atoms if a["id"] in q_atom_ids]
        diag_notes: list[str] = []
        if q_unrefined:
            names = list(dict.fromkeys(q_unrefined))
            diag_notes.append("未映射且未登记裁剪：" + "、".join(names[:5])
                              + (" 等" if len(names) > 5 else ""))
        if q_non_modeling:
            diag_notes.append(f"{len(q_non_modeling)} 个非建模原子")
        if expected:
            for kind, entity in expected:
                label = str(entity.get("label") or entity.get("local_name") or "").strip()
                terms_checked.append(label)
                local = str(entity.get("local_name") or "")
                aliases = entity.get("aliases") or []
                if kind == "class":
                    ok = declared.has_class(local, label, aliases)
                else:
                    domain = entity.get("domain")
                    target = entity.get("range") if kind == "object_property" else "datatype"
                    ok = (declared.props.get(local, {}).get("kind") ==
                          ("object" if kind == "object_property" else "data")
                          and (domain, local, target) in declared.relations)
                if not ok and label not in missing_terms:
                    missing_terms.append(label)
            if missing_terms:
                state = "partial" if len(missing_terms) < len(terms_checked) else "missing"
                summary = ("部分覆盖" if state == "partial" else "未覆盖") + "（缺失：" + "、".join(missing_terms) + "）"
            else:
                state = "covered"
                summary = f"已覆盖（精炼术语 {len(terms_checked)}/{len(terms_checked)}）"
        elif qid in declared.cited_questions:
            state = "missing"
            summary = "未覆盖（仅有 dc:source 来源引用）"
            zero_term_cited.append(qid)
        else:
            state = "missing"
            summary = "未覆盖（无精炼术语且未标注 CQ 来源引用）"
        if q_non_modeling:
            diag_notes.append("缺少子题：" + "、".join(a["text"] for a in q_non_modeling))
        if q_unrefined or q_non_modeling:
            missing_terms.extend(n for n in dict.fromkeys(q_unrefined) if n not in missing_terms)
            if state == "covered":
                state = "partial"
                summary = "部分覆盖"
        if diag_notes:
            summary += "（诊断：" + "；".join(diag_notes) + "）"
        if state == "covered":
            covered_count += 1
        else:
            missing_count += 1
        result_questions[qid] = {
            "state": state, "terms_checked": terms_checked,
            "missing_terms": missing_terms, "summary": summary,
        }

    class_by_local = {str(c.get("local_name")): c for c in terms.get("classes") or []}
    relations_missing = []
    for kind, key in (("object_property", "object_properties"), ("data_property", "data_properties")):
        for prop in terms.get(key) or []:
            domain = str(prop.get("domain") or "")
            local = str(prop.get("local_name") or "")
            subject = str((class_by_local.get(domain) or {}).get("label") or domain)
            label = str(prop.get("label") or local)
            if kind == "object_property":
                rng = str(prop.get("range") or "")
                target = str((class_by_local.get(rng) or {}).get("label") or rng)
                ok = (domain, local, rng) in declared.relations
                text = f"{subject} {label} {target}"
            else:
                ok = (domain, local, "datatype") in declared.relations
                text = f"{subject} {label}"
            if not ok:
                relations_missing.append({"kind": kind, "property": label,
                                          "subject": subject, "text": text})

    return {
        "covered": covered_count, "missing": missing_count, "total": len(questions),
        "questions": result_questions,
        "diagnostics": {
            "identified_unrefined": identified_unrefined,
            "pruned": pruned,
            "non_modeling_atoms": non_modeling_atoms,
            "relations_missing": relations_missing,
            "zero_term_cited": zero_term_cited,
        },
    }


def diagnostic_parts(diagnostics: dict | None) -> list[str]:
    """诊断计数摘要（用于 summary/报告/页面，不参与 pass/fail）。"""
    diagnostics = diagnostics or {}
    parts = []
    if diagnostics.get("identified_unrefined"):
        parts.append(f"{len(diagnostics['identified_unrefined'])} 个识别术语未映射且未登记裁剪")
    if diagnostics.get("pruned"):
        parts.append(f"{len(diagnostics['pruned'])} 项被精炼裁减")
    if diagnostics.get("non_modeling_atoms"):
        parts.append(f"{len(diagnostics['non_modeling_atoms'])} 个非建模原子")
    if diagnostics.get("relations_missing"):
        parts.append(f"{len(diagnostics['relations_missing'])} 条属性关系未成形")
    if diagnostics.get("zero_term_cited"):
        parts.append(f"{len(diagnostics['zero_term_cited'])} 题仅有来源引用，未覆盖")
    return parts


def diagnostic_lines(diagnostics: dict | None) -> list[str]:
    """诊断明细（逐项展开，仅展示）。"""
    diagnostics = diagnostics or {}
    lines = []
    for item in diagnostics.get("identified_unrefined") or []:
        lines.append(f"未映射且未登记裁剪：{item.get('kind')} {item.get('name')}（来源 {item.get('from') or '—'}）")
    for item in diagnostics.get("pruned") or []:
        lines.append(f"被精炼裁减：{item.get('label')}（{item.get('reason') or '未注明原因'}）")
    for item in diagnostics.get("non_modeling_atoms") or []:
        lines.append(f"非建模原子：{item.get('id')} {item.get('text')}")
    for item in diagnostics.get("relations_missing") or []:
        lines.append(f"属性关系未成形：{item.get('text')}")
    for qid in diagnostics.get("zero_term_cited") or []:
        lines.append(f"仅有 dc:source 引用，未覆盖：{qid}")
    return lines
