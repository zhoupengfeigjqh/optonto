import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from errors import ConflictError, InvalidInputError
from routers import data_engines as router
from services import engine_bindings
from schemas import OntologyData, DataEngineItem, BehaviorItem


def test_only_one_engine_per_existing_behavior(monkeypatch):
    data = OntologyData(behaviors=[BehaviorItem(name=n) for n in ("read", "write")])
    save = Mock()
    monkeypatch.setattr(router, "get_ontology_names", AsyncMock(return_value=("s", "o")))
    monkeypatch.setattr(engine_bindings, "load_ontology_data", lambda *_: data)
    monkeypatch.setattr(engine_bindings, "save_ontology_data", save)

    def engine(name, behavior):
        return DataEngineItem(name=name, behavior_name=behavior)

    asyncio.run(router.create_data_engine("1", engine("a", "read")))
    with pytest.raises(ConflictError):
        asyncio.run(router.create_data_engine("1", engine("b", "read")))
    with pytest.raises(InvalidInputError):
        asyncio.run(router.create_data_engine("1", engine("b", "missing")))
    asyncio.run(router.create_data_engine("1", engine("b", "write")))
    with pytest.raises(ConflictError):
        asyncio.run(router.update_data_engine("1", "a", engine("a", "write")))
    asyncio.run(router.update_data_engine("1", "a", engine("renamed", "read")))
    assert save.call_count == 3
    assert [e.name for e in data.data_engines] == ["renamed", "b"]
