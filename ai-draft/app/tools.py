"""六项本地检查适配器：结构化判定 + 本地断网执行（默认 stdio 子进程，OOPS 可走隔离执行单元）。

约束（方案 §4 / §7）：
- 只允许本地引擎，禁止旧联网 CLI 与公网回退；
- 工具异常/不可用/联网尝试 → 记录未验证（kind=error），绝不触发模型修正；
- OOPS! 规则白名单在执行前拒绝；空集合不得触发全量扫描；
- 返回判定只使用 kind/code 等结构化字段，core 与报告不得读取中文文案做判断。
"""
from __future__ import annotations

import json
import re
import subprocess

from defusedxml import ElementTree
from rdflib import BNode, Graph, Literal, OWL, RDF, RDFS, URIRef
from rdflib.compare import isomorphic
from rdflib.namespace import SKOS, XSD

import contract

from . import config
from .coverage import diagnostic_lines, diagnostic_parts, evaluate_coverage
from .rules import OBJECT_CHARACTERISTICS, XSD_PREFIX

DC_SOURCE = URIRef("http://purl.org/dc/elements/1.1/source")
VAEM_RATIONALE = URIRef("http://www.linkedmodel.org/schema/vaem#rationale")
CHARACTERISTIC_TYPES = {OWL[name] for name in OBJECT_CHARACTERISTICS}
RESTRICTION_PREDICATES = {
    OWL.onProperty, OWL.someValuesFrom, OWL.allValuesFrom,
    OWL.minCardinality, OWL.maxCardinality, OWL.cardinality,
    OWL.minQualifiedCardinality, OWL.maxQualifiedCardinality, OWL.qualifiedCardinality,
    OWL.onClass, OWL.onDataRange,
}
ALLOWED_TYPES = {OWL.Ontology, OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty,
                 OWL.AnnotationProperty, OWL.Restriction} | CHARACTERISTIC_TYPES
ALLOWED_PREDICATES = {RDF.type, RDFS.label, RDFS.comment, RDFS.subClassOf, RDFS.domain, RDFS.range,
                      SKOS.altLabel, DC_SOURCE, VAEM_RATIONALE,
                      OWL.disjointWith, OWL.equivalentClass, RDFS.subPropertyOf, OWL.inverseOf,
                      *RESTRICTION_PREDICATES}


def check(tool: str, kind: str, code: str, summary: str, detail: str = "",
          data: dict | None = None) -> dict:
    return {"tool": tool, "kind": kind, "code": code, "summary": summary,
            "detail": detail[:2000], "data": data or {}}


def _clip(text: str, limit: int = 600) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


# ─── 1) 语法检查 ─────────────────────────────────────────────────────────────

def syntax_check(xml: str, ttl: str) -> dict:
    try:
        root = ElementTree.fromstring(xml, forbid_dtd=True)
        if root.tag != f"{{{RDF}}}RDF":
            return check("syntax_check", "fail", "syntax_error", "RDF/XML 根元素不是 rdf:RDF")
        graph_xml = Graph().parse(data=xml, format="xml")
    except Exception as error:
        return check("syntax_check", "fail", "syntax_error", "RDF/XML 无法解析",
                     _clip(str(error)))
    if len(graph_xml) == 0:
        return check("syntax_check", "fail", "syntax_error", "RDF/XML 解析成功但三元组数量为 0（无有效内容）")
    if any(graph_xml.triples((None, OWL.imports, None))):
        return check("syntax_check", "fail", "import_forbidden", "文件包含 owl:imports 外部依赖")
    try:
        graph_ttl = Graph().parse(data=ttl, format="turtle")
    except Exception as error:
        return check("syntax_check", "fail", "syntax_error", "Turtle 无法解析", _clip(str(error)))
    if not isomorphic(graph_xml, graph_ttl):
        return check("syntax_check", "fail", "graph_not_equivalent",
                     "RDF/XML 与 Turtle 图不等价",
                     f"RDF/XML {len(graph_xml)} 条三元组，Turtle {len(graph_ttl)} 条三元组")
    return check("syntax_check", "pass", "passed",
                 f"两种格式均可解析且图等价（{len(graph_xml)} 条三元组）",
                 data={"triples": len(graph_xml)})


# ─── 2) TBox 闸门（允许公理 / 零个体 / 结构 / 图等价）────────────────────────

def tbox_guard(xml: str, ttl: str) -> dict:
    try:
        ElementTree.fromstring(xml, forbid_dtd=True)
        graph = Graph().parse(data=xml, format="xml")
    except Exception as error:
        return check("tbox_guard", "fail", "syntax_error", "最终文件无法解析", _clip(str(error)))
    try:
        ttl_graph = Graph().parse(data=ttl, format="turtle")
    except Exception as error:
        return check("tbox_guard", "fail", "syntax_error", "Turtle 无法解析", _clip(str(error)))
    if not isomorphic(graph, ttl_graph):
        return check("tbox_guard", "fail", "graph_not_equivalent", "OWL 与 TTL 图不等价")

    declared_classes = {s for s in graph.subjects(RDF.type, OWL.Class) if isinstance(s, URIRef)}
    declared_obj = {s for s in graph.subjects(RDF.type, OWL.ObjectProperty) if isinstance(s, URIRef)}
    declared_data = {s for s in graph.subjects(RDF.type, OWL.DatatypeProperty) if isinstance(s, URIRef)}
    declared_ann = {s for s in graph.subjects(RDF.type, OWL.AnnotationProperty) if isinstance(s, URIRef)}
    declared = declared_classes | declared_obj | declared_data | declared_ann
    problems: list[tuple[str, str]] = []

    for subject, predicate, obj in graph:
        if predicate == OWL.imports:
            problems.append(("import_forbidden", f"禁止导入：{obj}"))
            continue
        if predicate == OWL.sameAs or predicate == OWL.differentFrom:
            problems.append(("individual_forbidden", f"禁止的个体断言：{predicate}"))
            continue
        if predicate == RDF.type:
            if obj == OWL.NamedIndividual:
                problems.append(("individual_forbidden", f"禁止 NamedIndividual：{subject}"))
            elif obj in CHARACTERISTIC_TYPES:
                if subject not in (declared_obj | declared_data):
                    problems.append(("undeclared_entity", f"属性特征引用了未声明属性：{_clip(str(subject), 120)}"))
                elif obj != OWL.FunctionalProperty and subject not in declared_obj:
                    problems.append(("axiom_not_allowed", "数据属性只能使用 FunctionalProperty"))
            elif obj not in ALLOWED_TYPES:
                problems.append(("individual_forbidden", f"不允许的类型断言：{subject} rdf:type {obj}"))
            continue
        if predicate not in ALLOWED_PREDICATES:
            problems.append(("axiom_not_allowed", f"不允许的公理谓词：{_clip(str(predicate), 120)}"))
            continue
        if isinstance(subject, BNode) and predicate not in RESTRICTION_PREDICATES:
            problems.append(("axiom_not_allowed", "匿名节点只允许用于 OWL 限制"))
    if not problems:
        allowed_nodes = {s for s in graph.subjects(RDF.type, OWL.Restriction)}
        for node in allowed_nodes:
            if not isinstance(node, BNode):
                problems.append(("axiom_not_allowed", f"owl:Restriction 必须是匿名限制：{node}"))
        for subject, predicate, obj in graph:
            if predicate == RDFS.subClassOf:
                if isinstance(obj, URIRef) and obj not in declared_classes:
                    problems.append(("undeclared_entity", f"父类未声明：{_clip(str(obj), 120)}"))
                if isinstance(obj, BNode) and obj not in allowed_nodes:
                    problems.append(("axiom_not_allowed", "subClassOf 指向非限制匿名节点"))
            elif predicate == RDFS.domain and isinstance(obj, URIRef) and obj not in declared_classes:
                problems.append(("undeclared_entity", f"定义域类未声明：{_clip(str(obj), 120)}"))
            elif predicate == RDFS.range and isinstance(obj, URIRef):
                is_xsd = str(obj).startswith(XSD_PREFIX)
                if not is_xsd and obj not in declared_classes:
                    problems.append(("undeclared_entity", f"值域类未声明：{_clip(str(obj), 120)}"))
            elif predicate == OWL.onProperty and obj not in (declared_obj | declared_data):
                problems.append(("undeclared_entity", f"限制引用了未声明属性：{_clip(str(obj), 120)}"))
            elif predicate in (OWL.disjointWith, OWL.equivalentClass):
                if subject not in declared_classes or obj not in declared_classes:
                    problems.append(("undeclared_entity", f"类公理引用了未声明类：{_clip(str(subject), 80)} / {_clip(str(obj), 80)}"))
            elif predicate == RDFS.subPropertyOf:
                if subject not in (declared_obj | declared_data) or obj not in (declared_obj | declared_data):
                    problems.append(("undeclared_entity", f"属性层级引用了未声明属性：{_clip(str(subject), 80)} / {_clip(str(obj), 80)}"))
            elif predicate == OWL.inverseOf:
                if subject not in declared_obj or obj not in declared_obj:
                    problems.append(("undeclared_entity", f"反向属性引用了未声明对象属性：{_clip(str(subject), 80)} / {_clip(str(obj), 80)}"))
            elif predicate in (OWL.someValuesFrom, OWL.allValuesFrom) and isinstance(obj, URIRef):
                prop = next(graph.objects(subject, OWL.onProperty), None)
                if prop in declared_data:
                    if not str(obj).startswith(XSD_PREFIX):
                        problems.append(("undeclared_entity", f"数据属性限制值域必须为 XSD 类型：{_clip(str(obj), 120)}"))
                elif obj not in declared_classes:
                    problems.append(("undeclared_entity", f"限制目标类未声明：{_clip(str(obj), 120)}"))
            elif predicate in (OWL.minCardinality, OWL.maxCardinality, OWL.cardinality,
                               OWL.minQualifiedCardinality, OWL.maxQualifiedCardinality,
                               OWL.qualifiedCardinality):
                if not isinstance(obj, Literal) or obj.datatype != XSD.nonNegativeInteger or not str(obj).isdigit():
                    problems.append(("axiom_not_allowed", "数量限制必须是非负整数"))
            elif predicate == OWL.onClass:
                if not isinstance(subject, BNode) or obj not in declared_classes:
                    problems.append(("undeclared_entity", f"限定基数目标类未声明：{_clip(str(obj), 120)}"))
            elif predicate == OWL.onDataRange:
                if not isinstance(subject, BNode) or not str(obj).startswith(XSD_PREFIX):
                    problems.append(("undeclared_entity", f"限定基数数据范围必须为 XSD 类型：{_clip(str(obj), 120)}"))
            elif predicate == RDF.type and obj == OWL.Restriction and isinstance(subject, URIRef):
                problems.append(("axiom_not_allowed", "Restriction 不能是具名资源"))
        for node in allowed_nodes:
            if not isinstance(node, BNode):
                continue
            prop = next(graph.objects(node, OWL.onProperty), None)
            if prop is None:
                problems.append(("axiom_not_allowed", "Restriction 缺少 owl:onProperty"))
                continue
            if prop in declared_obj and (node, OWL.onDataRange, None) in graph:
                problems.append(("axiom_not_allowed", "对象属性限制不能使用 owl:onDataRange"))
            if prop in declared_data and (node, OWL.onClass, None) in graph:
                problems.append(("axiom_not_allowed", "数据属性限制不能使用 owl:onClass"))
            qualified = any((node, pred, None) in graph for pred in (
                OWL.minQualifiedCardinality, OWL.maxQualifiedCardinality, OWL.qualifiedCardinality))
            if qualified and prop in declared_obj and (node, OWL.onClass, None) not in graph:
                problems.append(("axiom_not_allowed", "对象属性限定基数缺少 owl:onClass"))
            if qualified and prop in declared_data and (node, OWL.onDataRange, None) not in graph:
                problems.append(("axiom_not_allowed", "数据属性限定基数缺少 owl:onDataRange"))
    # 悬空引用：属性必须声明定义域/值域，数据属性值域必须为 XSD 类型
    for prop in declared_obj:
        if (prop, RDFS.domain, None) not in graph or (prop, RDFS.range, None) not in graph:
            problems.append(("undeclared_entity", f"对象属性缺少 domain/range：{_clip(str(prop), 120)}"))
    for prop in declared_data:
        rng = next(graph.objects(prop, RDFS.range), None)
        if rng is None or not str(rng).startswith(XSD_PREFIX):
            problems.append(("undeclared_entity", f"数据属性值域必须为 XSD 类型：{_clip(str(prop), 120)}"))

    if problems:
        code = problems[0][0]
        detail = "\n".join(f"- {msg}" for _, msg in problems[:20])
        summary = {
            "individual_forbidden": "TBox 闸门未通过：包含禁止的个体或断言",
            "axiom_not_allowed": "TBox 闸门未通过：包含不允许的公理",
            "import_forbidden": "TBox 闸门未通过：包含外部导入",
            "undeclared_entity": "TBox 闸门未通过：存在未声明或悬空引用",
            "graph_not_equivalent": "TBox 闸门未通过：OWL 与 TTL 图不等价",
            "syntax_error": "TBox 闸门未通过：文件无法解析",
        }.get(code, "TBox 闸门未通过")
        return check("tbox_guard", "fail", code, summary, detail,
                     data={"problems": [{"code": c, "message": m} for c, m in problems[:20]]})
    return check("tbox_guard", "pass", "passed",
                 f"TBox 闸门通过：零个体 / 允许公理 / 图等价（{len(declared_classes)} 类 / "
                 f"{len(declared_obj)} 对象属性 / {len(declared_data)} 数据属性）",
                 data={"classes": len(declared_classes), "object_properties": len(declared_obj),
                       "data_properties": len(declared_data)})


# ─── 3) CQ 覆盖 ──────────────────────────────────────────────────────────────

def cq_coverage(xml: str, questions: list[dict], atoms: list[dict], terms: dict,
                identified: dict | None = None) -> dict:
    result = evaluate_coverage(xml, questions, atoms, terms, identified)
    if result.get("parse_error"):
        return check("cq_coverage", "error", "coverage_unevaluated", "最终文件无法解析，未评估覆盖",
                     data=result)
    total = result["total"]
    covered = result["covered"]
    missing = result["missing"]
    diagnostics = result.get("diagnostics") or {}
    notes = diagnostic_parts(diagnostics)
    data = {"coverage": result, "covered": covered, "missing": missing,
            "total": total, "diagnostics": diagnostics}
    if missing == 0:
        summary = f"CQ 覆盖 {covered}/{total}"
        if notes:
            summary += "（诊断：" + "；".join(notes) + "）"
        return check("cq_coverage", "pass", "passed", summary, data=data)
    detail_lines = []
    for qid, item in result["questions"].items():
        if item["state"] != "covered":
            detail_lines.append(f"{qid}（{item['state']}）：{item['summary']}")
    diag = diagnostic_lines(diagnostics)
    if diag:
        detail_lines.extend(["", "覆盖诊断："] + [f"- {line}" for line in diag])
    summary = f"CQ 覆盖 {covered}/{total}（未覆盖 {missing}）"
    if notes:
        summary += "（诊断：" + "；".join(notes) + "）"
    code = "coverage_incomplete" if covered > 0 else "coverage_missing"
    return check("cq_coverage", "fail", code, summary, "\n".join(detail_lines), data=data)


# ─── 4) OOPS! 断网容器（29 条白名单）────────────────────────────────────────


def validate_oops_rules(rules: list[int] | None) -> list[int]:
    """执行前校验白名单：空集合、P37/P39/P40/P41、未知编号一律拒绝。"""
    if not rules:
        raise ValueError("OOPS! 规则集合不能为空（禁止全量扫描）")
    result = []
    for rule in rules:
        if not isinstance(rule, int) or isinstance(rule, bool):
            raise ValueError("OOPS! 规则编号必须是整数")
        if rule in contract.OOPS_FORBIDDEN:
            raise ValueError(f"禁用的 OOPS! 规则：P{rule}")
        if rule not in contract.OOPS_ALLOWED:
            raise ValueError(f"未知的 OOPS! 规则：P{rule}")
        if rule not in result:
            result.append(rule)
    return result


def run_offline(image: str, xml: str, args: list[str], timeout: int | None = None):
    """在断网一次性容器内执行本地引擎（stdio 输入输出）。"""
    command = [
        config.DOCKER_BIN, "run", "--rm", "--pull=never", "-i", "--network=none",
        "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--memory=1536m", "--pids-limit=128",
        "--cpus=2", "--log-driver=none", image, *args,
    ]
    result = subprocess.run(command, input=xml.encode("utf-8"), capture_output=True,
                            timeout=timeout or config.TOOL_TIMEOUT)
    return result


def _run_oops(xml: str, rules: list[int]) -> dict:
    if config.OOPS_URL:
        import httpx
        response = httpx.post(f"{config.OOPS_URL}/scan", json={"xml": xml, "rules": rules},
                              timeout=config.TOOL_TIMEOUT, trust_env=False)
        if response.status_code >= 400:
            raise RuntimeError(f"OOPS 执行单元返回 HTTP {response.status_code}")
        data = response.json()
    else:
        result = run_offline(config.OOPS_IMAGE, xml, [str(rule) for rule in rules])
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode("utf-8", "ignore")[:300] or "OOPS 容器执行失败")
        data = json.loads(result.stdout.decode("utf-8"))
    if isinstance(data.get("report"), dict):
        report = data["report"]
        return {"checkers": data.get("checkers", []), "exceptions": report.get("exceptions", []),
                "pitfalls": report.get("pitfalls", {}), "numPitfalls": report.get("numPitfalls", 0)}
    return {
        "checkers": data.get("checkers", []), "exceptions": data.get("exceptions", []),
        "pitfalls": data.get("pitfalls", {}), "numPitfalls": data.get("numPitfalls", 0),
    }


def _oops_finding_fields(key, entry):
    """把 OOPS 报告的 pitfall 条目转成稳定结构；结构异常时抛出异常由调用方兜底为 tool_error。"""
    if not isinstance(entry, dict):
        raise ValueError("pitfall entry must be an object")
    info = entry.get("info") or {}
    if not isinstance(info, dict):
        raise ValueError("pitfall info must be an object")
    key_text = str(key)
    match = re.match(r"^P?(\d+)(?:-([A-Za-z0-9]+))?$", key_text)
    id_info = info.get("id") if isinstance(info.get("id"), dict) else {}
    numeral = id_info.get("numeral")
    if not isinstance(numeral, int) or isinstance(numeral, bool):
        numeral = int(match.group(1)) if match else None
    flavor = id_info.get("flavor") or (match.group(2) if match else None)
    rule = str(numeral) if numeral is not None else key_text
    code = f"P{numeral}" + (f"-{flavor}" if flavor else "") if numeral is not None else key_text
    importance = str(info.get("importance") or "").strip()
    title = str(info.get("title") or key_text)
    accomp = str(info.get("accomp") or info.get("explanation") or "").strip()
    resources = []
    for res in entry.get("resources") or []:
        if isinstance(res, dict):
            uri = str(res.get("uri") or "")
        else:
            uri = str(res or "")
        if uri:
            short = uri.split("#")[-1].split("/")[-1] or uri
            resources.append(short)
    return {
        "rule": rule, "code": code, "title": title, "importance": importance,
        "accomp": accomp, "resources": resources[:30],
    }


def oops_scan(xml: str, rules: list[int] | None = None) -> dict:
    try:
        clean = validate_oops_rules(list(config.OOPS_RULES if rules is None else rules))
    except ValueError as error:
        return check("oops_scan", "error", "rule_rejected", "OOPS! 规则被拒绝（未执行）", str(error))
    try:
        data = _run_oops(xml, clean)
    except Exception as error:  # 工具不可用/超时/响应异常：未验证，不触发模型修正
        return check("oops_scan", "error", "tool_unavailable",
                     "OOPS! 本地执行单元不可用，未执行（未验证）", _clip(str(error)))
    try:
        if not isinstance(data, dict):
            raise ValueError("OOPS payload must be an object")
        checkers = [int(c) for c in data.get("checkers") or []]
        exceptions = data.get("exceptions") or []
        pitfalls = data.get("pitfalls") if isinstance(data.get("pitfalls"), dict) else {}
        if sorted(checkers) != sorted(clean) or exceptions:
            return check("oops_scan", "error", "tool_error",
                         "OOPS! 返回的执行清单或异常不符合预期（未验证）",
                         _clip(f"checkers={checkers} exceptions={exceptions}"))
        findings = []
        for key, entries in pitfalls.items():
            if not isinstance(entries, list):
                raise ValueError("pitfall entries must be a list")
            for entry in entries or []:
                findings.append(_oops_finding_fields(key, entry))
    except Exception as error:
        return check("oops_scan", "error", "tool_error",
                     "OOPS! 返回的发现清单格式异常（未验证）", _clip(str(error)))

    def is_advisory(f: dict) -> bool:
        rule_text = str(f["rule"])
        return rule_text.isdigit() and int(rule_text) in contract.OOPS_ADVISORY_RULES

    def format_line(f: dict) -> str:
        level = f["importance"] or "UNKNOWN"
        if is_advisory(f):
            level += "→提示"
        line = f"- {f['code']} [{level}] {f['title']}"
        if f["accomp"]:
            line += f"（{f['accomp']}）"
        if f["resources"]:
            line += "：" + "、".join(f["resources"][:10])
        return line

    # 对齐 MASEO：Critical/Important 判失败并触发修正；按业务域降级的规则（P10）与其余级别仅记录不阻断。
    blocking = [f for f in findings
                if f["importance"].upper() in ("CRITICAL", "IMPORTANT") and not is_advisory(f)]
    data_out = {"rules": clean, "findings": findings, "count": len(findings), "blocking": len(blocking)}
    shown = blocking if blocking else findings

    if blocking:
        extra = f"，另有 {len(findings) - len(blocking)} 项一般提示未阻断" if len(findings) > len(blocking) else ""
        detail = "\n".join(format_line(f) for f in shown[:20])
        return check("oops_scan", "fail", "oops_pitfalls",
                     f"OOPS! {len(clean)} 条规则检出 {len(blocking)} 项严重陷阱（Critical/Important{extra}）",
                     detail, data=data_out)
    if findings:
        downgraded = sum(1 for f in findings if is_advisory(f))
        note = f"，其中 {downgraded} 项 Important 已按业务域降级" if downgraded else ""
        detail = "\n".join(format_line(f) for f in shown[:20])
        return check("oops_scan", "pass", "oops_findings",
                     f"OOPS! {len(clean)} 条规则检出 {len(findings)} 项提示（仅提示不阻断{note}）",
                     detail, data=data_out)
    return check("oops_scan", "pass", "passed",
                 f"OOPS! {len(clean)} 条白名单规则无发现", data=data_out)


# ─── 5) HermiT 一致性 / OWL 2 DL ─────────────────────────────────────────────

_STATUS_MAP = {
    "profile": ("fail", "dl_profile_violation", "HermiT 检查未通过：不满足 OWL 2 DL 结构限制"),
    "inconsistent": ("fail", "inconsistent", "HermiT 检查未通过：本体逻辑不一致"),
    "unsatisfiable": ("fail", "unsatisfiable", "HermiT 检查未通过：存在不可满足类"),
    "individual": ("fail", "individual_forbidden", "HermiT 检查未通过：包含个体或匿名个体"),
}
_UNSUPPORTED_DATATYPE_RE = re.compile(r"The datatype '([^']+)' is not part of the OWL 2 datatype map")


def hermit_consistency(xml: str, expectations: list[dict] | None = None,
                       timeout: float | None = None) -> dict:
    args = ["--hermit"]
    for item in expectations or []:
        args.extend([item["subject"], item["property"], item["object"]])
    try:
        result = run_offline(config.THEMIS_IMAGE, xml, args, timeout=timeout)
    except Exception as error:
        return check("hermit_consistency", "error", "tool_unavailable",
                     "HermiT 本地引擎不可用，未验证", _clip(str(error)))
    stderr = result.stderr.decode("utf-8", "ignore")
    if "External connection blocked" in stderr or "Unverified" in stderr:
        return check("hermit_consistency", "error", "offline_blocked",
                     "检测到联网尝试，已终止本次检查（未验证）", _clip(stderr))
    if result.returncode != 0:
        if "UnsupportedDatatypeException" in stderr:
            datatypes = list(dict.fromkeys(_UNSUPPORTED_DATATYPE_RE.findall(stderr)))
            detail = "\n".join(f"- 不支持的数据类型：{iri}" for iri in datatypes) or _clip(stderr)
            return check("hermit_consistency", "fail", "dl_profile_violation",
                         "HermiT 检查未通过：本体使用了 OWL 2 不支持的数据类型", detail,
                         data={"exception": "UnsupportedDatatypeException", "datatypes": datatypes})
        return check("hermit_consistency", "error", "tool_unavailable",
                     "HermiT 本地引擎执行失败，未验证", _clip(stderr or "非零退出"))
    try:
        data = json.loads(result.stdout.decode("utf-8"))
    except Exception:
        return check("hermit_consistency", "error", "tool_unavailable",
                     "HermiT 未返回有效结果（未验证）")
    status = data.get("status")
    if status in _STATUS_MAP:
        kind, code, summary = _STATUS_MAP[status]
        return check("hermit_consistency", kind, code, summary,
                     f"引擎状态：{status}", data={"status": status})
    if status != "ok":
        return check("hermit_consistency", "error", "tool_unavailable",
                     "HermiT 返回未知状态（未验证）", _clip(str(status)))
    expectations = expectations or []
    if expectations:
        flags = data.get("minimumOne")
        if not isinstance(flags, list) or len(flags) != len(expectations):
            return check("hermit_consistency", "error", "tool_unavailable",
                         "HermiT 未返回预期的强制关系判定（未验证）")
        mismatch = [exp for exp, flag in zip(expectations, flags)
                    if bool(flag) != bool(exp.get("expected", True))]
        if mismatch:
            detail = "\n".join(
                f"- 未蕴含强制关系：{_clip(item['subject'], 120)} ⊑ ∃{_clip(item['property'], 80)}.{_clip(item['object'], 120)}"
                for item in mismatch[:10])
            return check("hermit_consistency", "fail", "entailment_mismatch",
                         "HermiT 结构与一致性通过，但已确认的强制关系未被蕴含", detail,
                         data={"status": status, "mismatch": len(mismatch)})
    return check("hermit_consistency", "pass", "passed",
                 "HermiT：一致，无不可满足类" + ("，强制关系蕴含核对一致" if expectations else ""),
                 data={"status": status})


# ─── 6) Themis 本地服务端引擎 ────────────────────────────────────────────────


def _themis_verdicts(xml: str, expressions: list[str]) -> list[dict]:
    """批量执行；整批失败时逐条隔离，返回每条 {expression, verdict, error}。"""
    results: list[dict] = []
    try:
        result = run_offline(config.THEMIS_IMAGE, xml, expressions)
        if result.returncode in (125, 126, 127):
            raise OSError("离线容器或命令不可用")
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode("utf-8", "ignore")[:300])
        payload = json.loads(result.stdout.decode("utf-8"))
        if len(payload) != len(expressions):
            raise RuntimeError("返回数量不匹配")
        for expected, item in zip(expressions, payload):
            rows = item.get("Results") or []
            if item.get("Test") != expected or len(rows) != 1:
                raise RuntimeError("返回的测试表达式或判定数量不匹配")
            verdict = str(rows[0].get("Result") or "").strip()
            if verdict not in contract.THEMIS_VERDICTS:
                raise RuntimeError("返回未知判定")
            results.append({"expression": expected, "verdict": verdict, "error": None})
        return results
    except (OSError, subprocess.TimeoutExpired) as error:
        return [{"expression": expr, "verdict": None, "error": _clip(str(error), 200)} for expr in expressions]
    except Exception as error:
        if len(expressions) == 1:
            return [{"expression": expressions[0], "verdict": None, "error": _clip(str(error), 200)}]
        results = []
    for expression in expressions:
        try:
            result = run_offline(config.THEMIS_IMAGE, xml, [expression])
            if result.returncode != 0:
                raise RuntimeError(result.stderr.decode("utf-8", "ignore")[:200])
            payload = json.loads(result.stdout.decode("utf-8"))
            if len(payload) != 1 or payload[0].get("Test") != expression:
                raise RuntimeError("表达式不匹配")
            rows = payload[0].get("Results") or []
            verdict = str(rows[0].get("Result") or "").strip() if len(rows) == 1 else ""
            if verdict not in contract.THEMIS_VERDICTS:
                raise RuntimeError("未知判定")
            results.append({"expression": expression, "verdict": verdict, "error": None})
        except Exception as error:
            results.append({"expression": expression, "verdict": None, "error": _clip(str(error), 200)})
    return results


def themis_test(xml: str, tests: list[dict]) -> dict:
    if not config.THEMIS_ENABLED:
        return check("themis_test", "skipped", "skipped_disabled",
                     "Themis 本地引擎未启用（未验证）", data={"results": []})
    supported, unsupported = [], []
    for item in tests or []:
        expression = str(item.get("expression") or "").strip()
        if contract.themis_syntax_supported(expression):
            supported.append(item)
        else:
            unsupported.append(item)
    if not supported:
        results = [{
            "test_id": item.get("test_id"), "question_id": item.get("question_id"),
            "expression": item.get("expression", ""), "executed": False, "verdict": None,
            "outcome": "unsupported", "reason": "语法不在本地支持范围",
        } for item in unsupported]
        return check("themis_test", "skipped", "skipped_no_valid_tests",
                     "无有效测试表达式（语法不支持或未生成，未验证）",
                     "\n".join(f"- {item['expression']}：不支持" for item in results[:20]),
                     data={"results": results, "passed": 0, "total": len(results), "effective": 0})
    # 同一个图上的相同表达式执行一次，保留每题独立的测试记录。
    expressions = list(dict.fromkeys(str(item["expression"]).strip() for item in supported))
    verdict_map = {item["expression"]: item for item in _themis_verdicts(xml, expressions)}
    results = []
    for item in supported:
        expression = str(item["expression"]).strip()
        row = verdict_map.get(expression) or {"verdict": None, "error": "未返回判定"}
        verdict = row.get("verdict")
        if row.get("error"):
            outcome, reason = "error", row["error"]
        elif verdict == contract.THEMIS_PASSED:
            outcome, reason = "passed", ""
        elif verdict in ("Absent", "Conflict"):
            outcome, reason = "failed", f"引擎判定 {verdict}"
        elif verdict == "Undefined":
            outcome, reason = "failed", "引擎判定 Undefined（术语未定义或语法不支持）"
        else:
            outcome, reason = "error", "未知判定"
        results.append({
            "test_id": item.get("test_id"), "question_id": item.get("question_id"),
            "expression": expression, "executed": verdict is not None,
            "verdict": verdict, "outcome": outcome, "reason": reason,
        })
    for item in unsupported:
        results.append({
            "test_id": item.get("test_id"), "question_id": item.get("question_id"),
            "expression": item.get("expression", ""), "executed": False, "verdict": None,
            "outcome": "unsupported", "reason": "语法不在本地支持范围",
        })
    passed = sum(1 for r in results if r["outcome"] == "passed")
    failed = [r for r in results if r["outcome"] == "failed"]
    errored = [r for r in results if r["outcome"] == "error"]
    effective = sum(1 for r in results if r["executed"] and r["verdict"] in contract.THEMIS_VERDICTS)
    total = len(results)
    data = {"results": results, "passed": passed, "total": total, "effective": effective}
    if failed:
        detail = "\n".join(f"- {r['question_id']}: {r['expression']} -> {r['verdict']}（{r['reason']}）"
                           for r in failed[:20])
        if unsupported:
            detail += "\n语法不支持（未计通过）：" + "；".join(r["expression"] for r in unsupported[:10])
        return check("themis_test", "fail", "themis_failed",
                     f"Themis：{passed}/{total} 条测试通过", detail, data=data)
    if errored or effective == 0:
        reasons = []
        if errored:
            reasons.append(f"{len(errored)} 条执行异常")
        if effective == 0:
            reasons.append("无有效测试")
        return check("themis_test", "error" if errored else "skipped",
                     "tool_unavailable" if errored else "skipped_no_valid_tests",
                     f"Themis：{'，'.join(reasons)}（未验证）",
                     "\n".join(f"- {r['expression']}：{r['reason']}" for r in results if r["outcome"] != "passed")[:1200],
                     data=data)
    summary = f"Themis：{passed}/{total} 条测试通过"
    detail = ""
    if unsupported:
        summary = f"Themis：{passed}/{effective} 条可执行测试全部通过（{len(unsupported)} 条语法不支持已跳过）"
        detail = "\n".join(f"- {r['expression']}：语法不支持（未执行）"
                           for r in results if r["outcome"] == "unsupported")[:1200]
    return check("themis_test", "pass", "passed", summary, detail, data=data)
