"""概念引用的单一清单 —— 概念改名 / 删除只改这里，避免再次漏项。

引用点（2026-12-12 全量核对）：

- ``concepts[].sub_class_of``           → ``services/inheritance``（rename_parent_references / clear_parent_references）
- ``concept_relations[].source/target`` → ``services/concept_relations``（rename/remove_concept_references）
- ``object_relations[].source/target``  → 本模块
- ``behaviors[].related_concept``       → 本模块（删除时一并清空 from_status / to_status）
- ``functions[].related_concepts``      → 本模块

本模块只负责「内存内的引用改写」与「改写后的唯一性校验」，不负责落盘：
router 在 ``save_ontology_data`` 之前统一调用，异常时自然不落盘（等效回滚）。

2026-12-12 关系判重改为「源概念 + 关系名 + 目标概念」三元组后，概念改名会连带改变
关系的身份键，可能出现两条关系撞成同一三元组——``assert_unique_relation_keys``
负责在保存前拦下这种数据（不拦就会写出违反唯一性的文件）。
"""

from errors import ConflictError
from schemas import OntologyData
from services.concept_relations import DISJOINT_WITH, EQUIVALENT_CLASS
from services.entity_crud import relation_key

#: 关系节的中文标签（用于冲突提示）
RELATION_SECTIONS = (("object_relations", "对象关系"), ("concept_relations", "概念关系"))

#: 对称关系类型：同一无序概念对只允许登记一条（与 validators.validate_concept_relation 同口径）
SYMMETRIC_TYPES = (EQUIVALENT_CLASS, DISJOINT_WITH)


def rename_concept_refs(data: OntologyData, old_name: str, new_name: str) -> dict[str, int]:
    """概念改名 → 改写本模块负责的三类引用，返回受影响条数。

    ``functions[].related_concepts`` 改写后**去重保序**（同一概念历史上可能被重复声明）。
    """
    stats = {"object_relations": 0, "behaviors": 0, "functions": 0}

    for rel in data.object_relations:
        touched = False
        if rel.source == old_name:
            rel.source = new_name
            touched = True
        if rel.target == old_name:
            rel.target = new_name
            touched = True
        if touched:
            stats["object_relations"] += 1

    for behavior in data.behaviors:
        if behavior.related_concept == old_name:
            behavior.related_concept = new_name
            stats["behaviors"] += 1

    for function in data.functions:
        related = list(function.related_concepts or [])
        if old_name not in related:
            continue
        seen: set[str] = set()
        deduped: list[str] = []
        for concept_name in related:
            mapped = new_name if concept_name == old_name else concept_name
            if mapped in seen:
                continue
            seen.add(mapped)
            deduped.append(mapped)
        function.related_concepts = deduped
        stats["functions"] += 1

    return stats


def remove_concept_refs(data: OntologyData, concept_name: str) -> dict[str, int]:
    """概念删除 → 清理本模块负责的三类引用，返回被连带删除/清理的条数。"""
    before_relations = len(data.object_relations)
    data.object_relations = [
        rel for rel in data.object_relations
        if rel.source != concept_name and rel.target != concept_name
    ]
    stats = {
        "object_relations": before_relations - len(data.object_relations),
        "behaviors": 0,
        "functions": 0,
    }

    for behavior in data.behaviors:
        if behavior.related_concept == concept_name:
            behavior.related_concept = ""
            # 关联概念消失 → 状态跃迁失去取值来源，一并清空
            behavior.from_status = ""
            behavior.to_status = ""
            stats["behaviors"] += 1

    for function in data.functions:
        related = list(function.related_concepts or [])
        if concept_name not in related:
            continue
        function.related_concepts = [c for c in related if c != concept_name]
        stats["functions"] += 1

    return stats


def assert_unique_relation_keys(data: OntologyData) -> None:
    """概念改名后校验关系唯一性仍成立（改名会改变关系的身份键）。

    两条口径分别覆盖：

    - 三元组「源概念 + 关系名 + 目标概念」：``relations`` 与 ``concept_relations`` 通用
      （SubClassOf 锚点的名称随端点重算，三元组重复即锚点重复）；
    - 对称关系（等价/互斥）的**无序概念对**：与 ``validators.validate_concept_relation``
      同口径。改名可能把两条本不冲突的概念对撞成同一对，此时三元组（名称不同）看不出来。
    """
    for section, label in RELATION_SECTIONS:
        seen: set[tuple[str, str, str]] = set()
        for item in getattr(data, section, []):
            key = relation_key(item)
            if key in seen:
                source, name, target = key
                raise ConflictError(
                    f"改名后会产生重复{label}「{source} + {name} + {target}」，"
                    "请先调整相关关系的名称或端点后再改名"
                )
            seen.add(key)

    seen_pairs: set[tuple[str, frozenset[str]]] = set()
    for item in data.concept_relations:
        if item.relation_type not in SYMMETRIC_TYPES:
            continue
        pair = frozenset((item.source, item.target))
        key = (item.relation_type, pair)
        if key in seen_pairs:
            source, target = sorted(pair)
            raise ConflictError(
                f"改名后会产生重复概念关系：{item.relation_type} 是对称关系，"
                f"概念对「{source} ↔ {target}」只允许一条，"
                "请先删除其中一条后再改名"
            )
        seen_pairs.add(key)
