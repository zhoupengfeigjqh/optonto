"""生产调度固定验收集。保留冲突来源，隔离未裁决的公理。"""
import json
from collections import defaultdict
from pathlib import Path
from rdflib import Graph, Literal, OWL, RDF, RDFS, XSD, SKOS
from autonomous_check import compile_rows, annotate, NS
from scan import scan

BASE = Path(__file__).parent / "autonomous"
EXPECTED = {
    (1, "alias", "工单", "", "生产订单"),
    (1, "required", "生产订单", "生成", "排产任务"),
    (2, "subclass", "紧急工单", "", "生产订单"),
    (3, "attribute", "生产订单", "订单编号", "string"),
    (3, "attribute", "生产订单", "计划数量", "integer"),
    (4, "optional", "排产任务", "占用", "设备"),
    (5, "subclass", "机床", "", "设备"),
    (5, "attribute", "设备", "额定功率", "decimal"),
    (6, "required", "排产任务", "分配", "操作员"),
    (7, "forbidden", "排产任务", "分配", "操作员"),
    (8, "optional", "操作员", "操作", "机床"),
}


def read(name):
    return json.loads((BASE / name).read_text("utf8"))["rows"]


def partition(rows):
    aliases = {}
    for q, kind, a, p, b in rows:
        if kind == "alias":
            if aliases.setdefault(a, b) != b:
                raise ValueError("简称指向多个实体")
    groups = defaultdict(list)
    for q, kind, a, p, b in rows:
        if kind in ("required", "optional", "forbidden"):
            groups[aliases.get(a, a), p, aliases.get(b, b)].append((q, kind))
    relations, blocked = [], []
    for (a, p, b), rules in groups.items():
        kinds = {k for _, k in rules}
        if "forbidden" in kinds:
            blocked.append(dict(relation=[a, p, b], questions=sorted(q for q, _ in rules),
                                reason="冲突" if len(kinds) > 1 else "禁止规则待审阅"))
        else:
            relations.append(dict(source=a, relation=p, target=b, required="required" in kinds))
    return relations, blocked


def check(rows):
    if len(rows) != len(EXPECTED) or set(map(tuple, rows)) != EXPECTED:
        raise ValueError("未满足固定验收集")
    relations, blocked = partition(rows)
    g = compile_rows(relations)
    names = {str(g.value(c, RDFS.label)): c for c in g.subjects(RDF.type, OWL.Class)}

    def entity(name):
        if name not in names:
            term = names[name] = NS[f"Extra{len(names)}"]
            g.add((term, RDF.type, OWL.Class))
            g.add((term, RDFS.label, Literal(name, lang="zh")))
        return names[name]

    for i, (_, kind, a, p, b) in enumerate(rows):
        if kind == "alias":
            g.add((SKOS.altLabel, RDF.type, OWL.AnnotationProperty))
            g.add((entity(b), SKOS.altLabel, Literal(a, lang="zh")))
        elif kind == "subclass":
            g.add((entity(a), RDFS.subClassOf, entity(b)))
        elif kind == "attribute":
            prop = NS[f"D{i}"]
            g.add((prop, RDF.type, OWL.DatatypeProperty))
            g.add((prop, RDFS.label, Literal(p, lang="zh")))
            g.add((prop, RDFS.domain, entity(a)))
            g.add((prop, RDFS.range, XSD[b]))
    xml = annotate(g).serialize(format="xml", encoding="utf8")
    parsed = Graph().parse(data=xml, format="xml")

    def term(label):
        return parsed.value(predicate=RDFS.label, object=Literal(label, lang="zh"), any=False)

    if term("分配") or term("工单") or (term("生产订单"), SKOS.altLabel, Literal("工单", lang="zh")) not in parsed:
        raise ValueError("冲突隔离或简称合并失败")
    for _, kind, a, p, b in EXPECTED:
        if kind == "attribute" and (parsed.value(term(p), RDFS.domain) != term(a)
                                    or parsed.value(term(p), RDFS.range) != XSD[b]):
            raise ValueError(p)
        if kind == "subclass" and (term(a), RDFS.subClassOf, term(b)) not in parsed:
            raise ValueError(a)
    queries = [("生产订单","生成","排产任务"), ("紧急工单","生成","排产任务"),
               ("排产任务","占用","设备"), ("操作员","操作","机床")]
    logic = scan("themis", xml, "--hermit", *(str(term(t)) for triple in queries for t in triple))
    if logic.get("minimumOne") != [True, True, False, False]:
        raise ValueError(logic)
    tests = sorted(str(c).split("#")[-1] + " type Class" for c in names.values())
    classes = scan("themis", xml, *tests)
    if len(classes) != 6 or any(r["Results"][0]["Result"] != "Passed" for r in classes):
        raise ValueError(classes)
    issues = scan("oops", xml)["report"]["pitfalls"]
    result = dict(status="待业务确认", blocked=blocked, classes=sorted(names),
                  minimumOne=[[*t, v] for t, v in zip(queries, logic["minimumOne"])],
                  findings={k: len(v) for k, v in issues.items()})
    (BASE / "schedule-review.owl").write_bytes(xml)
    (BASE / "schedule-report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf8")
    return result


if __name__ == "__main__":
    print(check(read("schedule-retry.json")))
