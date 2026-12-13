"""生成结果（需求分片 YAML）的语义校验闸（业务层）。

分层（章程 II）：本模块只依赖 ``schemas`` / ``errors`` / 同包业务模块，不 import fastapi。

为什么需要这一层：``POST /api/threads/{id}/generate-ontology`` 只做 Pydantic 结构校验，
``OntologyData`` 的值域归一又是**静默**的（非法 ``op_type`` → 空串 → 运行期按 query 处理）。
提示词是模型输出的第一道防线，但不具强制力；缺了这一层，违反提示词的产物会先被写进
线程分片，直到用户在设计面保存时才 400，甚至带着错误语义进入部署。

与保存期校验的分工：
- **保存期**（``routers/*`` + ``services/validators.py``）保留「治理不追溯存量」的宽松口径；
- **本闸只服务 AI 生成**，按提示词的硬约束从严（如对象关系必须填关联概念属性、
  函数 ``code_file`` 必须固定、VALIDATION 必须含 pass/reason），因此不能直接复用为保存校验。

校验项一次性收集后统一抛 ``InvalidInputError``（→ 400），避免模型改一处错一处。
"""

from errors import InvalidInputError
from schemas import OntologyData
from services.behavior_response import validate_behavior_response
from services.function_catalog import read_common_functions
from services.inheritance import effective_map
from services.validators import (
    validate_behavior_status,
    validate_concept_relation,
    validate_link_attributes,
    validate_op_type,
    validate_object_relation,
    validate_related_functions,
    validate_restrictions,
    validate_status_attribute,
    validate_sub_class_of,
)

#: ``relation_type`` 与基数的自洽要求（基数 → 必选项；``N:M`` 不附加必选项）
CARDINALITY_TYPES = {
    "N:1": {"Functional"},
    "1:N": {"InverseFunctional"},
    "1:1": {"Functional", "InverseFunctional"},
    "N:M": set(),
}

#: 一次最多回报的问题条数（再多的噪声对模型没有增量信息）
MAX_REPORTED = 8


def _names(data: OntologyData) -> set[str]:
    return {c.name for c in data.concepts if c.name}


def _check(errors: list[str], fn, *args, **kwargs) -> None:
    """执行单项校验，捕获 ``InvalidInputError`` 收集文案（不中断后续检查）。"""
    try:
        fn(*args, **kwargs)
    except InvalidInputError as e:
        errors.append(str(e))


def _check_concepts(data: OntologyData, errors: list[str]) -> None:
    seen: set[str] = set()
    effective = effective_map(data.concepts)
    for concept in data.concepts:
        if not concept.name:
            errors.append("概念缺少 name")
            continue
        if concept.name in seen:
            errors.append(f"概念名重复: {concept.name}")
        seen.add(concept.name)

        _check(errors, validate_status_attribute, concept.attributes)
        _check(errors, validate_sub_class_of, concept, data)
        _check(errors, validate_restrictions, concept, data)

        parent = (concept.sub_class_of or "").strip()
        if parent:
            own = {a.name for a in concept.attributes}
            inherited = {ra.attribute.name for ra in effective.get(parent, [])}
            duplicated = sorted(own & inherited)
            if duplicated:
                errors.append(
                    f"子概念 {concept.name} 重复声明了父概念 {parent} 的属性：{'、'.join(duplicated)}"
                    "（需收窄时只能写 attribute_restrictions）"
                )

        if concept.instance_label:
            target = next((ra for ra in effective.get(concept.name, [])
                           if ra.attribute.name == concept.instance_label), None)
            if target is None:
                errors.append(
                    f"概念 {concept.name} 的 instance_label「{concept.instance_label}」"
                    "不是该概念已定义的属性"
                )
            elif (target.attribute.type or "") != "string":
                errors.append(
                    f"概念 {concept.name} 的 instance_label「{concept.instance_label}」"
                    f"类型为 {target.attribute.type or '空'}，实例标签必须是文本（string）属性"
                )


def _check_concept_relations(data: OntologyData, errors: list[str]) -> None:
    for relation in data.concept_relations:
        _check(errors, validate_concept_relation, relation, data, exclude_name=relation.name)
        if relation.relation_type != "SubClassOf":
            continue
        if not (relation.source_attr and relation.target_attr):
            errors.append(
                f"概念关系 {relation.name}：SubClassOf 条目只在需要登记关联概念属性时才输出，"
                "此处两端属性未填——纯继承请只写 concepts[].sub_class_of"
            )
        expected = f"{relation.source}SubClassOf{relation.target}"
        if relation.name != expected:
            errors.append(f"概念关系 {relation.name}：SubClassOf 的 name 必须固定为 {expected}")


def _check_object_relations(data: OntologyData, errors: list[str]) -> None:
    for relation in data.object_relations:
        _check(errors, validate_object_relation, relation, data)
        if not (relation.source_attr and relation.target_attr):
            errors.append(
                f"对象关系 {relation.name}：必须同时填写 source_attr / target_attr"
                "（留空会导致实例图无法沿该关系展开）"
            )
            continue
        _check(
            errors,
            validate_link_attributes,
            data,
            relation.source,
            relation.target,
            relation.source_attr,
            relation.target_attr,
            "对象关系",
        )
        required = CARDINALITY_TYPES.get(relation.cardinality or "")
        if required is None:
            errors.append(
                f"对象关系 {relation.name}：基数「{relation.cardinality}」非法"
                "（只能为 1:N / N:1 / N:M / 1:1）"
            )
        elif not required.issubset(set(relation.relation_type or [])):
            errors.append(
                f"对象关系 {relation.name}：基数 {relation.cardinality} 与 relation_type 不自洽，"
                f"应包含 {'、'.join(sorted(required)) or '（不附加类型）'}"
            )
        if {"Symmetric", "Asymmetric"}.issubset(set(relation.relation_type or [])):
            errors.append(f"对象关系 {relation.name}：Symmetric 与 Asymmetric 不得同选")


def _check_behaviors(data: OntologyData, errors: list[str]) -> None:
    concept_names = _names(data)
    effective = effective_map(data.concepts)
    for behavior in data.behaviors:
        if not behavior.related_concept:
            errors.append(f"行为 {behavior.name}：缺少关联概念（related_concept）")
        elif behavior.related_concept not in concept_names:
            errors.append(f"行为 {behavior.name}：关联概念不存在 {behavior.related_concept}")
        _check(errors, validate_behavior_status, behavior, data)
        _check(errors, validate_op_type, behavior)
        _check(errors, validate_behavior_response, behavior)

        attrs = {
            ra.attribute.name: (ra.attribute.type or "")
            for ra in effective.get(behavior.related_concept, [])
        }
        required_count = 0
        for param_name, spec in (behavior.params or {}).items():
            if param_name not in attrs:
                errors.append(
                    f"行为 {behavior.name}：参数「{param_name}」不是概念 {behavior.related_concept} 的属性"
                )
                continue
            if isinstance(spec, dict):
                if bool(spec.get("required")):
                    required_count += 1
                declared = str(spec.get("type") or "")
                if declared and attrs[param_name] and declared != attrs[param_name]:
                    errors.append(
                        f"行为 {behavior.name}：参数「{param_name}」类型为 {declared}，"
                        f"与概念属性类型 {attrs[param_name]} 不一致"
                    )
        if behavior.op_type == "query" and required_count == 0:
            errors.append(f"行为 {behavior.name}：query 行为至少要有一个 required 参数")


def _check_response_spec(function_name: str, spec, path: str, errors: list[str]) -> None:
    """单个字段声明必须有 type / title，并向下递归 properties 与 items。"""
    if not isinstance(spec, dict):
        errors.append(f"函数 {function_name}：{path} 必须用对象描述（含 type 与 title）")
        return
    if "type" not in spec:
        errors.append(f"函数 {function_name}：{path} 缺少 type")
    if "title" not in spec:
        errors.append(f"函数 {function_name}：{path} 缺少 title")
    properties = spec.get("properties")
    if isinstance(properties, dict):
        for key, child in properties.items():
            _check_response_spec(function_name, child, f"{path}.{key}", errors)
    items = spec.get("items")
    if isinstance(items, dict):
        _check_response_spec(function_name, items, f"{path}.items", errors)


def _check_function_response(function_name: str, response: dict, errors: list[str]) -> None:
    """``response`` 是「字段名 → 字段声明」的映射，逐字段检查。"""
    for field_name, spec in (response or {}).items():
        _check_response_spec(function_name, spec, str(field_name), errors)


def _check_functions(data: OntologyData, errors: list[str]) -> None:
    concept_names = _names(data)
    seen: set[str] = set()
    for function in data.functions:
        if not function.name:
            errors.append("函数缺少 name")
            continue
        if function.name in seen:
            errors.append(f"函数名重复: {function.name}")
        seen.add(function.name)

        if not function.related_concepts:
            errors.append(f"函数 {function.name}：related_concepts 不得为空")
        for name in function.related_concepts or []:
            if name not in concept_names:
                errors.append(f"函数 {function.name}：关联概念不存在 {name}")

        expected_code = f"functions/{function.name}.py"
        if function.code_file != expected_code:
            errors.append(f"函数 {function.name}：code_file 必须为 {expected_code}")

        _check_function_response(function.name, function.response or {}, errors)

        has_pass = "pass" in (function.response or {})
        has_reason = "reason" in (function.response or {})
        if function.type == "VALIDATION":
            if not has_pass or not has_reason:
                errors.append(f"函数 {function.name}：VALIDATION 型必须返回 pass 与 reason")
        elif has_pass or has_reason:
            errors.append(
                f"函数 {function.name}：pass / reason 只允许 VALIDATION 型函数使用"
            )


def _check_rules(data: OntologyData, errors: list[str]) -> None:
    behaviors = {b.name for b in data.behaviors if b.name}
    query_behaviors = {b.name for b in data.behaviors if b.name and b.op_type == "query"}
    common = {str(cf.get("name")) for cf in read_common_functions() if isinstance(cf, dict)}
    available = {f.name for f in data.functions if f.name} | common

    for rule in data.rules:
        if not rule.behavior:
            errors.append(f"规则 {rule.name}：缺少绑定行为（behavior）")
        elif rule.behavior not in behaviors:
            errors.append(f"规则 {rule.name}：绑定行为不存在 {rule.behavior}")

        if not rule.related_functions:
            errors.append(f"规则 {rule.name}：必须至少关联一个函数（本体函数或公共函数）")
        _check(errors, validate_related_functions, rule, data, extra_available=common)
        for name in rule.related_functions or []:
            if name not in available:
                errors.append(f"规则 {rule.name}：关联函数不存在 {name}")

        if rule.position != "前置":
            errors.append(f"规则 {rule.name}：position 只能填「前置」（当前「{rule.position}」）")
        if not rule.name.replace("_", "").isalnum() or "_" in rule.name:
            errors.append(f"规则 {rule.name}：规则名只能用字母与数字（大驼峰）")
        for name in rule.data_supplements or []:
            if name not in query_behaviors:
                errors.append(f"规则 {rule.name}：data_supplements 只能引用 query 行为，{name} 不满足")


def validate_generated_ontology(data: OntologyData) -> None:
    """校验 AI 生成的需求分片；不通过时抛 ``InvalidInputError``（→ 400）。

    逐节检查，全部问题一次性回报（最多 ``MAX_REPORTED`` 条）。
    """
    errors: list[str] = []
    _check_concepts(data, errors)
    _check_concept_relations(data, errors)
    _check_object_relations(data, errors)
    _check_behaviors(data, errors)
    _check_functions(data, errors)
    _check_rules(data, errors)
    if not errors:
        return
    detail = "；".join(errors[:MAX_REPORTED])
    more = "" if len(errors) <= MAX_REPORTED else f"（另有 {len(errors) - MAX_REPORTED} 处未列出）"
    raise InvalidInputError(f"生成结果未通过语义校验：{detail}{more}")
