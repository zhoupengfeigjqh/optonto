"""本地检查适配器单元测试：规则白名单、语法/TBox 闸门、HermiT 与 Themis 判定映射。

全部使用假执行结果与进程内检查，不依赖 Docker、网络或模型。
"""
import json

import pytest
from rdflib import BNode, Literal, OWL, RDF, RDFS, URIRef, XSD

import contract
from app import compiler, config, tools


class FakeResult:
    def __init__(self, returncode=0, stdout=b"", stderr=b""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _answer():
    return {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "comment": "", "sources": ["CQ1"]},
            {"local_name": "ScheduleTask", "label": "排产任务", "aliases": [], "comment": "",
             "sources": ["CQ1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "domain": "Order", "range": "ScheduleTask",
             "rationale": "", "sources": ["CQ1"]},
        ],
        "data_properties": [], "subclasses": [], "relations": [],
    }


BASE = "https://example.org/optonto/demo#"


def _graphs(answer=None):
    graph = compiler.compile_graph(answer or _answer(), BASE)
    return graph, graph.serialize(format="xml"), graph.serialize(format="turtle")


# ─── OOPS! 白名单与结构化结果 ────────────────────────────────────────────────


def test_validate_oops_rules_whitelist():
    assert tools.validate_oops_rules([2, 2, 3]) == [2, 3]
    assert len(contract.OOPS_ALLOWED) == 29
    for bad in ([], None, [1], [37], [39], [40], [41], [999], [True], ["1"], [2, 37]):
        with pytest.raises(ValueError):
            tools.validate_oops_rules(bad)


def test_oops_scan_rejects_unavailable_and_maps_findings(monkeypatch):
    called = []
    monkeypatch.setattr(tools, "_run_oops", lambda xml, rules: called.append((xml, rules)))
    rejected = tools.oops_scan("<rdf:RDF/>", [37])
    assert rejected["kind"] == "error" and rejected["code"] == "rule_rejected"
    assert called == []

    def boom(xml, rules):
        raise RuntimeError("容器不可用")

    monkeypatch.setattr(tools, "_run_oops", boom)
    unavailable = tools.oops_scan("<rdf:RDF/>", [12])
    assert unavailable["kind"] == "error" and unavailable["code"] == "tool_unavailable"

    monkeypatch.setattr(tools, "_run_oops", lambda xml, rules: {
        "checkers": [2], "exceptions": [], "pitfalls": {}, "numPitfalls": 0})
    mismatch = tools.oops_scan("<rdf:RDF/>", [2, 3])
    assert mismatch["kind"] == "error" and mismatch["code"] == "tool_error"

    monkeypatch.setattr(tools, "_run_oops", lambda xml, rules: {
        "checkers": list(rules), "exceptions": [],
        "pitfalls": {"12": [{"info": {"title": "过宽定义", "importance": "Minor"},
                             "resources": [{"uri": "https://example.org/x#Order"}]}]},
        "numPitfalls": 1,
    })
    found = tools.oops_scan("<rdf:RDF/>", [12])
    assert found["kind"] == "pass" and found["code"] == "oops_findings"
    assert found["data"]["findings"] == [{
        "rule": "12", "code": "P12", "title": "过宽定义", "importance": "Minor",
        "accomp": "", "resources": ["Order"]}]
    assert "- P12 [Minor] 过宽定义：Order" in found["detail"] and "PP" not in found["detail"]

    monkeypatch.setattr(tools, "_run_oops", lambda xml, rules: {
        "checkers": list(rules), "exceptions": [], "pitfalls": {}, "numPitfalls": 0})
    clean = tools.oops_scan("<rdf:RDF/>", [12])
    assert clean["kind"] == "pass" and clean["code"] == "passed"
    default = tools.oops_scan("<rdf:RDF/>")
    assert default["kind"] == "pass" and len(default["data"]["rules"]) == 29


# ─── 语法与 TBox 闸门 ───────────────────────────────────────────────────────


def test_syntax_check_and_tbox_guard_pass_and_equivalent():
    _, xml, ttl = _graphs()
    ok = tools.syntax_check(xml, ttl)
    assert ok["kind"] == "pass" and ok["data"]["triples"] > 0
    guard = tools.tbox_guard(xml, ttl)
    assert guard["kind"] == "pass"
    assert guard["data"]["classes"] == 2 and guard["data"]["object_properties"] == 1

    assert tools.syntax_check("<rdf:RDF><broken>", ttl)["code"] == "syntax_error"
    assert tools.tbox_guard("<rdf:RDF><broken>", ttl)["code"] == "syntax_error"
    other = _answer()
    other["classes"].append({"local_name": "Extra", "label": "额外", "aliases": [], "comment": "",
                             "sources": ["CQ1"]})
    _, _, other_ttl = _graphs(other)
    assert tools.syntax_check(xml, other_ttl)["code"] == "graph_not_equivalent"
    assert tools.tbox_guard(xml, other_ttl)["code"] == "graph_not_equivalent"
    assert tools.tbox_guard(xml, "<bad turtle")["code"] == "syntax_error"


def test_syntax_and_tbox_reject_imports_and_individuals():
    graph, _, _ = _graphs()
    graph.add((URIRef(f"{BASE}Order"), OWL.imports, URIRef("https://example.org/external")))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    assert tools.syntax_check(xml, ttl)["code"] == "import_forbidden"
    assert tools.tbox_guard(xml, ttl)["code"] == "import_forbidden"

    graph, _, _ = _graphs()
    graph.add((URIRef(f"{BASE}order_1"), RDF.type, OWL.NamedIndividual))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    assert tools.syntax_check(xml, ttl)["kind"] == "pass"
    guard = tools.tbox_guard(xml, ttl)
    assert guard["kind"] == "fail" and guard["code"] == "individual_forbidden"

    graph, _, _ = _graphs()
    graph.add((URIRef(f"{BASE}Order"), OWL.sameAs, URIRef(f"{BASE}ScheduleTask")))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    assert tools.tbox_guard(xml, ttl)["code"] == "individual_forbidden"


def test_tbox_guard_rejects_invalid_axioms_and_dangling_refs():
    graph, _, _ = _graphs()
    dangling = URIRef(f"{BASE}dangling")
    graph.add((dangling, RDF.type, OWL.ObjectProperty))
    graph.add((dangling, RDFS.label, Literal("悬空属性")))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    guard = tools.tbox_guard(xml, ttl)
    assert guard["kind"] == "fail" and guard["code"] == "undeclared_entity"
    assert any("domain/range" in item["message"] for item in guard["data"]["problems"])

    graph, _, _ = _graphs()
    node = BNode()
    graph.add((URIRef(f"{BASE}Order"), RDFS.subClassOf, node))
    graph.add((node, RDF.type, OWL.Restriction))
    graph.add((node, OWL.onProperty, URIRef(f"{BASE}produces")))
    graph.add((node, OWL.maxCardinality, Literal(2, datatype=XSD.nonNegativeInteger)))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    guard = tools.tbox_guard(xml, ttl)
    assert guard["kind"] == "pass"

    graph, _, _ = _graphs()
    node = BNode()
    graph.add((URIRef(f"{BASE}Order"), RDFS.subClassOf, node))
    graph.add((node, RDF.type, OWL.Restriction))
    graph.add((node, OWL.onProperty, URIRef(f"{BASE}produces")))
    graph.add((node, OWL.maxCardinality, Literal(-1, datatype=XSD.nonNegativeInteger)))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    guard = tools.tbox_guard(xml, ttl)
    assert guard["kind"] == "fail" and guard["code"] == "axiom_not_allowed"
    assert any("非负整数" in item["message"] for item in guard["data"]["problems"])

    graph, _, _ = _graphs()
    node = BNode()
    graph.add((URIRef(f"{BASE}Order"), RDFS.subClassOf, node))
    graph.add((node, RDF.type, OWL.Restriction))
    graph.add((node, OWL.onProperty, URIRef(f"{BASE}produces")))
    graph.add((node, OWL.minQualifiedCardinality, Literal(1, datatype=XSD.nonNegativeInteger)))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    guard = tools.tbox_guard(xml, ttl)
    assert guard["kind"] == "fail" and guard["code"] == "axiom_not_allowed"
    assert any("缺少 owl:onClass" in item["message"] for item in guard["data"]["problems"])

    graph, _, _ = _graphs()
    node = BNode()
    graph.add((URIRef(f"{BASE}Order"), RDFS.subClassOf, node))
    graph.add((node, RDF.type, OWL.Restriction))
    graph.add((node, OWL.onProperty, URIRef(f"{BASE}produces")))
    graph.add((node, OWL.allValuesFrom, XSD.string))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    guard = tools.tbox_guard(xml, ttl)
    assert guard["kind"] == "fail" and guard["code"] == "undeclared_entity"

    graph, _, _ = _graphs()
    graph.add((URIRef(f"{BASE}Order"), URIRef("http://www.w3.org/2002/07/owl#equivalentClass"),
               URIRef(f"{BASE}ScheduleTask")))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    guard = tools.tbox_guard(xml, ttl)
    assert guard["kind"] == "pass"

    graph, _, _ = _graphs()
    graph.add((URIRef(f"{BASE}Order"), OWL.disjointWith, URIRef(f"{BASE}Ghost")))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    guard = tools.tbox_guard(xml, ttl)
    assert guard["kind"] == "fail" and guard["code"] == "undeclared_entity"
    assert any("未声明类" in item["message"] for item in guard["data"]["problems"])

    graph, _, _ = _graphs()
    graph.add((URIRef(f"{BASE}Order"), RDFS.subPropertyOf, URIRef(f"{BASE}produces")))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    guard = tools.tbox_guard(xml, ttl)
    assert guard["kind"] == "fail" and guard["code"] == "undeclared_entity"

    graph, _, _ = _graphs()
    graph.add((URIRef(f"{BASE}Order"), OWL.inverseOf, URIRef(f"{BASE}produces")))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    assert tools.tbox_guard(xml, ttl)["code"] == "undeclared_entity"

    graph, _, _ = _graphs()
    graph.add((URIRef(f"{BASE}produces"), RDF.type, OWL.TransitiveProperty))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    assert tools.tbox_guard(xml, ttl)["kind"] == "pass"

    graph, _, _ = _graphs()
    graph.add((URIRef(f"{BASE}Ghost"), RDF.type, OWL.TransitiveProperty))
    xml, ttl = graph.serialize(format="xml"), graph.serialize(format="turtle")
    guard = tools.tbox_guard(xml, ttl)
    assert guard["kind"] == "fail" and guard["code"] == "undeclared_entity"


# ─── HermiT 一致性判定 ───────────────────────────────────────────────────────


def _stub_expectations():
    return [
        {"subject": f"{BASE}Order", "property": f"{BASE}produces", "object": f"{BASE}ScheduleTask",
         "expected": True},
        {"subject": f"{BASE}Order", "property": f"{BASE}produces", "object": f"{BASE}Other",
         "expected": False},
    ]


def test_hermit_consistency_status_mapping(monkeypatch):
    monkeypatch.setattr(tools, "run_offline",
                        lambda image, xml, args, timeout=None: (_ for _ in ()).throw(
                            RuntimeError("no docker")))
    assert tools.hermit_consistency("<rdf/>")["code"] == "tool_unavailable"

    monkeypatch.setattr(tools, "run_offline", lambda image, xml, args, timeout=None: FakeResult(
        1, b"", b"External connection blocked"))
    assert tools.hermit_consistency("<rdf/>")["code"] == "offline_blocked"

    monkeypatch.setattr(tools, "run_offline",
                        lambda image, xml, args, timeout=None: FakeResult(1, b"", b"crash"))
    assert tools.hermit_consistency("<rdf/>")["code"] == "tool_unavailable"

    datatype_stderr = (
        'Exception in thread "main" org.semanticweb.HermiT.datatypes.UnsupportedDatatypeException: '
        "HermiT supports all and only the datatypes of the OWL 2 datatype map. "
        "The datatype 'http://www.w3.org/2001/XMLSchema#date' is not part of the OWL 2 datatype map"
    ).encode("utf-8")
    monkeypatch.setattr(tools, "run_offline",
                        lambda image, xml, args, timeout=None: FakeResult(1, b"", datatype_stderr))
    profile = tools.hermit_consistency("<rdf/>")
    assert profile["kind"] == "fail" and profile["code"] == "dl_profile_violation"
    assert "OWL 2 不支持的数据类型" in profile["summary"]
    assert "XMLSchema#date" in profile["detail"]
    assert profile["data"]["datatypes"] == ["http://www.w3.org/2001/XMLSchema#date"]

    monkeypatch.setattr(tools, "run_offline",
                        lambda image, xml, args, timeout=None: FakeResult(0, b"not json", b""))
    assert tools.hermit_consistency("<rdf/>")["code"] == "tool_unavailable"

    for status, expected_code in (("profile", "dl_profile_violation"), ("inconsistent", "inconsistent"),
                                  ("unsatisfiable", "unsatisfiable"),
                                  ("individual", "individual_forbidden")):
        body = json.dumps({"status": status}).encode("utf-8")
        monkeypatch.setattr(tools, "run_offline",
                            lambda image, xml, args, timeout=None, _b=body: FakeResult(0, _b, b""))
        result = tools.hermit_consistency("<rdf/>")
        assert result["kind"] == "fail" and result["code"] == expected_code

    monkeypatch.setattr(tools, "run_offline",
                        lambda image, xml, args, timeout=None: FakeResult(0, b'{"status": "weird"}', b""))
    assert tools.hermit_consistency("<rdf/>")["code"] == "tool_unavailable"


def test_hermit_consistency_expectations(monkeypatch):
    expectations = _stub_expectations()

    def run_with(flags):
        body = json.dumps({"status": "ok", "minimumOne": flags}).encode("utf-8")
        monkeypatch.setattr(tools, "run_offline",
                            lambda image, xml, args, timeout=None: FakeResult(0, body, b""))

    run_with([True, False])
    ok = tools.hermit_consistency("<rdf/>", expectations)
    assert ok["kind"] == "pass"
    captured = []
    monkeypatch.setattr(tools, "run_offline", lambda image, xml, args, timeout=None: (
        captured.append(args), FakeResult(0, b'{"status":"ok","minimumOne":[false,false]}', b""))[1])
    mismatch = tools.hermit_consistency("<rdf/>", expectations)
    assert mismatch["kind"] == "fail" and mismatch["code"] == "entailment_mismatch"
    assert mismatch["data"]["mismatch"] == 1
    assert captured[0][:1] == ["--hermit"] and len(captured[0]) == 7
    run_with([True])
    missing = tools.hermit_consistency("<rdf/>", expectations)
    assert missing["kind"] == "error" and missing["code"] == "tool_unavailable"


# ─── Themis 本地引擎判定 ─────────────────────────────────────────────────────


def _themis_stub(verdicts):
    def fake(image, xml, args, timeout=None):
        rows = [{"Test": item, "Results": [{"Result": verdicts[item]}]} for item in args]
        return FakeResult(0, json.dumps(rows, ensure_ascii=False).encode("utf-8"), b"")
    return fake


def test_themis_test_disabled_and_unsupported(monkeypatch):
    monkeypatch.setattr(config, "THEMIS_ENABLED", False)
    disabled = tools.themis_test("<rdf/>", [{"expression": "Order type Class"}])
    assert disabled["kind"] == "skipped" and disabled["code"] == "skipped_disabled"
    monkeypatch.setattr(config, "THEMIS_ENABLED", True)
    unsupported = tools.themis_test("<rdf/>", [
        {"test_id": "t-1", "question_id": "CQ1", "expression": "Order produces"}])
    assert unsupported["kind"] == "skipped" and unsupported["code"] == "skipped_no_valid_tests"
    row = unsupported["data"]["results"][0]
    assert row["outcome"] == "unsupported" and row["executed"] is False
    assert unsupported["data"]["effective"] == 0


def test_themis_test_pass_and_verdict_mapping(monkeypatch):
    tests = [
        {"test_id": "t-1", "question_id": "CQ1", "expression": "Order type Class"},
        {"test_id": "t-2", "question_id": "CQ1",
         "expression": "Order subClassOf produces min 1 ScheduleTask"},
    ]
    verdicts = {"Order type Class": "Passed",
                "Order subClassOf produces min 1 ScheduleTask": "Passed"}
    monkeypatch.setattr(tools, "run_offline", _themis_stub(verdicts))
    ok = tools.themis_test("<rdf/>", tests)
    assert ok["kind"] == "pass" and ok["data"]["passed"] == 2
    assert ok["data"]["effective"] == 2

    failed_verdicts = {"Order type Class": "Passed",
                       "Order subClassOf produces min 1 ScheduleTask": "Absent"}
    monkeypatch.setattr(tools, "run_offline", _themis_stub(failed_verdicts))
    failed = tools.themis_test("<rdf/>", tests)
    assert failed["kind"] == "fail" and failed["code"] == "themis_failed"
    outcomes = {row["expression"]: row["outcome"] for row in failed["data"]["results"]}
    assert outcomes["Order subClassOf produces min 1 ScheduleTask"] == "failed"
    assert "Absent" in failed["data"]["results"][1]["reason"]

    monkeypatch.setattr(tools, "run_offline", _themis_stub({"Order type Class": "Conflict"}))
    conflict = tools.themis_test("<rdf/>", [tests[0]])
    assert conflict["kind"] == "fail"
    assert conflict["data"]["results"][0]["outcome"] == "failed"

    undefined_verdicts = {"Order type Class": "Undefined"}
    monkeypatch.setattr(tools, "run_offline", _themis_stub(undefined_verdicts))
    undefined = tools.themis_test("<rdf/>", [tests[0]])
    assert undefined["kind"] == "fail"
    assert undefined["data"]["results"][0]["outcome"] == "failed"
    assert "Undefined" in undefined["data"]["results"][0]["reason"]


def test_themis_test_batch_failure_isolated_per_expression(monkeypatch):
    tests = [
        {"test_id": "t-1", "question_id": "CQ1", "expression": "Order type Class"},
        {"test_id": "t-2", "question_id": "CQ1", "expression": "produces domain Order"},
        {"test_id": "t-3", "question_id": "CQ1", "expression": "Task type Class"},
    ]

    def fake(image, xml, args, timeout=None):
        if len(args) > 1:
            raise RuntimeError("批量执行失败")
        if args[0] == "Order type Class":
            return FakeResult(0, json.dumps([{"Test": args[0], "Results": [{"Result": "Passed"}]}]).encode())
        if args[0] == "produces domain Order":
            return FakeResult(0, json.dumps([{"Test": args[0], "Results": [{"Result": "Conflict"}]}]).encode())
        return FakeResult(1, b"", b"boom")

    monkeypatch.setattr(tools, "run_offline", fake)
    result = tools.themis_test("<rdf/>", tests)
    outcomes = [row["outcome"] for row in result["data"]["results"]]
    assert outcomes == ["passed", "failed", "error"]
    assert result["kind"] == "fail" and result["data"]["effective"] == 2

    only_error = tools.themis_test("<rdf/>", [tests[2], tests[1]])
    assert only_error["kind"] == "fail"

    def error_only(image, xml, args, timeout=None):
        if len(args) > 1:
            return FakeResult(1, b"", b"batch down")
        return FakeResult(1, b"", b"single down")

    monkeypatch.setattr(tools, "run_offline", error_only)
    errored = tools.themis_test("<rdf/>", [tests[0]])
    assert errored["kind"] == "error" and errored["code"] == "tool_unavailable"
    assert errored["data"]["results"][0]["outcome"] == "error"


def test_themis_test_unsupported_mixed_with_passed(monkeypatch):
    verdicts = {"Order type Class": "Passed"}
    monkeypatch.setattr(tools, "run_offline", _themis_stub(verdicts))
    tests = [
        {"test_id": "t-1", "question_id": "CQ1", "expression": "Order type Class"},
        {"test_id": "t-2", "question_id": "CQ1", "expression": "Order some Task"},
    ]
    mixed = tools.themis_test("<rdf/>", tests)
    assert mixed["kind"] == "pass" and mixed["code"] == "passed"
    assert "语法不支持已跳过" in mixed["summary"]
    outcomes = {row["expression"]: row["outcome"] for row in mixed["data"]["results"]}
    assert outcomes == {"Order type Class": "passed", "Order some Task": "unsupported"}
    assert mixed["data"]["passed"] == 1 and mixed["data"]["total"] == 2


def test_themis_shared_expression_and_offline_failure(monkeypatch):
    calls = []
    tests = [dict(question_id=q, test_id=q, expression="Order type Class") for q in ("Q1", "Q2")]

    def run(image, xml, args):
        calls.append(args)
        return _themis_stub({"Order type Class": "Passed"})(image, xml, args)

    monkeypatch.setattr(config, "THEMIS_ENABLED", True)
    monkeypatch.setattr(tools, "run_offline", run)
    results = tools.themis_test("", tests)["data"]["results"]
    assert calls == [["Order type Class"]]
    assert [r["question_id"] for r in results] == ["Q1", "Q2"]

    def unavailable(image, xml, args):
        calls.append(args)
        raise FileNotFoundError("docker")

    monkeypatch.setattr(tools, "run_offline", unavailable)
    tests[1]["expression"] = "Task type Class"
    failed = tools.themis_test("", tests)
    assert len(calls) == 2
    assert failed["kind"] == "error" and failed["data"]["effective"] == 0


def test_hermit_timeout_forwarded_to_run_offline(monkeypatch):
    seen = {}

    class Result:
        returncode = 0
        stdout = b'{"status": "ok", "minimumOne": []}'
        stderr = b""

    def run_offline(image, xml, args, timeout=None):
        seen["timeout"] = timeout
        seen["args"] = args
        return Result()

    monkeypatch.setattr(config, "THEMIS_ENABLED", True)
    monkeypatch.setattr(tools, "run_offline", run_offline)
    result = tools.hermit_consistency("<rdf/>", timeout=7.5)
    assert result["kind"] == "pass" and seen["timeout"] == 7.5 and seen["args"] == ["--hermit"]
    tools.hermit_consistency("<rdf/>")
    assert seen["timeout"] is None

