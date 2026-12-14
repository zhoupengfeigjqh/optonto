import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from routers import behaviors
from schemas import BehaviorItem, OntologyData, RuleItem, SecurityItem
from services.behavior_refs import change_behavior_references, validate_rule_bindings
from errors import InvalidInputError


def test_rule_bindings_follow_rename_and_block_delete(monkeypatch):
    data = OntologyData(behaviors=[BehaviorItem(name="old")],
                        rules=[RuleItem(name=k, behavior="old") for k in ("a", "b")])
    save = Mock()
    monkeypatch.setattr(behaviors, "get_ontology_names", AsyncMock(return_value=("s", "o")))
    monkeypatch.setattr(behaviors, "load_ontology_data", lambda *_: data)
    monkeypatch.setattr(behaviors, "save_ontology_data", save)
    asyncio.run(behaviors.update_behavior("1", "old", BehaviorItem(name="new")))
    assert [r.behavior for r in data.rules] == ["new", "new"]
    with pytest.raises(InvalidInputError, match="a.*b"):
        asyncio.run(behaviors.delete_behavior("1", "new"))
    assert data.behaviors[0].name == "new"
    save.assert_called_once()
    data.rules.clear()
    asyncio.run(behaviors.delete_behavior("1", "new"))
    assert data.behaviors == []


def test_supplement_and_settings_follow_query_identity():
    rule = RuleItem(name="R", data_supplements=["lookup"])
    data = OntologyData(rules=[rule], behaviors=[BehaviorItem(name="lookup")],
                        securities=[SecurityItem(action_name="lookup", scope=["disable"])])
    validate_rule_bindings(rule, data)
    with pytest.raises(InvalidInputError):
        change_behavior_references(data, "lookup", BehaviorItem(name="write", op_type="command"))
    with pytest.raises(InvalidInputError):
        change_behavior_references(data, "lookup", None)
    change_behavior_references(data, "lookup", BehaviorItem(name="read"))
    assert rule.data_supplements == ["read"]
    assert data.securities[0].action_name == "read"
    assert data.securities[0].scope == ["disable"]
    with pytest.raises(InvalidInputError):
        validate_rule_bindings(RuleItem(name="R", behavior="missing"), data)
