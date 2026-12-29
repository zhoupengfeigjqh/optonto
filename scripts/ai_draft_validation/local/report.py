"""汇总订单排程合成样例的独立检查，不能推断其他业务问题已通过。"""
import json
import subprocess
from pathlib import Path

from defusedxml import ElementTree
from rdflib import Graph, Namespace, OWL, RDF, RDFS
from scan import scan

NS = Namespace("http://www.semanticweb.org/order-scheduling#")
TESTS = ("Order type Class", "SchedTask type Class")


def validate(xml, required=False):
    report = dict.fromkeys(("rdflib", "hermit", "oops", "themis", "CQ7"), "未验证")
    try:
        root = ElementTree.fromstring(xml, forbid_dtd=True)
        if root.tag != f"{{{RDF}}}RDF" or any(e.tag == f"{{{OWL}}}imports" for e in root.iter()):
            raise ValueError("需要独立的 RDF/XML")
        graph = Graph().parse(data=xml, format="xml")
        if not graph or any(graph.triples((None, OWL.imports, None))):
            raise ValueError("空图或外部导入")
    except Exception:
        report["rdflib"] = "输入无效或包含外部依赖"
        return report
    terms = [(NS.Order, OWL.Class), (NS.SchedTask, OWL.Class),
             (NS.drivesScheduling, OWL.ObjectProperty)]
    relation = all((term, RDF.type, kind) in graph for term, kind in terms) and (
        NS.drivesScheduling, RDFS.domain, NS.Order) in graph and (
        NS.drivesScheduling, RDFS.range, NS.SchedTask) in graph
    report["rdflib"] = {"triples": len(graph), "declaredRelation": relation}
    for name, tool, args in [("hermit", "themis", ("--hermit",)), ("oops", "oops", ()),
                             ("themis", "themis", TESTS)]:
        try:
            result = scan(tool, xml, *args)
            if name == "hermit":
                report[name] = result["status"]
                if result["status"] != "ok":
                    return report
                if relation:
                    report["CQ7"] = {"expectedMinimumOne": required,
                                     "entailed": result["requiresTask"],
                                     "matches": result["requiresTask"] == required}
            elif name == "oops":
                data = result["report"]
                report[name] = {"checkers": result["checkers"], "findings": data["numPitfalls"],
                                "rules": {
                                    key: {"count": len(items), "title": items[0]["info"]["title"],
                                          "importance": items[0]["info"]["importance"]}
                                    for key, items in data["pitfalls"].items()}}
            else:
                report[name] = {r["Test"]: r["Results"][0]["Result"] for r in result}
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, IndexError):
            report[name] = "未验证"
    return report


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--required", action="store_true", help="已确认每张订单至少有一个排产任务")
    args = parser.parse_args()
    print(json.dumps(validate(args.file.read_bytes(), args.required), ensure_ascii=False))
