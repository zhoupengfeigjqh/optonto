"""CRUD API for object relations within an ontology.

对象关系（实例级有向边）与概念关系（类级公理，见 ``routers/concept_relations.py``）分属两个一级节。

判重与定位口径（2026-12-12）：关系名允许重复，唯一性以「源概念 + 关系名 + 目标概念」
三元组为准（不同源/目标可以同名）；概念/函数/行为/规则仍以 ``name`` 为准。
PUT/DELETE 通过查询参数 ``source`` / ``target`` 补全三元组，仅靠 name 无法唯一定位。

属性一致性（2026-12-12）：关系名即对象属性名，同名行视为**同一个属性**的多处使用，
``title`` / ``cardinality`` / ``relation_type`` 必须一致（见
``validators.validate_object_property_consistency``），否则导出 OWL 时无法合并。
"""

from fastapi import APIRouter, Query

from dependencies import get_ontology_names
from schemas import ObjectRelationItem
from services import load_ontology_data, save_ontology_data
from services.entity_crud import ensure_unique_relation, find_index_relation
from services.validators import (
    validate_object_property_consistency,
    validate_object_relation,
)

router = APIRouter(prefix="/api/ontologies/{ontology_id}/object-relations", tags=["对象关系"])


@router.get("")
async def list_object_relations(ontology_id: str):
    sc_name, on_name = await get_ontology_names(ontology_id)
    data = load_ontology_data(sc_name, on_name)
    return data.object_relations


@router.post("", status_code=201)
async def create_object_relation(ontology_id: str, item: ObjectRelationItem):
    sc_name, on_name = await get_ontology_names(ontology_id)
    data = load_ontology_data(sc_name, on_name)

    ensure_unique_relation(data.object_relations, item.source, item.name, item.target, "对象关系")
    # 强耦合校验：源/目标概念与端点属性必须存在
    validate_object_relation(item, data)
    # 关系名即对象属性名：同名行的 title/cardinality/relation_type 必须一致
    validate_object_property_consistency(item, data)

    data.object_relations.append(item)
    save_ontology_data(sc_name, on_name, data)
    return item


@router.put("/{relation_name}")
async def update_object_relation(
    ontology_id: str,
    relation_name: str,
    item: ObjectRelationItem,
    source: str = Query(..., description="该行当前的源概念（三元组定位用）"),
    target: str = Query(..., description="该行当前的目标概念（三元组定位用）"),
):
    """Update an object relation（按 源+名+目标 定位；改名/改端点后地址随之变化）。"""
    sc_name, on_name = await get_ontology_names(ontology_id)
    data = load_ontology_data(sc_name, on_name)

    old_key = (source, relation_name, target)
    idx = find_index_relation(data.object_relations, source, relation_name, target, "对象关系")
    ensure_unique_relation(
        data.object_relations, item.source, item.name, item.target, "对象关系", exclude_key=old_key
    )
    validate_object_relation(item, data)
    # 排除当前这一行自身后，同名行仍须与之一致（改基数/类型时同样受约束）
    validate_object_property_consistency(item, data, exclude_key=old_key)

    data.object_relations[idx] = item
    save_ontology_data(sc_name, on_name, data)
    return item


@router.delete("/{relation_name}")
async def delete_object_relation(
    ontology_id: str,
    relation_name: str,
    source: str = Query(..., description="该行的源概念（三元组定位用）"),
    target: str = Query(..., description="该行的目标概念（三元组定位用）"),
):
    sc_name, on_name = await get_ontology_names(ontology_id)
    data = load_ontology_data(sc_name, on_name)

    idx = find_index_relation(data.object_relations, source, relation_name, target, "对象关系")

    data.object_relations.pop(idx)
    save_ontology_data(sc_name, on_name, data)
    return {"message": "对象关系已删除"}
