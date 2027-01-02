"""安全管控（权限控制）接口测试：全花名册语义与配置归属校验。

覆盖：
- 新增配置必须绑定存在的本体行为；
- 更新配置必须指向已有记录且不得修改所属行为；
- 正常创建/更新会落盘；
- 不提供删除端点（花名册由行为列表派生，单条删除会被保存逻辑重建）。

运行：
    cd core-backend && python -m pytest tests/test_securities_api.py -q
"""

import asyncio
from unittest import mock

import pytest

from errors import InvalidInputError
from routers import securities as router
from schemas import BehaviorItem, OntologyData, SecurityItem


def _patch(data: OntologyData):
    async def fake_names(_oid):
        return ("S", "O")

    return (
        mock.patch.object(router, "get_ontology_names", fake_names),
        mock.patch.object(router, "load_ontology_data", lambda *_: data),
        mock.patch.object(router, "save_ontology_data", mock.MagicMock(return_value=None)),
    )


def test_create_security_requires_existing_behavior():
    data = OntologyData(behaviors=[BehaviorItem(name="queryOrder", op_type="query")])
    names, load, save = _patch(data)
    with names, load, save:
        with pytest.raises(InvalidInputError):
            asyncio.run(router.create_security("1", SecurityItem(action_name="ghost")))
        assert data.securities == []


def test_create_security_appends_and_saves():
    data = OntologyData(behaviors=[BehaviorItem(name="queryOrder", op_type="query")])
    item = SecurityItem(action_name="queryOrder", scope=["everyone"], confirm=False)
    names, load, save = _patch(data)
    with names, load, save as mocked_save:
        result = asyncio.run(router.create_security("1", item))
    assert result is item and data.securities == [item]
    mocked_save.assert_called_once()


def test_update_security_rejects_behavior_reassignment():
    data = OntologyData(
        behaviors=[BehaviorItem(name="queryOrder"), BehaviorItem(name="createOrder", op_type="command")],
        securities=[SecurityItem(action_name="queryOrder", scope=["everyone"], confirm=False)],
    )
    names, load, save = _patch(data)
    with names, load, save:
        with pytest.raises(InvalidInputError):
            asyncio.run(router.update_security(
                "1", "queryOrder", SecurityItem(action_name="createOrder", scope=["everyone"])
            ))
    assert data.securities[0].action_name == "queryOrder"


def test_update_security_requires_existing_behavior_and_record():
    data = OntologyData(
        behaviors=[BehaviorItem(name="queryOrder", op_type="query")],
        securities=[SecurityItem(action_name="queryOrder")],
    )
    names, load, save = _patch(data)
    with names, load, save:
        updated = asyncio.run(router.update_security(
            "1", "queryOrder", SecurityItem(action_name="queryOrder", scope=["disable"], confirm=False)
        ))
    assert updated.scope == ["disable"] and data.securities[0].scope == ["disable"]
    # 行为被删后遗留的配置不可更新（保存时会被花名册移除）
    orphan = OntologyData(behaviors=[], securities=[SecurityItem(action_name="ghost")])
    names, load, save = _patch(orphan)
    with names, load, save:
        with pytest.raises(InvalidInputError):
            asyncio.run(router.update_security("1", "ghost", SecurityItem(action_name="ghost")))


def test_security_delete_route_removed():
    assert not any(
        path.endswith("/{action_name}") and "DELETE" in getattr(r, "methods", set())
        for r in router.router.routes
        for path in [getattr(r, "path", "")]
    )
