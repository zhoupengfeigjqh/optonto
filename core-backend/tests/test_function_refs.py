import asyncio
from unittest.mock import AsyncMock

import pytest

from errors import ConflictError, InvalidInputError
from routers import functions
from schemas import FunctionItem, OntologyData, RuleItem
from services import function_store

RESPONSE = {"amount": {"type": "number"}}


@pytest.fixture
def model(tmp_path, monkeypatch):
    monkeypatch.setattr("services.ONTO_MARKET_DIR", tmp_path)
    monkeypatch.setattr("repositories.metadata.registry_ids", lambda *_: ("1", "2"))
    monkeypatch.setattr(functions, "get_ontology_names", AsyncMock(return_value=("s", "o")))
    monkeypatch.setattr(functions, "_ensure_global_unique", lambda *_: None)
    monkeypatch.setattr("services.validators.read_common_functions", lambda: [])
    rule = RuleItem(name="AmountRule", related_functions=["old"],
                    rule_design={"groups": [{"conditions": [
                        {"function": "old", "field": "amount", "operator": "eq", "values": ["1"]}
                    ]}]})
    fn = FunctionItem(name="old", response=RESPONSE, code_file="functions/old.py")
    functions.save_ontology_data("s", "o", OntologyData(functions=[fn], rules=[rule]))
    function_store.write_code("s", "o", "old", "# original")
    return fn


def rename(fn, **updates):
    item = fn.model_copy(update={"name": "new", **updates})
    return asyncio.run(functions.update_function("2", "old", item))


def test_rename_moves_code_and_rule_conditions(model):
    rename(model)
    data = functions.load_ontology_data("s", "o")
    assert data.rules[0].related_functions == ["new"]
    assert data.rules[0].rule_design.groups[0].conditions[0].function == "new"
    assert data.functions[0].code_file == "functions/new.py"
    assert function_store.read_code("s", "o", "new") == ("# original", True)
    assert not function_store.read_code("s", "o", "old")[1]


def test_reject_incompatible_return_and_referenced_delete(model):
    with pytest.raises(InvalidInputError):
        rename(model, response={})
    with pytest.raises(InvalidInputError, match="AmountRule"):
        asyncio.run(functions.delete_function("2", "old"))
    assert function_store.read_code("s", "o", "old")[1]


def test_rename_preserves_existing_target(model):
    function_store.write_code("s", "o", "new", "# other")
    with pytest.raises(ConflictError):
        rename(model)
    assert function_store.read_code("s", "o", "new")[0] == "# other"


def test_save_failure_preserves_original(model, monkeypatch):
    def fail(*_):
        raise OSError("disk")
    monkeypatch.setattr(functions, "save_ontology_data", fail)
    with pytest.raises(OSError):
        rename(model)
    assert not function_store.read_code("s", "o", "new")[1]
    data = functions.load_ontology_data("s", "o")
    data.rules.clear()
    monkeypatch.setattr(functions, "load_ontology_data", lambda *_: data)
    with pytest.raises(OSError):
        asyncio.run(functions.delete_function("2", "old"))
    assert function_store.read_code("s", "o", "old")[1]
