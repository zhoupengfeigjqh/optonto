"""CRUD API for securities within an ontology.

安全管控是全花名册配置（每个行为恒有一条记录，保存时由 `_sync_securities_roster` 同步）：
配置身份即行为名，新增/更新都必须指向存在的本体行为，且不允许修改所属行为；
删除单条记录会在下一次保存时被花名册重建，因此不提供删除端点。
"""

from fastapi import APIRouter

from dependencies import get_ontology_names
from errors import InvalidInputError
from schemas import SecurityItem
from services import load_ontology_data, save_ontology_data
from services.entity_crud import ensure_unique, find_index

router = APIRouter(prefix="/api/ontologies/{ontology_id}/securities", tags=["安全"])


def _require_behavior(data, action_name: str) -> None:
    if not any(b.name == action_name for b in data.behaviors):
        raise InvalidInputError(f"行为不存在：{action_name}")


@router.get("")
async def list_securities(ontology_id: str):
    sc_name, on_name = await get_ontology_names(ontology_id)
    data = load_ontology_data(sc_name, on_name)
    return data.securities


@router.post("", status_code=201)
async def create_security(ontology_id: str, item: SecurityItem):
    sc_name, on_name = await get_ontology_names(ontology_id)
    data = load_ontology_data(sc_name, on_name)

    _require_behavior(data, item.action_name)
    ensure_unique(data.securities, item.action_name, "安全审核设置", field="action_name", duplicate_msg="该动作已存在安全审核设置")

    data.securities.append(item)
    save_ontology_data(sc_name, on_name, data)
    return item


@router.put("/{action_name}")
async def update_security(ontology_id: str, action_name: str, item: SecurityItem):
    sc_name, on_name = await get_ontology_names(ontology_id)
    data = load_ontology_data(sc_name, on_name)

    idx = find_index(data.securities, action_name, "安全审核设置", field="action_name")
    if item.action_name != action_name:
        raise InvalidInputError("安全审核设置所属行为不可修改")
    _require_behavior(data, action_name)

    data.securities[idx] = item
    save_ontology_data(sc_name, on_name, data)
    return item
