"""确定性规则与交付判定单元测试（不调用模型、不依赖网络/容器）。"""
from rdflib import OWL, RDF, RDFS, SKOS, Graph, Literal, URIRef, XSD

import contract
from app import axioms, answer as answer_mod, coverage, compiler, rules


def _question(text, qid="CQ1"):
    return [{"id": qid, "original_id": qid, "line": 1, "text": text,
             "fingerprint": contract.question_fingerprint(text)}]


def _atoms(qid="CQ1", text="订单可以产生哪些排产任务？", **extra):
    atom = {"id": f"{qid}_a", "cq_id": qid, "text": text, "claRO": "T2",
            "question_type": "domain"}
    return [{**atom, **extra}]


def _terms():
    return {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "sources": ["CQ1_a"],
             "question_ids": ["CQ1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "sources": ["CQ1_a"],
             "question_ids": ["CQ1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "domain": "Order", "range": "SchedTask",
             "sources": ["CQ1_a"], "question_ids": ["CQ1"], "description": "订单产生任务"},
        ],
        "data_properties": [], "merges": [], "pruned": [], "named_mentions": [],
    }


def test_contract_delivery_matrix():
    pass_checks = [
        {"tool": "syntax_check", "kind": "pass"}, {"tool": "tbox_guard", "kind": "pass"},
        {"tool": "cq_coverage", "kind": "pass"}, {"tool": "oops_scan", "kind": "pass"},
        {"tool": "hermit_consistency", "kind": "pass"}, {"tool": "themis_test", "kind": "pass"},
    ]
    question = {
        "id": "CQ1", "statuses": {"pending_confirmation": False}, "rules": [],
        "coverage": {"state": "covered"},
        "effective_tests": {"count": 1, "state": "passed"},
    }
    result = contract.determine_delivery(checks=pass_checks, questions=[question])
    assert result["delivery_status"] == "passed_auto" and result["downloadable"] is True
    assert contract.allowed_file_names("passed_auto") == ["draft.owl", "draft.ttl"]
    # 空图 / 需要澄清
    empty = contract.determine_delivery(checks=pass_checks, questions=[], has_effective_ontology=False)
    assert empty["delivery_status"] == "needs_clarification" and not empty["downloadable"]
    assert contract.allowed_file_names("needs_clarification") == []
    # 必要检查失败或缺失 → 未生成合规文件
    broken = [c for c in pass_checks if c["tool"] != "tbox_guard"] + [{"tool": "tbox_guard", "kind": "fail"}]
    result = contract.determine_delivery(checks=broken, questions=[question])
    assert result["delivery_status"] == "not_compliant" and not result["downloadable"]
    missing_tool = [c for c in pass_checks if c["tool"] != "syntax_check"]
    assert contract.determine_delivery(checks=missing_tool, questions=[question])["delivery_status"] == "not_compliant"
    # 存在待确认项 → 已生成，有待确认项
    pending_q = {**question, "statuses": {"pending_confirmation": True},
                 "rules": [{"status": "pending"}]}
    result = contract.determine_delivery(checks=pass_checks, questions=[pending_q])
    assert result["delivery_status"] == "pending_review"
    assert "pending_confirmation" in result["flags"]
    # 部分覆盖 / 测试失败分别标记
    partial_q = {**question, "coverage": {"state": "partial"}}
    assert contract.determine_delivery(checks=pass_checks, questions=[partial_q])["delivery_status"] == "pending_review"
    failed_q = {**question, "effective_tests": {"count": 1, "state": "failed"}}
    assert contract.determine_delivery(checks=pass_checks, questions=[failed_q])["delivery_status"] == "pending_review"
    # 可选工具不可用 / 跳过 / 无有效测试 → 部分检查未执行（不能虚假全通过）
    for tool in ("oops_scan", "themis_test"):
        partial = [c for c in pass_checks if c["tool"] != tool] + [{"tool": tool, "kind": "error"}]
        assert contract.determine_delivery(checks=partial, questions=[question])["delivery_status"] == "partial_checks"
    no_test_q = {**question, "effective_tests": {"count": 0, "state": "unverified"}}
    assert contract.determine_delivery(checks=pass_checks, questions=[no_test_q])["delivery_status"] == "partial_checks"
    assert contract.determine_delivery(checks=pass_checks, questions=[question, no_test_q])["delivery_status"] == "partial_checks"
    # 多种问题同时展示：待确认优先于部分未执行，但 flags 同时列出
    both = contract.determine_delivery(
        checks=[c if c["tool"] != "oops_scan" else {"tool": "oops_scan", "kind": "error"} for c in pass_checks],
        questions=[pending_q])
    assert both["delivery_status"] == "pending_review"
    assert "pending_confirmation" in both["flags"] and "not_executed:oops_scan" in both["flags"]


def test_themis_supported_syntax_and_markers():
    assert contract.themis_syntax_supported("Order subClassOf SchedTask")
    assert contract.themis_syntax_supported("Order SubClassOf SchedTask")
    assert contract.themis_syntax_supported("Order subClassOf produces min 1 SchedTask")
    assert contract.themis_syntax_supported("Order subClassOf produces some SchedTask")
    assert contract.themis_syntax_supported("Order subClassOf produces max 2 SchedTask")
    assert contract.themis_syntax_supported("Order subClassOf produces exactly 1 SchedTask")
    assert contract.themis_syntax_supported("Order produces SchedTask")
    assert contract.themis_syntax_supported("produces type Property")
    assert contract.themis_syntax_supported("Order orderNo integer")
    assert contract.themis_syntax_supported("Order SubClassOf produces only SchedTask or Device")
    assert contract.themis_syntax_supported("Order SubClassOf SchedTask and Device")
    assert contract.themis_syntax_supported("produces characteristic symmetricProperty")
    assert not contract.themis_syntax_supported("Order some Task")
    assert not contract.themis_syntax_supported("Order produces")
    assert not contract.themis_syntax_supported("Order subClassOf produces min x Task")
    assert not contract.themis_syntax_supported("Order subClassOf produces min -1 Task")
    assert not contract.themis_syntax_supported("")
    assert contract.OOPS_ALLOWED == sorted(set(contract.OOPS_ALLOWED))
    assert len(contract.OOPS_ALLOWED) == 29
    for forbidden in (37, 39, 40, 41):
        assert forbidden not in contract.OOPS_ALLOWED and forbidden in contract.OOPS_FORBIDDEN
    custom = contract.effective_options("custom", {"tests": False})
    assert custom["tests"] is False and custom["atomic"] is True
    assert "axioms" not in contract.OPTION_KEYS
    assert "axioms" not in contract.effective_options("custom", {"axioms": False})
    assert contract.effective_options("fast")["tests"] is False
    assert contract.effective_options("custom", {"bad": False}) == contract.effective_options("standard")


def test_parse_json_and_aux_context(monkeypatch):
    from app import config, llm
    assert llm.parse_json_content('```json\n{"a": 1}\n```') == {"a": 1}
    assert llm.parse_json_content('前缀 {"a": [1, 2]} 后缀') == {"a": [1, 2]}
    try:
        llm.parse_json_content("not json")
        assert False
    except llm.ModelError as error:
        assert error.code == "invalid_json"
    text = contract.build_aux_context({"glossary": "术语", "doc": "文档"}, limit=5)
    assert text == "【术语表】\n术语\n\n【领域文档】\n文档"[:5] + "\n…（辅助资料超出本次调用预算，已截断）"
    assert config.AUX_PREVIEW_CHARS >= 1


def test_terms_normalization_and_binding():
    raw = {"classes": [
        {"local_name": "订单", "label": "订单", "aliases": ["采购单"], "sources": ["CQ1_a"]},
        {"local_name": "排产任务", "label": "排产任务", "sources": ["CQ1_a"]},
    ], "object_properties": [
        {"local_name": "产生", "label": "产生排产任务", "aliases": ["产生", "产生排产任务", "产生"],
         "domain": "订单", "range": "排产任务", "sources": ["CQ1_a"]},
    ], "data_properties": [
        {"local_name": "num", "label": "编号", "aliases": ["单号"], "domain": "订单", "range": "string",
         "sources": ["CQ1_a"]},
    ]}
    terms = rules.normalize_refined_terms(raw, _atoms())
    assert [c["label"] for c in terms["classes"]] == ["订单", "排产任务"]
    assert all(c["local_name"].isascii() for c in terms["classes"])
    assert terms["classes"][0]["aliases"] == ["采购单"]
    assert "specification_only" not in terms["classes"][0]
    assert terms["object_properties"][0]["domain"].startswith("Class")
    assert terms["object_properties"][0]["aliases"] == ["产生"]
    assert terms["data_properties"][0]["aliases"] == ["单号"]
    binding = rules.build_binding_terms(
        {"terms": [{"name": "订单", "kind": "class", "from": "CQ1_a"},
                   {"name": "产生", "kind": "object_property", "from": "CQ1_a",
                    "domain": "订单", "range": "排产任务"},
                   {"name": "排产任务", "kind": "class", "from": "CQ1_a"}]}, _atoms())
    assert binding["classes"] and binding["object_properties"]
    assert binding["object_properties"][0]["aliases"] == []
    assert rules.normalize_xsd("xsd:integer") == "integer" and rules.normalize_xsd("bad") == "string"
    assert rules.normalize_xsd("xsd:date") == "dateTime"
    assert rules.normalize_xsd("date") == "dateTime"


def test_property_aliases_reach_answer_owl_and_coverage():
    raw = {
        "classes": [
            {"local_name": "Order", "label": "订单", "sources": ["CQ1_a"]},
            {"local_name": "Task", "label": "排产任务", "sources": ["CQ1_a"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生排产任务", "aliases": ["产生"],
             "domain": "订单", "range": "排产任务", "sources": ["CQ1_a"]},
        ],
        "data_properties": [
            {"local_name": "orderNo", "label": "订单编号", "aliases": ["编号"],
             "domain": "订单", "range": "string", "sources": ["CQ1_a"]},
        ],
    }
    atoms = _atoms()
    questions = _question("订单产生哪些排产任务？")
    terms = rules.normalize_refined_terms(raw, atoms)
    obj_local = terms["object_properties"][0]["local_name"]
    data_local = terms["data_properties"][0]["local_name"]
    answer = answer_mod.normalize_answer(
        {"object_properties": [{"local_name": obj_local, "aliases": ["生成", "产生"], "rationale": "补充"}],
         "data_properties": [{"local_name": data_local, "aliases": ["单号"]}]},
        terms, {"axioms": [], "rules": [], "candidates": []}, questions)
    obj = answer["object_properties"][0]
    assert obj["aliases"] == ["产生", "生成"]
    data = answer["data_properties"][0]
    assert data["aliases"] == ["编号", "单号"]
    xml, _ = compiler.compile_answer(answer, "https://example.org/o#")
    graph = Graph().parse(data=xml, format="xml")
    base = "https://example.org/o#"
    assert (URIRef(f"{base}{obj_local}"), SKOS.altLabel, Literal("生成", lang="zh")) in graph
    assert (URIRef(f"{base}{data_local}"), SKOS.altLabel, Literal("单号", lang="zh")) in graph
    identified = {"terms": [
        {"name": "订单", "kind": "class", "from": "CQ1_a"},
        {"name": "排产任务", "kind": "class", "from": "CQ1_a"},
        {"name": "产生", "kind": "object_property", "from": "CQ1_a"},
    ]}
    result = coverage.evaluate_coverage(xml, questions, atoms, terms, identified)
    assert result["diagnostics"]["identified_unrefined"] == []
    from app.normalizers import normalize_correction
    corrected = normalize_correction({}, terms, {**answer, "object_properties": [], "data_properties": []}, questions)
    assert corrected["object_properties"][0]["aliases"] == ["产生"]
    assert corrected["data_properties"][0]["aliases"] == ["编号"]


def test_owl2_datatype_mapping_replaces_xsd_date():
    raw = {"classes": [
        {"local_name": "Order", "label": "订单", "sources": ["CQ1_a"]},
    ], "data_properties": [
        {"local_name": "orderDate", "label": "订单日期", "domain": "Order", "range": "xsd:date",
         "sources": ["CQ1_a"]},
    ]}
    terms = rules.normalize_refined_terms(raw, _atoms())
    assert terms["data_properties"][0]["range"] == "xsd:dateTime"
    binding = rules.build_binding_terms(
        {"terms": [{"name": "订单", "kind": "class", "from": "CQ1_a"},
                   {"name": "订单日期", "kind": "data_property", "from": "CQ1_a",
                    "domain": "订单", "range": "xsd:date"}]}, _atoms())
    assert binding["data_properties"][0]["range"] == "xsd:dateTime"
    base = "https://example.org/demo#"
    graph = compiler.compile_graph(
        {"classes": [{"local_name": "Order", "label": "订单", "sources": ["CQ1"]}],
         "object_properties": [], "data_properties": [
             {"local_name": "orderDate", "label": "订单日期", "domain": "Order",
              "range": "xsd:date", "sources": ["CQ1"]}],
         "subclasses": [], "relations": []}, base)
    assert list(graph.objects(URIRef(f"{base}orderDate"), RDFS.range)) == [XSD.dateTime]


def test_derive_axioms_default_optional_and_decisions():
    raw = {"axioms": [{"kind": "object_property", "subject": "订单", "predicate": "产生",
                       "object": "排产任务", "sources": ["CQ1_a"], "rationale": "关系"}],
           "candidates": [], "clarifications": []}
    questions = _question("订单可以产生哪些排产任务？")
    derived = axioms.derive_axioms(raw, _terms(), _atoms(), questions, [])
    axiom = derived["axioms"][0]
    assert axiom["cardinality"] == "optional" and not axiom["locked"]
    rule = derived["rules"][0]
    assert rule["kind"] == "cardinality" and rule["status"] == "pending"
    assert rule["rule_id"] == axiom["rule_id"]
    assert "每个「订单」都必须至少关联一个「排产任务」" in rule["question"]
    # 用户确认 required：新增最低数量约束并记录变更说明
    decision = [{"rule_id": rule["rule_id"], "question_id": "CQ1",
                 "question_fingerprint": questions[0]["fingerprint"], "choice": "required"}]
    revised = axioms.derive_axioms(raw, _terms(), _atoms(), questions, decision)
    assert revised["axioms"][0]["cardinality"] == "required"
    assert revised["axioms"][0]["origin"] == "user_confirmed"
    assert revised["rules"][0]["status"] == "decided"
    assert any("新增最低数量约束" in change for change in revised["changes"])
    # 暂不确定：保留关系与待确认，不改强制
    review = axioms.derive_axioms(raw, _terms(), _atoms(), questions,
                                  [{**decision[0], "choice": "review"}])
    assert review["rules"][0]["status"] == "pending" and review["axioms"][0]["cardinality"] == "optional"
    # 题文变化（指纹不匹配）→ 决定不生效
    stale = axioms.derive_axioms(raw, _terms(), _atoms(), _question("订单可以产生哪些任务？"),
                                 [{**decision[0], "choice": "required"}])
    assert stale["rules"][0]["status"] == "pending"
    # 非法选择值不生效
    invalid = axioms.derive_axioms(raw, _terms(), _atoms(), questions, [{**decision[0], "choice": "forbidden"}])
    assert invalid["rules"][0]["status"] == "pending"


def test_scoped_constraints_and_revision():
    terms = _terms()
    terms["classes"].append(dict(terms["classes"][1], local_name="Device", label="设备"))
    terms["object_properties"].append(dict(terms["object_properties"][0], local_name="uses",
                                            label="使用", range="Device", sources=["CQ1_b"]))
    questions = _question("订单必须产生排产任务，也可以使用设备。")
    atoms = _atoms(text="订单必须产生排产任务") + [dict(_atoms()[0], id="CQ1_b", text="订单可以使用设备")]
    rows = [dict(kind="object_property", subject="Order", predicate=p["local_name"],
                 object=p["range"], sources=p["sources"]) for p in terms["object_properties"]]
    result = axioms.derive_axioms({"axioms": rows}, terms, atoms, questions)
    assert [a["cardinality"] for a in result["axioms"]] == ["required", "optional"]
    proposal = {"clarifications": [{"question": "是否使用设备", "sources": ["CQ1_b"], "proposal": rows[1]}]}
    rule = axioms.derive_axioms(proposal, terms, atoms, questions)["rules"][0]
    for choice, expected in (("confirm", True), ("deny", False)):
        derived = axioms.derive_axioms(proposal, terms, atoms, questions, [dict(rule, choice=choice)])
        answer = answer_mod.normalize_answer(None, terms, derived, questions)
        graph = compiler.compile_graph(answer, "https://example.org/o#")
        assert bool(list(graph.objects(URIRef("https://example.org/o#uses"), RDFS.domain))) == expected


def test_derive_axioms_mandatory_forbidden_and_clarifications():
    questions = _question("订单必须至少产生一个排产任务")
    raw = {"axioms": [{"kind": "object_property", "subject": "订单", "predicate": "产生",
                       "object": "排产任务", "sources": ["CQ1_a"]}], "candidates": [], "clarifications": []}
    derived = axioms.derive_axioms(raw, _terms(), _atoms(), questions, [])
    assert derived["axioms"][0]["cardinality"] == "required"
    assert derived["axioms"][0]["origin"] == "user_question" and derived["axioms"][0]["locked"]
    forbidden_q = _question("订单禁止产生排产任务")
    derived = axioms.derive_axioms(raw, _terms(), _atoms(), forbidden_q, [])
    assert derived["axioms"][0]["cardinality"] == "forbidden"
    both_q = _question("订单必须产生排产任务，但禁止产生排产任务")
    derived = axioms.derive_axioms(raw, _terms(), _atoms(), both_q, [])
    assert derived["axioms"][0]["cardinality"] == "optional"
    assert any(r["kind"] == "cardinality" for r in derived["rules"])
    # 同一三元组来自不同问题且强制与禁止表述并存：两条公理合并为一条，保留全部来源
    q_must = {"id": "CQ1", "original_id": "CQ1", "line": 1, "text": "每张订单必须产生至少一个排产任务",
              "fingerprint": contract.question_fingerprint("每张订单必须产生至少一个排产任务")}
    q_forbid = {"id": "CQ2", "original_id": "CQ2", "line": 2, "text": "订单禁止产生排产任务",
                "fingerprint": contract.question_fingerprint("订单禁止产生排产任务")}
    atoms_two = [
        {"id": "CQ1_a", "cq_id": "CQ1", "text": q_must["text"], "question_type": "domain"},
        {"id": "CQ2_a", "cq_id": "CQ2", "text": q_forbid["text"], "question_type": "domain"},
    ]
    raw2 = {"axioms": [
        {"kind": "object_property", "subject": "订单", "predicate": "产生", "object": "排产任务",
         "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "订单", "predicate": "产生", "object": "排产任务",
         "sources": ["CQ2_a"]},
    ], "candidates": [], "clarifications": []}
    merged = axioms.derive_axioms(raw2, _terms(), atoms_two, [q_must, q_forbid], [])
    assert len(merged["axioms"]) == 1
    assert merged["axioms"][0]["cardinality"] == "required"
    assert set(merged["axioms"][0]["question_ids"]) == {"CQ1", "CQ2"}
    assert set(merged["axioms"][0]["sources"]) == {"CQ1_a", "CQ2_a"}
    assert not any(r.get("conflict_reason") for r in merged["rules"])
    # 模型澄清项：确认 proposal 写入关系，否认/暂不确定不写入；补充说明保留
    q = _question("设备故障对订单延期有什么影响？")
    raw3 = {"axioms": [], "candidates": [], "clarifications": [
        {"question": "故障时能否换用其他设备？", "sources": ["CQ1_a"], "rationale": "AI 推断",
         "proposal": {"subject": "订单", "predicate": "产生", "object": "排产任务"}},
        {"question": "延期按什么口径判定？", "sources": ["CQ1_a"], "proposal": None},
    ]}
    base = axioms.derive_axioms(raw3, _terms(), _atoms(), q, [])
    assert len([r for r in base["rules"] if r["kind"] == "clarification"]) == 2
    rule = next(r for r in base["rules"] if r.get("proposal"))
    decision = [{"rule_id": rule["rule_id"], "question_id": rule["question_id"],
                 "question_fingerprint": rule["question_fingerprint"], "choice": "confirm",
                 "supplement": "可以换用备用设备"}]
    confirmed = axioms.derive_axioms(raw3, _terms(), _atoms(), q, decision)
    assert confirmed["axioms"] and confirmed["axioms"][0]["origin"] == "user_confirmed"
    target = next(r for r in confirmed["rules"] if r["rule_id"] == rule["rule_id"])
    assert target["status"] == "decided" and target["supplement"] == "可以换用备用设备"
    # 无任何术语的题目有兜底澄清入口
    empty_atoms = _atoms(text="今天天气怎么样？")
    empty_raw = {"axioms": [], "candidates": [], "clarifications": []}
    fallback = axioms.derive_axioms(empty_raw, {"classes": [], "object_properties": [],
                                                "data_properties": []}, empty_atoms,
                                    _question("今天天气怎么样？"), [])
    assert fallback["rules"] and fallback["rules"][0]["kind"] == "clarification"
    assert "补充" in fallback["rules"][0]["question"]


def test_compiler_answer_coverage_and_statuses():
    derived = {"axioms": [
        {"axiom_id": "ax-1", "kind": "object_property", "subject": "Order", "subject_label": "订单",
         "predicate": "produces", "predicate_label": "产生", "object": "SchedTask",
         "object_label": "排产任务", "cardinality": "required", "sources": ["CQ1_a"],
         "question_ids": ["CQ1"], "rationale": "每张至少一个", "origin": "user_confirmed",
         "locked": True, "rule_id": "r1"},
        {"axiom_id": "ax-2", "kind": "subclass", "subject": "SchedTask", "subject_label": "排产任务",
         "predicate": "", "predicate_label": "", "object": "Task", "object_label": "任务",
         "cardinality": "optional", "sources": ["CQ1_a"], "question_ids": ["CQ1"],
         "rationale": "", "origin": "ai_inferred", "locked": False, "rule_id": None},
    ], "rules": [], "candidates": []}
    terms = _terms()
    terms["classes"].append({"local_name": "Task", "label": "任务", "aliases": [], "sources": ["CQ1_a"],
                             "question_ids": ["CQ1"]})
    answer = answer_mod.normalize_answer(None, terms, derived, _question("每张订单必须至少产生一个排产任务"))
    answer["classes"][0]["aliases"] = ["采购单"]
    xml, ttl = compiler.compile_answer(answer, "https://example.org/o#")
    assert "someValuesFrom" in xml and "NamedIndividual" not in xml
    from rdflib import Graph
    from rdflib.compare import isomorphic
    assert isomorphic(Graph().parse(data=xml, format="xml"), Graph().parse(data=ttl, format="turtle"))
    assert compiler.has_effective_content(answer)
    locked = axioms.mandatory_constraints(answer, [])
    assert ("Order", "produces", "SchedTask", "required") in locked
    assert axioms.constraints_preserved(locked, answer, [])
    broken = {**answer, "relations": []}
    assert not axioms.constraints_preserved(locked, broken, [])
    # 覆盖（MASEO 口径）：期望=精炼术语，按原题聚合；识别词缺失影响判定
    atoms = _atoms()
    identified = {"terms": [
        {"name": "订单", "kind": "class", "from": "CQ1_a"},
        {"name": "排产任务", "kind": "class", "from": "CQ1_a"},
        {"name": "产生", "kind": "object_property", "from": "CQ1_a"},
    ]}
    result = coverage.evaluate_coverage(xml, _question("订单可以产生哪些排产任务？"), atoms, terms, identified)
    assert result["questions"]["CQ1"]["state"] == "covered"
    assert "精炼术语 4/4" in result["questions"]["CQ1"]["summary"]
    assert result["diagnostics"]["identified_unrefined"] == []
    # 识别多出「供应商」：覆盖判为部分覆盖，诊断里明确列出
    identified2 = {"terms": identified["terms"] + [{"name": "供应商", "kind": "class", "from": "CQ1_a"}]}
    diag = coverage.evaluate_coverage(xml, _question("订单产生哪些排产任务，由哪些供应商提供？"),
                                      atoms, terms, identified2)
    assert diag["questions"]["CQ1"]["state"] == "partial"
    assert [item["name"] for item in diag["diagnostics"]["identified_unrefined"]] == ["供应商"]
    assert "未映射且未登记裁剪" in diag["questions"]["CQ1"]["summary"]
    # 部分精炼术语在 OWL 中缺失 → partial
    miss_terms = {**terms, "classes": terms["classes"] + [
        {"local_name": "Supplier", "label": "供应商", "aliases": [], "sources": ["CQ1_a"],
         "question_ids": ["CQ1"]}]}
    missing = coverage.evaluate_coverage(xml, _question("订单由哪些供应商提供？"), atoms, miss_terms, identified2)
    assert missing["questions"]["CQ1"]["state"] == "partial"
    assert missing["questions"]["CQ1"]["missing_terms"] == ["供应商"]
    # 属性已声明但 domain/range 关系未成形：判为部分覆盖
    rel_terms = {**terms, "object_properties": terms["object_properties"] + [
        {"local_name": "uses", "label": "使用", "domain": "Order", "range": "SchedTask",
         "sources": ["CQ1_a"], "question_ids": ["CQ1"], "description": ""}]}
    from rdflib import Graph, Literal, OWL, RDF
    g = Graph().parse(data=xml, format="xml")
    use_iri = URIRef("https://example.org/o#uses")
    g.add((use_iri, RDF.type, OWL.ObjectProperty))
    g.add((use_iri, RDFS.label, Literal("使用", lang="zh")))
    rel_xml = g.serialize(format="xml")
    rel = coverage.evaluate_coverage(rel_xml, _question("订单可以产生哪些排产任务？"), atoms, rel_terms, identified)
    assert rel["questions"]["CQ1"]["state"] == "partial"
    assert any(item["property"] == "使用" for item in rel["diagnostics"]["relations_missing"])
    # 被裁减项与非建模原子进入诊断
    extra_atoms = _atoms() + [{"id": "CQ1_b", "cq_id": "CQ1", "text": "如何划分？",
                               "question_type": "domain"}]
    pruned_terms = {**terms, "pruned": [{"label": "序号", "reason": "重复概念"}]}
    diag2 = coverage.evaluate_coverage(xml, _question("订单可以产生哪些排产任务？"),
                                       extra_atoms, pruned_terms, identified)
    assert diag2["diagnostics"]["pruned"][0]["label"] == "序号"
    assert [item["id"] for item in diag2["diagnostics"]["non_modeling_atoms"]] == ["CQ1_b"]
    assert "非建模原子" in diag2["questions"]["CQ1"]["summary"]
    # 识别术语已被精炼登记裁剪 → 不算丢失、不降级覆盖状态
    identified_pruned = {"terms": identified["terms"] + [{"name": "序号", "kind": "class", "from": "CQ1_a"}]}
    pruned_ok = coverage.evaluate_coverage(xml, _question("订单可以产生哪些排产任务？"),
                                           atoms, pruned_terms, identified_pruned)
    assert pruned_ok["diagnostics"]["identified_unrefined"] == []
    assert pruned_ok["questions"]["CQ1"]["state"] == "covered"
    # 识别术语既未映射也未登记裁剪 → 算丢失
    lost = coverage.evaluate_coverage(xml, _question("订单可以产生哪些排产任务？"),
                                      atoms, terms, identified_pruned)
    assert [item["name"] for item in lost["diagnostics"]["identified_unrefined"]] == ["序号"]
    assert lost["questions"]["CQ1"]["state"] == "partial"


def test_coverage_zero_term_fallback_and_tool_verdict():
    from app import tools
    answer = answer_mod.normalize_answer(
        None, _terms(),
        {"axioms": [{"axiom_id": "ax-1", "kind": "object_property", "subject": "Order",
                     "subject_label": "订单", "predicate": "produces", "predicate_label": "产生",
                     "object": "SchedTask", "object_label": "排产任务", "cardinality": "required",
                     "sources": ["CQ1_a"], "question_ids": ["CQ1"], "rationale": "",
                     "origin": "user_confirmed", "locked": True, "rule_id": "r1"}],
         "rules": [], "candidates": []},
        _question("订单可以产生哪些排产任务？"))
    answer["classes"][0]["sources"] = ["CQ2"]
    xml, _ = compiler.compile_answer(answer, "https://example.org/o#")
    questions = _question("订单可以产生哪些排产任务？") + _question("这条没有精炼术语", qid="CQ2") + _question("这条既无术语也无引用", qid="CQ3")
    atoms = _atoms() + [
        {"id": "CQ2_a", "cq_id": "CQ2", "text": "这条没有精炼术语", "question_type": "domain"},
        {"id": "CQ3_a", "cq_id": "CQ3", "text": "这条既无术语也无引用", "question_type": "domain"},
    ]
    result = coverage.evaluate_coverage(xml, questions, atoms, _terms(), {"terms": []})
    assert result["questions"]["CQ1"]["state"] == "covered"
    assert result["questions"]["CQ2"]["state"] == "missing"
    assert "dc:source" in result["questions"]["CQ2"]["summary"]
    assert result["diagnostics"]["zero_term_cited"] == ["CQ2"]
    assert result["questions"]["CQ3"]["state"] == "missing"
    # 来源引用不能抵消缺失术语
    check = tools.cq_coverage(xml, questions, atoms, _terms(), {"terms": []})
    assert check["kind"] == "fail" and check["code"] == "coverage_incomplete"
    diag_identified = {"terms": [{"name": "供应商", "kind": "class", "from": "CQ1_a"}]}
    passed = tools.cq_coverage(xml, questions[:2], atoms[:2], _terms(), diag_identified)
    assert passed["kind"] == "fail" and passed["code"] == "coverage_missing"


def test_normalize_atoms_and_tests():
    from app.normalizers import adjust_tests_for_decisions, normalize_atoms, normalize_tests, normalize_extraction
    cq = _question("设备故障对订单延期有什么影响？")[0]
    atoms = normalize_atoms({"atoms": [
        {"text": "设备承担哪些任务", "claRO": "42", "question_type": "domain"},
        {"text": "规格说明", "question_type": "specification"},
        {"text": "复合问法", "claRO": "43", "question_type": "domain"},
        {"text": "乱填编号", "claRO": "99", "question_type": "domain"},
    ]}, cq)
    assert [a["id"] for a in atoms["atoms"]] == ["CQ1_a", "CQ1_b", "CQ1_c", "CQ1_d"]
    assert atoms["atoms"][0]["claRO"] == "42"
    assert "claRO_text" not in atoms["atoms"][0] and "claRO_reason" not in atoms["atoms"][0]
    assert atoms["atoms"][1]["question_type"] == "specification"
    assert atoms["atoms"][1]["claRO"] == "T0"
    assert atoms["atoms"][2]["claRO"] == "T0" and atoms["atoms"][2]["claRO_reason"] == "compound"
    assert atoms["atoms"][3]["claRO"] == "T0" and atoms["atoms"][3]["claRO_reason"] == "invalid"
    assert len(atoms["warnings"]) == 2 and any("compound" in w for w in atoms["warnings"])
    original = {"id": "Q", "text": "订单主要分哪几类？"}
    single = normalize_atoms({"atoms": [{"text": "订单有哪些主要类型？", "claRO": "42"}]}, original)
    assert single["atoms"][0]["text"] == "订单有哪些主要类型？"
    assert original["text"] == "订单主要分哪几类？"
    assert "clarifications" not in atoms
    extraction = normalize_extraction({"candidates": [
        {"name": "订单", "kind": "class", "from": "CQ1_a"},
        {"name": "产生", "kind": "object_property", "from": "CQ1_a"},
    ], "named_mentions": [{"text": "设备A", "from": "CQ1_a"}]}, ["CQ1_a"])
    assert len(extraction["candidates"]) == 2 and extraction["named_mentions"][0]["text"] == "设备A"
    tests = normalize_tests({"tests": [
        {"question_id": "CQ1", "expression": "Order subClassOf SchedTask"},
        {"question_id": "CQ1", "expression": "Order subClassOf SchedTask"},
        {"question_id": "CQ1", "expression": "Order subClassOf produces some SchedTask"},
        {"question_id": "CQ1", "expression": "Order subClassOf produces min x SchedTask"},
    ]}, _question("x"), _atoms())
    assert len(tests["tests"]) == 3
    assert tests["tests"][0]["syntax_supported"] is True
    assert tests["tests"][1]["syntax_supported"] is True
    assert tests["tests"][2]["syntax_supported"] is False
    derived = {"rules": [{"kind": "cardinality", "status": "decided", "decision": "required",
                          "question_id": "CQ1", "subject": "Order", "predicate": "produces",
                          "object": "SchedTask"},
                         {"kind": "cardinality", "status": "decided", "decision": "optional",
                          "question_id": "CQ1", "subject": "Order", "predicate": "uses",
                          "object": "Device"}]}
    from app.normalizers import normalize_tests as nt
    existing = nt({"tests": [{"question_id": "CQ1", "expression": "Order subClassOf uses min 1 Device"}]},
                  _question("x"), _atoms())
    existing["tests"].append({"test_id": "t-2", "question_id": "CQ2",
                              "expression": "Order subClassOf uses min 1 Device"})
    adjusted = adjust_tests_for_decisions(existing, derived)
    assert adjusted["tests"][0]["test_id"] == "t-2"
    assert adjusted["tests"][1]["test_id"] == "t-3"
    expressions = [t["expression"] for t in adjusted["tests"]]
    assert "Order subClassOf produces min 1 SchedTask" in expressions
    assert sum("uses min 1" in expr for expr in expressions) == 1


def test_review_upper_bound_is_not_a_minimum():
    from rdflib import OWL
    from app import tools
    text = "一条订单明细是只对应一种货品，还是可以包含多种货品？"
    terms = _terms()
    terms["classes"][0]["label"] = "订单明细"
    terms["classes"][1]["label"] = "货品"
    edge = dict(kind="object_property", subject="Order", predicate="produces",
                object="SchedTask", sources=["CQ1_a"])
    raw = {"axioms": [edge], "clarifications": [{"question": text, "sources": ["CQ1_a"]}]}
    questions = _question(text)
    def derive(answers):
        return axioms.derive_axioms(raw, terms, _atoms(text=text), questions, answers)
    base = derive([])
    upper, = [r for r in base["rules"] if contract.review_pending(r)]
    minimum, = [r for r in base["rules"] if r["priority"] == "optional"]
    assert upper["priority"] == "required" and upper["choices"] == ["one", "many", "uncertain"]
    assert upper["target"]["predicate"] == "produces"
    for selection, count in (("one", 1), ("many", 0), ("uncertain", 0)):
        derived = derive([dict(upper, choice=selection)])
        assert not any(map(contract.review_pending, derived["rules"]))
        result = answer_mod.normalize_answer(None, terms, derived, questions)
        graph = compiler.compile_graph(result, "https://example.org/o#")
        assert len(list(graph.objects(None, OWL.maxCardinality))) == count
        assert not list(graph.objects(None, OWL.someValuesFrom))
        assert tools.tbox_guard(*compiler.compile_answer(result, "https://example.org/o#"))["kind"] == "pass"
    both = derive([dict(upper, choice="one"), dict(minimum, choice="required")])
    assert both["axioms"][0]["max_cardinality"] == 1
    assert both["axioms"][0]["cardinality"] == "required"


def test_review_levels_and_semantic_answers():
    def describe(question, **extra):
        r = dict(kind="clarification", question_id="CQ1", question=question, **extra)
        contract.describe_rule(r, [])
        return r
    meaning = describe("发货地址属于订单还是客户？")
    assert meaning["choice_labels"]["left"] == "订单"
    assert meaning["choice_labels"]["right"] == "客户"
    assert describe("如何退货？")["choices"] == ["explain", "uncertain"]
    relation = describe("故障是否影响延期？", proposal={"subject":"A","predicate":"P","object":"B"})
    assert relation["priority"] == "recommended"
    assert relation["choices"] == ["confirm", "deny", "uncertain"]
    assert describe("订单是否必须关联客户？")["choices"] == ["required", "optional", "uncertain"]
    assert not contract.review_pending({"priority":"optional", "status":"pending"})


def test_review_unbound_cardinality_and_duplicate_targets():
    text = "一个订单对应一个排产任务还是多个排产任务？"
    edges = [dict(subject="Order", object="Task", subject_label="订单", object_label="排产任务",
                  predicate=p, predicate_label=p, question_id="CQ1") for p in ("uses", "needs")]
    assert contract.review_target(dict(question=text, question_id="CQ1"), edges) is None
    rules = [dict(edges[0], kind="cardinality", rule_id=q, question_id=q) for q in ("Q1", "Q2")]
    combined, = contract.prepare_reviews(rules, [])
    assert combined["related_ids"] == ["Q1","Q2"]


def test_extended_tbox_axiom_kinds_compile_and_guard():
    from app import report, tools
    terms = _terms()
    terms["classes"].append({"local_name": "Device", "label": "设备", "aliases": [],
                             "sources": ["CQ1_a"], "question_ids": ["CQ1"]})
    terms["object_properties"] += [
        {"local_name": "hasOutput", "label": "有产出", "aliases": [], "domain": "Order",
         "range": "SchedTask", "sources": ["CQ1_a"], "question_ids": ["CQ1"], "description": ""},
        {"local_name": "producedBy", "label": "由…产生", "aliases": [], "domain": "SchedTask",
         "range": "Order", "sources": ["CQ1_a"], "question_ids": ["CQ1"], "description": ""},
    ]
    terms["data_properties"].append({"local_name": "orderNo", "label": "订单编号", "domain": "Order",
                                     "range": "string", "sources": ["CQ1_a"], "question_ids": ["CQ1"]})
    rows = [
        {"kind": "disjoint", "subject": "Order", "object": "SchedTask", "sources": ["CQ1_a"]},
        {"kind": "disjoint", "subject": "SchedTask", "object": "Order", "sources": ["CQ1_a"]},
        {"kind": "disjoint", "subject": "Order", "object": "Ghost", "sources": ["CQ1_a"]},
        {"kind": "equivalent", "subject": "Order", "object": "Device", "sources": ["CQ1_a"]},
        {"kind": "subproperty", "subject": "produces", "object": "hasOutput", "sources": ["CQ1_a"]},
        {"kind": "inverse", "subject": "produces", "object": "producedBy", "sources": ["CQ1_a"]},
        {"kind": "characteristic", "subject": "produces", "object": "TransitiveProperty", "sources": ["CQ1_a"]},
        {"kind": "characteristic", "subject": "orderNo", "object": "FunctionalProperty", "sources": ["CQ1_a"]},
        {"kind": "characteristic", "subject": "orderNo", "object": "TransitiveProperty", "sources": ["CQ1_a"]},
        {"kind": "characteristic", "subject": "produces", "object": "BogusProperty", "sources": ["CQ1_a"]},
    ]
    questions = _question("订单和排产任务互斥，订单产生排产任务，排产任务反向追溯订单。")
    derived = axioms.derive_axioms({"axioms": rows}, terms, _atoms(), questions, [])
    kinds = [a["kind"] for a in derived["axioms"]]
    assert kinds.count("disjoint") == 1
    assert kinds.count("equivalent") == 1
    assert kinds.count("subproperty") == 1
    assert kinds.count("inverse") == 1
    assert kinds.count("characteristic") == 2

    answer = answer_mod.normalize_answer(None, terms, derived, questions)
    assert len(answer["disjoints"]) == 1 and len(answer["equivalents"]) == 1
    assert [p["subject"] for p in answer["subproperties"]] == ["produces"]
    assert [p["subject"] for p in answer["inverses"]] == ["produces"]
    assert {(c["subject"], c["object"]) for c in answer["characteristics"]} == {
        ("produces", "TransitiveProperty"), ("orderNo", "FunctionalProperty")}
    prop_names = {p["local_name"] for p in answer["object_properties"]}
    assert {"produces", "hasOutput", "producedBy"} <= prop_names

    base = "https://example.org/o#"
    graph = compiler.compile_graph(answer, base)
    order, task = URIRef(f"{base}Order"), URIRef(f"{base}SchedTask")
    produces, has_output, produced_by = (
        URIRef(f"{base}produces"), URIRef(f"{base}hasOutput"), URIRef(f"{base}producedBy"))
    order_no = URIRef(f"{base}orderNo")
    assert (order, OWL.disjointWith, task) in graph
    assert (order, OWL.equivalentClass, URIRef(f"{base}Device")) in graph
    assert (produces, RDFS.subPropertyOf, has_output) in graph
    assert (produces, OWL.inverseOf, produced_by) in graph
    assert (produces, RDF.type, OWL.TransitiveProperty) in graph
    assert (order_no, RDF.type, OWL.FunctionalProperty) in graph
    assert (order_no, RDF.type, OWL.TransitiveProperty) not in graph
    guard = tools.tbox_guard(*compiler.compile_answer(answer, base))
    assert guard["kind"] == "pass", guard
    assert compiler.answer_stats(answer)["axiom_count"] == len(derived["axioms"]) + len(answer["data_properties"])

    texts = {a["kind"]: report.axiom_text(a) for a in derived["axioms"]}
    assert "互斥" in texts["disjoint"] and "等价" in texts["equivalent"]
    assert "属性" in texts["subproperty"] and "inverseOf" in texts["inverse"]
    char_texts = [report.axiom_text(a) for a in derived["axioms"] if a["kind"] == "characteristic"]
    assert any("TransitiveProperty" in t for t in char_texts)
    assert any("FunctionalProperty" in t for t in char_texts)
    final = report.final_axioms(derived, answer)
    assert {row["kind"] for row in final} == {
        "disjoint", "equivalent", "subproperty", "inverse", "characteristic"}


def test_restriction_axioms_compile_guard_and_review():
    from app import report, tools
    terms = _terms()
    terms["classes"].append({"local_name": "Device", "label": "设备", "aliases": [],
                             "sources": ["CQ1_a"], "question_ids": ["CQ1"]})
    terms["data_properties"].append({"local_name": "orderNo", "label": "订单编号", "domain": "Order",
                                     "range": "xsd:string", "sources": ["CQ1_a"], "question_ids": ["CQ1"]})
    cases = [
        ("CQ1", "每张订单必须至少产生一个排产任务",
         {"subject": "Order", "predicate": "produces", "object": "SchedTask", "operator": "some"}),
        ("CQ2", "订单只能关联排产任务",
         {"subject": "Order", "predicate": "produces", "object": "SchedTask", "operator": "only"}),
        ("CQ3", "每张订单最多产生两个排产任务",
         {"subject": "Order", "predicate": "produces", "object": "SchedTask", "operator": "max", "value": 2}),
        ("CQ4", "每张订单恰好产生一个排产任务",
         {"subject": "Order", "predicate": "produces", "object": "SchedTask", "operator": "exactly", "value": 1}),
        ("CQ5", "每张订单必须至少有一个订单编号",
         {"subject": "Order", "predicate": "orderNo", "operator": "min", "value": 1}),
        ("CQ6", "每张订单最多一个订单编号",
         {"subject": "Order", "predicate": "orderNo", "operator": "max", "value": 1}),
        ("CQ7", "订单可以产生排产任务",
         {"subject": "Order", "predicate": "produces", "object": "SchedTask", "operator": "min", "value": 1}),
        ("CQ8", "每张订单至少产生两个排产任务",
         {"subject": "Order", "predicate": "produces", "object": "SchedTask", "operator": "min"}),
        ("CQ9", "每张订单最多产生两个排产任务",
         {"subject": "Order", "predicate": "orderNo", "object": "xsd:integer", "operator": "max", "value": 2}),
    ]
    questions, atoms, rows = [], [], []
    for qid, text, row in cases:
        questions.append({"id": qid, "original_id": qid, "line": 1, "text": text,
                          "fingerprint": contract.question_fingerprint(text)})
        atoms.append({"id": f"{qid}_a", "cq_id": qid, "text": text, "claRO": "T2",
                      "question_type": "domain"})
        rows.append({"kind": "restriction", "sources": [f"{qid}_a"], **row})
    derived = axioms.derive_axioms({"axioms": rows}, terms, atoms, questions, [])
    explicit = [a for a in derived["axioms"] if a["kind"] == "restriction"]
    assert len(explicit) == 6
    assert all(a["origin"] == "user_question" and a["locked"] for a in explicit)
    assert {(a["subject"], a["predicate"], a["operator"], a["value"]) for a in explicit} == {
        ("Order", "produces", "some", None), ("Order", "produces", "only", None),
        ("Order", "produces", "max", 2), ("Order", "produces", "exactly", 1),
        ("Order", "orderNo", "min", 1), ("Order", "orderNo", "max", 1)}
    assert all(a["property_kind"] == ("data_property" if a["predicate"] == "orderNo" else "object_property")
               for a in explicit)
    pending, = [r for r in derived["rules"] if (r.get("proposal") or {}).get("kind") == "restriction"]
    assert pending["question_id"] == "CQ7" and pending["answer_type"] == "restriction"
    assert pending["choices"] == ["confirm", "deny", "uncertain"]

    answer = answer_mod.normalize_answer(None, terms, derived, questions)
    assert len(answer["restrictions"]) == 6
    base = "https://example.org/o#"
    graph = compiler.compile_graph(answer, base)
    order = URIRef(f"{base}Order")
    produces, order_no = URIRef(f"{base}produces"), URIRef(f"{base}orderNo")
    task = URIRef(f"{base}SchedTask")
    nodes = list(graph.objects(order, RDFS.subClassOf))
    assert any((n, OWL.someValuesFrom, task) in graph for n in nodes)
    assert any((n, OWL.allValuesFrom, task) in graph for n in nodes)
    assert any((n, OWL.maxQualifiedCardinality, Literal(2, datatype=XSD.nonNegativeInteger)) in graph
               and (n, OWL.onClass, task) in graph for n in nodes)
    assert any((n, OWL.qualifiedCardinality, Literal(1, datatype=XSD.nonNegativeInteger)) in graph
               and (n, OWL.onClass, task) in graph for n in nodes)
    assert any((n, OWL.minQualifiedCardinality, Literal(1, datatype=XSD.nonNegativeInteger)) in graph
               and (n, OWL.onDataRange, XSD.string) in graph for n in nodes)
    assert any((n, OWL.maxQualifiedCardinality, Literal(1, datatype=XSD.nonNegativeInteger)) in graph
               and (n, OWL.onDataRange, XSD.string) in graph for n in nodes)
    assert any((n, OWL.onProperty, produces) in graph for n in nodes)
    assert any((n, OWL.onProperty, order_no) in graph for n in nodes)
    guard = tools.tbox_guard(*compiler.compile_answer(answer, base))
    assert guard["kind"] == "pass", guard
    texts = [report.axiom_text(a) for a in explicit]
    assert any("∃" in t for t in texts) and any("∀" in t for t in texts)
    assert any("≥1" in t and "订单编号" in t for t in texts)
    assert any("≤2" in t and "排产任务" in t for t in texts)
    assert any("=1" in t and "排产任务" in t for t in texts)
    final = report.final_axioms(derived, answer)
    assert len([row for row in final if row["kind"] == "restriction"]) == 6

    decision = [{"rule_id": pending["rule_id"], "question_id": "CQ7",
                 "question_fingerprint": pending["question_fingerprint"], "choice": "confirm"}]
    confirmed = axioms.derive_axioms({"axioms": rows}, terms, atoms, questions, decision)
    restrictions = [a for a in confirmed["axioms"] if a["kind"] == "restriction"]
    assert len(restrictions) == 7
    added = next(a for a in restrictions if "CQ7" in a["question_ids"])
    assert added["origin"] == "user_confirmed" and added["locked"]
    confirmed_answer = answer_mod.normalize_answer(None, terms, confirmed, questions)
    assert tools.tbox_guard(*compiler.compile_answer(confirmed_answer, base))["kind"] == "pass"

    denied = axioms.derive_axioms({"axioms": rows}, terms, atoms, questions,
                                  [{**decision[0], "choice": "deny"}])
    assert len([a for a in denied["axioms"] if a["kind"] == "restriction"]) == 6
    denied_rule = next(r for r in denied["rules"] if r["rule_id"] == pending["rule_id"])
    assert denied_rule["status"] == "decided" and denied_rule["decision"] == "deny"
    locked = axioms.mandatory_constraints(answer, [])
    assert any(item[0] == "restriction" for item in locked)
    assert axioms.constraints_preserved(locked, answer, [])
    from app.normalizers import normalize_correction
    corrected = normalize_correction({}, terms, answer, questions)
    assert corrected["restrictions"] == answer["restrictions"]


def test_evidence_uses_atom_text_and_review_context():
    questions = _question("订单必须产生至少一个排产任务，并且每个排产任务必须关联设备")
    atoms = [
        {"id": "CQ1_a", "cq_id": "CQ1", "text": "订单必须产生至少一个排产任务", "question_type": "domain"},
        {"id": "CQ1_b", "cq_id": "CQ1", "text": "每个排产任务必须关联设备", "question_type": "domain"},
    ]
    terms = {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "sources": ["CQ1_a"], "question_ids": ["CQ1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "sources": ["CQ1_a"], "question_ids": ["CQ1"]},
            {"local_name": "Device", "label": "设备", "aliases": [], "sources": ["CQ1_b"], "question_ids": ["CQ1"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": [], "domain": "Order",
             "range": "SchedTask", "sources": ["CQ1_a"], "question_ids": ["CQ1"]},
            {"local_name": "relates", "label": "关联", "aliases": [], "domain": "SchedTask",
             "range": "Device", "sources": ["CQ1_b"], "question_ids": ["CQ1"]},
        ],
        "data_properties": [],
    }
    raw = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "SchedTask", "predicate": "relates",
         "object": "Device", "sources": ["CQ1_b"]},
    ]}
    derived = axioms.derive_axioms(raw, terms, atoms, questions)
    by_predicate = {a["predicate"]: a for a in derived["axioms"]}
    assert by_predicate["produces"]["cardinality"] == "required"
    assert by_predicate["relates"]["cardinality"] == "required"
    assert not any(r["kind"] == "cardinality" for r in derived["rules"])

    # 用户已确认事实可作为证据，并标记为 user_confirmed
    q = _question("订单和排产任务是什么关系？")
    atom = {"id": "CQ1_a", "cq_id": "CQ1", "text": q[0]["text"], "question_type": "domain"}
    review_context = {"CQ1": ["订单必须产生至少一个排产任务", "订单最多产生一个排产任务"]}
    confirmed_terms = {
        "classes": terms["classes"][:2], "object_properties": terms["object_properties"][:1],
        "data_properties": [],
    }
    raw2 = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "operator": "max", "value": 1, "sources": ["CQ1_a"]},
    ]}
    confirmed = axioms.derive_axioms(raw2, confirmed_terms, [atom], q, [], review_context)
    relation = next(a for a in confirmed["axioms"] if a["kind"] == "object_property")
    restriction = next(a for a in confirmed["axioms"] if a["kind"] == "restriction")
    assert relation["cardinality"] == "required" and relation["origin"] == "user_confirmed"
    assert relation.get("max_cardinality") == 1 and relation.get("upper_origin") == "user_confirmed"
    assert restriction["origin"] == "user_confirmed" and restriction["locked"]
    assert not confirmed["rules"]


def test_refined_terms_dedupe_and_source_validation():
    atoms = [
        {"id": "CQ1_a", "cq_id": "CQ1", "text": "订单产生排产任务", "question_type": "domain"},
        {"id": "CQ1_b", "cq_id": "CQ1", "text": "排产任务关联设备", "question_type": "domain"},
    ]
    raw = {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": ["采购单"], "sources": ["CQ1_a"]},
            {"local_name": "Order", "label": "订单", "aliases": ["订单"], "sources": ["CQ1_b"]},
            {"local_name": "Task", "label": "排产任务", "sources": ["CQ1_a"]},
            {"local_name": "Device", "label": "设备", "sources": ["ghost", "CQ1_b"]},
        ],
        "object_properties": [
            {"local_name": "produces", "label": "产生", "aliases": ["生产"], "domain": "Order",
             "range": "排产任务", "sources": ["CQ1"]},
            {"local_name": "produces", "label": "产生", "aliases": ["产出"], "domain": "订单",
             "range": "Task", "sources": ["CQ1_b"]},
        ],
        "data_properties": [],
    }
    terms = rules.normalize_refined_terms(raw, atoms)
    assert len(terms["classes"]) == 3
    order = next(c for c in terms["classes"] if c["label"] == "订单")
    assert order["sources"] == ["CQ1_a", "CQ1_b"]
    assert order["aliases"] == ["采购单"]
    assert order["question_ids"] == ["CQ1"]
    assert len(terms["object_properties"]) == 1
    prop = terms["object_properties"][0]
    assert prop["sources"] == ["CQ1_a", "CQ1_b"]
    assert prop["aliases"] == ["生产", "产出"]
    assert prop["question_ids"] == ["CQ1"]
    assert any("ghost" in warning for warning in terms["source_warnings"])

    from app import normalizers
    candidates = [{"name": "订单", "kind": "class", "from": "CQ1_a"}]
    identified = normalizers.normalize_identification({"terms": [
        {"name": "订单", "kind": "Class", "from": "CQ1_a"},
        {"name": "订单", "kind": "class", "from": "CQ1_a"},
    ]}, candidates, ["CQ1_a", "CQ1_b"])
    assert identified["terms"] == [{
        "name": "订单", "kind": "class", "from": "CQ1_a",
        "domain": "", "range": "", "rationale": "",
    }]


def test_restriction_operator_chinese_phrases_and_parallel_restrictions():
    assert rules.normalize_restriction_operator("最多只能") == "max"
    assert rules.normalize_restriction_operator("至多只能产生一个") == "max"
    assert rules.normalize_restriction_operator("不超过两个") == "max"
    assert rules.normalize_restriction_operator("不多于2个") == "max"
    assert rules.normalize_restriction_operator("只能一个") == "only"

    questions = _question("订单至少产生两个排产任务", qid="CQ1") + _question("订单最多产生一个排产任务", qid="CQ2")
    atoms = [
        {"id": "CQ1_a", "cq_id": "CQ1", "text": "订单至少产生两个排产任务", "question_type": "domain"},
        {"id": "CQ2_a", "cq_id": "CQ2", "text": "订单最多产生一个排产任务", "question_type": "domain"},
    ]
    terms = {
        "classes": _terms()["classes"], "object_properties": _terms()["object_properties"],
        "data_properties": [],
    }
    raw = {"axioms": [
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "min", "value": 2, "sources": ["CQ1_a"]},
        {"kind": "restriction", "subject": "Order", "predicate": "produces", "object": "SchedTask",
         "operator": "max", "value": 1, "sources": ["CQ2_a"]},
    ]}
    derived = axioms.derive_axioms(raw, terms, atoms, questions)
    restrictions = [a for a in derived["axioms"] if a["kind"] == "restriction"]
    assert len(restrictions) == 2
    assert {(a["operator"], a["value"]) for a in restrictions} == {("min", 2), ("max", 1)}
    assert "conflicts" not in derived
    assert not any(r.get("conflict_reason") for r in derived["rules"])


def test_duplicate_required_relations_preserve_upper_bound():
    questions = _question("订单必须产生排产任务", qid="CQ1") + _question(
        "订单必须最多产生一个排产任务", qid="CQ2")
    atoms = [
        {"id": "CQ1_a", "cq_id": "CQ1", "text": "订单必须产生排产任务", "question_type": "domain"},
        {"id": "CQ2_a", "cq_id": "CQ2", "text": "订单必须最多产生一个排产任务", "question_type": "domain"},
    ]
    terms = {
        "classes": _terms()["classes"], "object_properties": _terms()["object_properties"],
        "data_properties": [],
    }
    raw = {"axioms": [
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["CQ1_a"]},
        {"kind": "object_property", "subject": "Order", "predicate": "produces",
         "object": "SchedTask", "sources": ["CQ2_a"]},
    ]}
    derived = axioms.derive_axioms(raw, terms, atoms, questions)
    relation, = [a for a in derived["axioms"] if a["kind"] == "object_property"]
    assert relation["cardinality"] == "required"
    assert relation.get("max_cardinality") == 1
    assert relation["sources"] == ["CQ1_a", "CQ2_a"]


def test_non_relation_axioms_infer_or_reject_missing_sources():
    questions = _question("订单必须产生排产任务", qid="CQ1") + _question("设备属于订单", qid="CQ2")
    atoms = [
        {"id": "CQ1_a", "cq_id": "CQ1", "text": "订单必须产生排产任务", "question_type": "domain"},
        {"id": "CQ2_a", "cq_id": "CQ2", "text": "设备属于订单", "question_type": "domain"},
    ]
    terms = {
        "classes": [
            {"local_name": "Order", "label": "订单", "aliases": [], "sources": ["CQ1_a"], "question_ids": ["CQ1"]},
            {"local_name": "SchedTask", "label": "排产任务", "aliases": [], "sources": ["CQ1_a"], "question_ids": ["CQ1"]},
            {"local_name": "Device", "label": "设备", "aliases": [], "sources": ["CQ2_a"], "question_ids": ["CQ2"]},
        ],
        "object_properties": [], "data_properties": [],
    }
    raw = {"axioms": [{"kind": "subclass", "subject": "SchedTask", "object": "Order"}]}
    inferred = axioms.derive_axioms(raw, terms, atoms, questions)
    subclass, = inferred["axioms"]
    assert subclass["question_ids"] == ["CQ1"] and subclass["sources"] == ["CQ1_a"]

    terms["classes"][0]["question_ids"] = ["CQ1", "CQ2"]
    terms["classes"][1]["question_ids"] = ["CQ1", "CQ2"]
    ambiguous = axioms.derive_axioms(raw, terms, atoms, questions)
    assert not ambiguous["axioms"]
    assert ambiguous["discarded"][0]["reason"] == "ambiguous_source"

    terms["classes"][0]["question_ids"] = []
    terms["classes"][0]["sources"] = []
    terms["classes"][1]["question_ids"] = []
    terms["classes"][1]["sources"] = []
    missing = axioms.derive_axioms(raw, terms, atoms, questions)
    assert not missing["axioms"]
    assert missing["discarded"][0]["reason"] == "missing_source"
    assert [row["reason"] for row in axioms.repair_issues(missing)] == ["missing_source"]


def test_review_pending_excludes_excluded_rule_status():
    rule = {"status": "excluded", "priority": "required", "decision": None}
    assert contract.review_pending(rule) is False
    assert contract.review_pending({"status": "pending", "priority": "required", "decision": None}) is True

