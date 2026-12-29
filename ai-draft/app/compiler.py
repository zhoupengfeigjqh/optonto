"""确定性编译器：结构化 Answer JSON → OWL/RDF 图 → RDF/XML 与 Turtle（图等价）。

模型只产出结构化 JSON；XML/TTL 由本模块生成，绝不解析模型输出 XML 或执行模型代码。
"""
from __future__ import annotations

from rdflib import BNode, Graph, Literal, Namespace, OWL, RDF, RDFS, SKOS, URIRef, XSD
from rdflib.compare import isomorphic

from .rules import DATA_CHARACTERISTICS, OBJECT_CHARACTERISTICS, normalize_xsd

DC = Namespace("http://purl.org/dc/elements/1.1/")
VAEM = Namespace("http://www.linkedmodel.org/schema/vaem#")


def normalize_base_uri(base_uri: str) -> str:
    text = str(base_uri or "").strip()
    if not text:
        raise ValueError("缺少命名空间 Base URI")
    if not text.endswith(("#", "/")):
        text += "#"
    return text


def _iri(base: str, local_name: str) -> URIRef:
    return URIRef(f"{base}{local_name}")


def compile_graph(answer: dict, base_uri: str) -> Graph:
    base = normalize_base_uri(base_uri)
    g = Graph()
    g.bind("", Namespace(base))
    g.bind("owl", OWL)
    g.bind("rdfs", RDFS)
    g.bind("xsd", XSD)
    g.bind("dc", DC)
    g.bind("vaem", VAEM)
    g.bind("skos", SKOS)

    ontology_iri = URIRef(base)
    g.add((ontology_iri, RDF.type, OWL.Ontology))
    g.add((DC.source, RDF.type, OWL.AnnotationProperty))
    g.add((VAEM.rationale, RDF.type, OWL.AnnotationProperty))

    def add_sources(subject, sources):
        for qid in sources or []:
            if qid:
                g.add((subject, DC.source, Literal(f"(competency_question) {qid}")))

    aliases_used = any(cls.get("aliases") for cls in answer.get("classes") or []) or any(
        prop.get("aliases") for pool in ("object_properties", "data_properties")
        for prop in answer.get(pool) or [])
    if aliases_used:
        g.add((SKOS.altLabel, RDF.type, OWL.AnnotationProperty))

    class_iris = {}
    for cls in answer.get("classes") or []:
        iri = _iri(base, cls["local_name"])
        class_iris[cls["local_name"]] = iri
        g.add((iri, RDF.type, OWL.Class))
        g.add((iri, RDFS.label, Literal(cls.get("label", cls["local_name"]), lang="zh")))
        if cls.get("comment"):
            g.add((iri, RDFS.comment, Literal(cls["comment"], lang="zh")))
        for alias in cls.get("aliases") or []:
            g.add((iri, SKOS.altLabel, Literal(alias, lang="zh")))
        add_sources(iri, cls.get("sources"))

    prop_iris = {}
    for prop in answer.get("object_properties") or []:
        iri = _iri(base, prop["local_name"])
        prop_iris[("object", prop["local_name"])] = iri
        g.add((iri, RDF.type, OWL.ObjectProperty))
        g.add((iri, RDFS.label, Literal(prop.get("label", prop["local_name"]), lang="zh")))
        for alias in prop.get("aliases") or []:
            g.add((iri, SKOS.altLabel, Literal(alias, lang="zh")))
        domain = class_iris.get(prop.get("domain"))
        rng = class_iris.get(prop.get("range"))
        if domain and rng:
            g.add((iri, RDFS.domain, domain))
            g.add((iri, RDFS.range, rng))
        if prop.get("rationale"):
            g.add((iri, VAEM.rationale, Literal(prop["rationale"], lang="zh")))
        add_sources(iri, prop.get("sources"))

    for prop in answer.get("data_properties") or []:
        iri = _iri(base, prop["local_name"])
        prop_iris[("data", prop["local_name"])] = iri
        g.add((iri, RDF.type, OWL.DatatypeProperty))
        g.add((iri, RDFS.label, Literal(prop.get("label", prop["local_name"]), lang="zh")))
        for alias in prop.get("aliases") or []:
            g.add((iri, SKOS.altLabel, Literal(alias, lang="zh")))
        domain = class_iris.get(prop.get("domain"))
        if domain:
            g.add((iri, RDFS.domain, domain))
        xsd_name = normalize_xsd(prop.get("range") or "xsd:string")
        g.add((iri, RDFS.range, XSD[xsd_name]))
        if prop.get("rationale"):
            g.add((iri, VAEM.rationale, Literal(prop["rationale"], lang="zh")))
        add_sources(iri, prop.get("sources"))

    for sub in answer.get("subclasses") or []:
        child = class_iris.get(sub.get("sub"))
        parent = class_iris.get(sub.get("sup"))
        if child and parent and child != parent:
            g.add((child, RDFS.subClassOf, parent))

    for rel in answer.get("relations") or []:
        class_iri = class_iris.get(rel.get("subject"))
        prop_iri = prop_iris.get(("object", rel.get("predicate")))
        range_iri = class_iris.get(rel.get("object"))
        if not (class_iri and prop_iri and range_iri):
            continue
        cardinality = rel.get("cardinality", "optional")
        if cardinality == "required":
            node = BNode()
            g.add((class_iri, RDFS.subClassOf, node))
            g.add((node, RDF.type, OWL.Restriction))
            g.add((node, OWL.onProperty, prop_iri))
            g.add((node, OWL.someValuesFrom, range_iri))
        if cardinality == "forbidden" or rel.get("max_cardinality") == 1:
            node = BNode()
            g.add((class_iri, RDFS.subClassOf, node))
            g.add((node, RDF.type, OWL.Restriction))
            g.add((node, OWL.onProperty, prop_iri))
            g.add((node, OWL.maxCardinality, Literal(0 if cardinality == "forbidden" else 1, datatype=XSD.nonNegativeInteger)))

    for row in answer.get("restrictions") or []:
        class_iri = class_iris.get(row.get("subject"))
        if not class_iri:
            continue
        property_kind = row.get("property_kind") or "object_property"
        prop_iri = prop_iris.get(("object" if property_kind == "object_property" else "data",
                                  row.get("predicate")))
        if not prop_iri:
            if ("object", row.get("predicate")) in prop_iris:
                property_kind, prop_iri = "object_property", prop_iris[("object", row.get("predicate"))]
            elif ("data", row.get("predicate")) in prop_iris:
                property_kind, prop_iri = "data_property", prop_iris[("data", row.get("predicate"))]
            else:
                continue
        operator = row.get("operator")
        if operator not in ("some", "only", "min", "max", "exactly"):
            continue
        if property_kind == "object_property":
            target_iri = class_iris.get(row.get("object"))
        else:
            target_iri = XSD[normalize_xsd(row.get("object") or "string")]
        if operator in ("some", "only") and target_iri is None:
            continue
        value = row.get("value")
        if operator in ("min", "max", "exactly"):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                continue
        node = BNode()
        g.add((class_iri, RDFS.subClassOf, node))
        g.add((node, RDF.type, OWL.Restriction))
        g.add((node, OWL.onProperty, prop_iri))
        if operator == "some":
            g.add((node, OWL.someValuesFrom, target_iri))
            continue
        if operator == "only":
            g.add((node, OWL.allValuesFrom, target_iri))
            continue
        literal = Literal(value, datatype=XSD.nonNegativeInteger)
        if target_iri is not None:
            predicate = {"min": OWL.minQualifiedCardinality, "max": OWL.maxQualifiedCardinality,
                         "exactly": OWL.qualifiedCardinality}[operator]
            g.add((node, predicate, literal))
            g.add((node, OWL.onClass if property_kind == "object_property" else OWL.onDataRange, target_iri))
        else:
            predicate = {"min": OWL.minCardinality, "max": OWL.maxCardinality,
                         "exactly": OWL.cardinality}[operator]
            g.add((node, predicate, literal))

    for row in answer.get("disjoints") or []:
        left = class_iris.get(row.get("subject"))
        right = class_iris.get(row.get("object"))
        if left and right and left != right:
            g.add((left, OWL.disjointWith, right))
    for row in answer.get("equivalents") or []:
        left = class_iris.get(row.get("subject"))
        right = class_iris.get(row.get("object"))
        if left and right and left != right:
            g.add((left, OWL.equivalentClass, right))
    for row in answer.get("subproperties") or []:
        sub = prop_iris.get(("object", row.get("subject"))) or prop_iris.get(("data", row.get("subject")))
        sup = prop_iris.get(("object", row.get("object"))) or prop_iris.get(("data", row.get("object")))
        if sub and sup and sub != sup:
            g.add((sub, RDFS.subPropertyOf, sup))
    for row in answer.get("inverses") or []:
        prop = prop_iris.get(("object", row.get("subject")))
        inverse = prop_iris.get(("object", row.get("object")))
        if prop and inverse and prop != inverse:
            g.add((prop, OWL.inverseOf, inverse))
    for row in answer.get("characteristics") or []:
        name = str(row.get("object") or "").strip()
        if name not in OBJECT_CHARACTERISTICS:
            continue
        prop = prop_iris.get(("object", row.get("subject")))
        if prop:
            g.add((prop, RDF.type, OWL[name]))
            continue
        data_prop = prop_iris.get(("data", row.get("subject")))
        if data_prop and name in DATA_CHARACTERISTICS:
            g.add((data_prop, RDF.type, OWL[name]))
    return g


def compile_answer(answer: dict, base_uri: str) -> tuple[str, str]:
    """返回 (RDF/XML, Turtle)，并验证两种格式图等价。"""
    graph = compile_graph(answer, base_uri)
    xml = graph.serialize(format="xml")
    ttl = graph.serialize(format="turtle")
    if not isomorphic(graph, Graph().parse(data=xml, format="xml")):
        raise ValueError("RDF/XML 导出与内部图不一致")
    if not isomorphic(graph, Graph().parse(data=ttl, format="turtle")):
        raise ValueError("Turtle 导出与内部图不一致")
    return xml, ttl


def answer_stats(answer: dict) -> dict:
    relations = answer.get("relations") or []
    required = sum(1 for rel in relations if rel.get("cardinality") == "required")
    bounded = sum(1 for rel in relations if rel.get("max_cardinality") == 1)
    forbidden = sum(1 for rel in relations if rel.get("cardinality") == "forbidden")
    return {
        "class_count": len(answer.get("classes") or []),
        "object_property_count": len(answer.get("object_properties") or []),
        "datatype_property_count": len(answer.get("data_properties") or []),
        "axiom_count": (len(answer.get("subclasses") or []) + len(relations)
                        + len(answer.get("data_properties") or []) + required + forbidden + bounded
                        + len(answer.get("restrictions") or [])
                        + sum(len(answer.get(key) or []) for key in (
                            "disjoints", "equivalents", "subproperties", "inverses", "characteristics"))),
        "required_relations": required,
        "forbidden_relations": forbidden,
    }


def has_effective_content(answer: dict) -> bool:
    return bool(answer.get("classes") or answer.get("object_properties") or answer.get("data_properties"))
