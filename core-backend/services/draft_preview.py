"""从交付文件读取图结构。问题术语只提供来源提示，不参与建图。"""

from functools import lru_cache
from urllib.parse import unquote

from rdflib import Graph, URIRef, BNode
from rdflib.namespace import OWL, RDF, RDFS


def _name(value):
    return unquote(str(value).rsplit("#", 1)[-1].rsplit("/", 1)[-1])


@lru_cache(maxsize=4)
def _structure(text: str, fmt: str = "turtle"):
    g = Graph().parse(data=text, format=fmt)

    def named(values):
        return sorted({v for v in values if isinstance(v, URIRef)}, key=str)

    def label(v):
        labels = sorted(
            g.objects(v, RDFS.label),
            key=lambda x: (
                not str(getattr(x, "language", "")).startswith("zh"),
                str(x),
            ),
        )
        return str(labels[0]) if labels else _name(v)

    classes = set(named(g.subjects(RDF.type, OWL.Class)))
    edges, unplaced, unbound, attributes, restrictions = [], [], [], {}, {}
    objects = named(g.subjects(RDF.type, OWL.ObjectProperty))
    data = named(g.subjects(RDF.type, OWL.DatatypeProperty))

    def edge(a, p, b):
        edges.append(
            dict(
                id=json_key(a, p, b),
                source=str(a),
                target=str(b),
                predicate=_name(p),
                label="继承自" if p == RDFS.subClassOf else label(p),
            )
        )

    def json_key(*values):
        return "|".join(map(str, values))

    for p in objects + data:
        domains = named(g.objects(p, RDFS.domain))
        ranges = named(g.objects(p, RDFS.range))
        classes.update(domains)
        if p in data:
            row = dict(
                local_name=_name(p), label=label(p), range="、".join(map(_name, ranges))
            )
            if not domains:
                unbound.append(row)
            for a in domains:
                attributes.setdefault(a, []).append(row)
        else:
            classes.update(ranges)
            if not domains or not ranges:
                unplaced.append(
                    dict(
                        id=str(p),
                        predicate=_name(p),
                        label=label(p),
                        domain="、".join(map(label, domains)),
                        range="、".join(map(label, ranges)),
                        questionIds=[],
                    )
                )
            for a in domains:
                for b in ranges:
                    edge(a, p, b)
    for a, b in g.subject_objects(RDFS.subClassOf):
        if not isinstance(a, URIRef):
            continue
        classes.add(a)
        if isinstance(b, URIRef):
            classes.add(b)
            edge(a, RDFS.subClassOf, b)
        elif prop := g.value(b, OWL.onProperty):
            for pred, value in g.predicate_objects(b):
                if pred not in (RDF.type, OWL.onProperty) and not isinstance(
                    value, BNode
                ):
                    restrictions.setdefault(a, []).append(
                        f"{label(prop)} · {_name(pred)} = {_name(value)}"
                    )
    nodes = [
        dict(
            id=str(v),
            label=label(v),
            dataProperties=attributes.get(v, []),
            constraints=sorted(restrictions.get(v, [])),
        )
        for v in sorted(classes, key=str)
    ]
    return dict(
        nodes=nodes,
        edges=sorted(edges, key=lambda x: x["id"]),
        unplaced=unplaced,
        unboundData=unbound,
        objectCount=len(objects),
        dataCount=len(data),
    )


def structure(text: str, fmt: str = "turtle") -> dict:
    """公开图结构解析（供草稿参考提取复用，避免跨模块引用私有符号）。"""
    return _structure(text, fmt)


def preview(text, questions):
    graph = _structure(text)
    sources = {}
    for q in questions:
        terms = q.get("terms") or {}
        for kind in ("classes", "object_properties"):
            for term in terms.get(kind) or []:
                key = (kind, term.get("local_name"))
                sources.setdefault(key, set()).add(q["id"])
    return {
        **graph,
        "nodes": [
            dict(n, sources=sorted(sources.get(("classes", _name(n["id"])), ())))
            for n in graph["nodes"]
        ],
        "edges": [
            dict(
                e,
                questionIds=sorted(
                    sources.get(("object_properties", e["predicate"]), ())
                ),
            )
            for e in graph["edges"]
        ],
    }
