"""行为与引擎一对一；允许目标尚未填写的编辑草稿。"""
from errors import ConflictError, InvalidInputError
from schemas import BehaviorItem, DataEngineItem
from services import load_ontology_data, save_ontology_data
from services.mapping_sanitize import sanitize_mapping
from services.entity_crud import ensure_unique, find_index
from services.ontology_versions import serialized_ontology_io


@serialized_ontology_io
def save_binding(scenario: str, ontology: str, item: DataEngineItem, original: str | None = None) -> None:
    data = load_ontology_data(scenario, ontology)
    engines = data.data_engines
    index = find_index(engines, original, "数据引擎") if original is not None else None
    if not item.name.strip() or not item.behavior_name.strip():
        raise InvalidInputError("数据引擎和行为名称不能为空")
    ensure_unique(engines, item.name, "数据引擎", exclude_name=original)
    if not any(b.name == item.behavior_name for b in data.behaviors):
        raise InvalidInputError(f"绑定行为不存在：{item.behavior_name}")
    for i, engine in enumerate(engines):
        if i != index and engine.behavior_name == item.behavior_name:
            raise ConflictError(f"行为「{item.behavior_name}」已绑定数据引擎「{engine.name}」")
    if index is None:
        engines.append(item)
    else:
        engines[index] = item
    save_ontology_data(scenario, ontology, data)


@serialized_ontology_io
def remove_binding(scenario: str, ontology: str, name: str) -> None:
    data = load_ontology_data(scenario, ontology)
    index = find_index(data.data_engines, name, "数据引擎")
    if sum(e.name == name for e in data.data_engines) != 1:
        raise ConflictError(f"存在同名引擎，不能按名称移除：{name}")
    data.data_engines.pop(index)
    save_ontology_data(scenario, ontology, data)


@serialized_ontology_io
def apply_analysis(scenario: str, ontology: str, expected_engine: DataEngineItem,
                   expected_behavior: BehaviorItem, result: dict, fields) -> dict:
    """模型调用期间不持锁。仅在行为与目标没有被并发修改时合并映射字段。"""
    if isinstance(result, dict) and result.get("status") == "error":
        return result
    keys = ("input_mapping", "output_mapping")
    issues = result.get("issues", []) if isinstance(result, dict) else None
    if (not isinstance(result, dict) or result.get("status", "ok") not in ("ok", "warning")
            or not isinstance(issues, list) or any(not isinstance(issue, str) for issue in issues)
            or any(not isinstance(result.get(key), dict) or
                   any(not isinstance(v, str) for v in result[key].values()) for key in keys)):
        return {"status": "error", "message": "智能映射结果不完整，已保留原映射", "issues": []}
    data = load_ontology_data(scenario, ontology)
    bound = [e for e in data.data_engines if e.behavior_name == expected_behavior.name]
    if bound != [expected_engine] or expected_behavior not in data.behaviors:
        raise ConflictError("分析期间行为或映射已变化，请刷新后重新分析")
    engine = bound[0]
    engine.input_mapping, incoming = sanitize_mapping(
        result["input_mapping"], fields.onto_input_fields, fields.target_input_fields)
    engine.output_mapping, outgoing = sanitize_mapping(
        result["output_mapping"], fields.onto_output_fields, fields.target_output_fields)
    save_ontology_data(scenario, ontology, data)
    return {**result, "input_mapping": engine.input_mapping, "output_mapping": engine.output_mapping,
            "issues": issues + incoming + outgoing,
            "status": "warning" if incoming or outgoing else result.get("status", "ok")}
