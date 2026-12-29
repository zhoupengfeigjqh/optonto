"""固定验收集与模型输入分离，逐条核对编译后的关系及最低数量。"""
import json
import sys
from pathlib import Path
from rdflib import BNode, Graph, Literal, Namespace, OWL, RDF, RDFS
from rdflib.compare import isomorphic
from scan import scan

EXPECTED = [
    [("订单", "产生", "排产任务", False)],
    [("订单", "产生", "排产任务", True)],
    [("供应商", "供应", "原材料", False), ("原材料", "存放", "仓库", False)],
]
NS = Namespace("https://example.org/draft#")


def compile_rows(rows):
    graph = Graph()
    graph.add((NS.Draft, RDF.type, OWL.Ontology))
    names = {}

    def declare(label, kind):
        if not isinstance(label, str) or not label.strip():
            raise ValueError("无效术语")
        key = (kind, label)
        if key not in names:
            prefix = "C" if kind == OWL.Class else "R"
            term = names[key] = NS[f"{prefix}{len(names)+1}"]
            graph.add((term, RDF.type, kind))
            graph.add((term, RDFS.label, Literal(label, lang="zh")))
        return names[key]

    for row in rows:
        if set(row) != {"source", "relation", "target", "required"} or type(row["required"]) is not bool:
            raise ValueError("关系字段无效")
        a = declare(row["source"], OWL.Class)
        b = declare(row["target"], OWL.Class)
        p = declare(row["relation"], OWL.ObjectProperty)
        if (p, RDFS.domain, None) in graph:
            raise ValueError("重复关系需人工消歧")
        graph.add((p, RDFS.domain, a))
        graph.add((p, RDFS.range, b))
        if row["required"]:
            restriction = BNode()
            graph.add((a, RDFS.subClassOf, restriction))
            graph.add((restriction, RDF.type, OWL.Restriction))
            graph.add((restriction, OWL.onProperty, p))
            graph.add((restriction, OWL.someValuesFrom, b))
    return graph


def annotate(graph):
    # 只补充由原文术语组成的关系说明，不增加逻辑公理。
    fixed = Graph() + graph
    for p in graph.subjects(RDF.type, OWL.ObjectProperty):
        if (p, RDFS.comment, None) not in graph:
            terms = (graph.value(p, RDFS.domain), p, graph.value(p, RDFS.range))
            text = " → ".join(str(graph.value(t, RDFS.label)) for t in terms)
            fixed.add((p, RDFS.comment, Literal(text, lang="zh")))
    stripped = Graph() + fixed
    for triple in fixed - graph:
        if triple[1] != RDFS.comment:
            raise ValueError("修改了业务公理")
        stripped.remove(triple)
    if not isomorphic(graph, stripped):
        raise ValueError("原稿发生变化")
    return fixed


def match(graph, expected):
    def label(term):
        return str(graph.value(term, RDFS.label, any=False))
    found = {}
    for p in graph.subjects(RDF.type, OWL.ObjectProperty):
        a = graph.value(p, RDFS.domain, any=False)
        b = graph.value(p, RDFS.range, any=False)
        key = label(a), label(p), label(b)
        if key in found or any((t, RDF.type, OWL.Class) not in graph for t in (a, b)):
            raise ValueError("术语歧义或类型不符")
        found[key] = (a, p, b)
    if set(found) != {row[:3] for row in expected}:
        raise ValueError("缺失、额外或方向错误的关系")
    return [found[row[:3]] for row in expected]


def verify(graph, expected):
    xml = graph.serialize(format="xml", encoding="utf8")
    parsed = Graph().parse(data=xml, format="xml")
    triples = match(parsed, expected)
    iris = [str(t) for triple in triples for t in triple]
    logic = scan("themis", xml, "--hermit", *iris)
    if logic.get("status") != "ok" or logic.get("minimumOne") != [row[3] for row in expected]:
        raise ValueError("逻辑或强制条件不符")
    tests = sorted({str(t).split("#")[-1] + " type Class" for a, _, b in triples for t in (a, b)})
    classes = scan("themis", xml, *tests)
    if any(item["Results"][0]["Result"] != "Passed" for item in classes):
        raise ValueError("类声明未通过")
    issues = scan("oops", xml)["report"]["pitfalls"]
    return dict(relations=expected, hermit=logic, themis=tests,
                findings={key: len(items) for key, items in issues.items()})


if __name__ == "__main__":
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "autonomous")
    for i, expected in enumerate(EXPECTED, 1):
        data = json.loads((folder / f"q{i}.json").read_text("utf8"))
        graph = compile_rows(data["rows"])
        result = verify(annotate(graph), expected)
        print(i, result, flush=True)
        (folder / f"report{i}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf8")
