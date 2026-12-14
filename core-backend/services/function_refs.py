"""本体函数的结构化引用。函数的描述和代码正文不参与名称替换。"""
from errors import InvalidInputError
from schemas import FunctionItem, OntologyData, RuleItem
from services.validators import validate_rule_design


def _conditions(rule: RuleItem):
    if rule.rule_design:
        for group in rule.rule_design.groups:
            yield from group.conditions


def _references(data: OntologyData, name: str):
    for rule in data.rules:
        if name in rule.related_functions or any(c.function == name for c in _conditions(rule)):
            yield rule


def ensure_removable(data: OntologyData, name: str) -> None:
    names = [r.name for r in _references(data, name)]
    if names:
        raise InvalidInputError(f"函数「{name}」仍被规则引用，请先调整关联函数和条件：{'、'.join(names)}")


def replace_function(data: OntologyData, index: int, item: FunctionItem) -> None:
    """在本次请求的独立副本上更新，受影响的规则通过字段校验后方可保存。"""
    old = data.functions[index]
    data.functions[index] = item
    if old.name == item.name and old.response == item.response:
        return
    for rule in _references(data, old.name):
        if old.name != item.name:
            rule.related_functions = list(dict.fromkeys(
                item.name if f == old.name else f for f in rule.related_functions
            ))
            for condition in _conditions(rule):
                if condition.function == old.name:
                    condition.function = item.name
        try:
            validate_rule_design(rule, data)
        except InvalidInputError as exc:
            raise InvalidInputError(f"函数变更与规则「{rule.name}」不兼容：{exc}") from exc
