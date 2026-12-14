"""行为名称、操作类型变更时，统一维护所有结构化引用。"""
from errors import InvalidInputError
from schemas import BehaviorItem, OntologyData, RuleItem
from services.op_type import resolve_op_type


def validate_rule_bindings(rule: RuleItem, data: OntologyData) -> None:
    """编辑中的规则可暂未绑定，但不能保存已不存在的引用。"""
    behaviors = {b.name: b for b in data.behaviors}
    if rule.behavior and rule.behavior not in behaviors:
        raise InvalidInputError(f"规则「{rule.name}」绑定行为不存在：{rule.behavior}")
    for name in rule.data_supplements:
        if name not in behaviors or resolve_op_type(behaviors[name]) != "query":
            raise InvalidInputError(f"规则「{rule.name}」的数据补充必须引用查询行为：{name}")


def change_behavior_references(data: OntologyData, old: str, replacement: BehaviorItem | None) -> None:
    """先检查，再修改。删除时保留业务规则，清理从属于行为的配置。"""
    removing = replacement is None
    if removing or resolve_op_type(replacement) != "query":
        blocked = [r.name for r in data.rules
                   if old in r.data_supplements or (removing and r.behavior == old)]
        if blocked:
            raise InvalidInputError(f"行为「{old}」仍被规则引用，请先调整绑定或数据补充：{'、'.join(blocked)}")
    if replacement is None:
        data.data_engines = [e for e in data.data_engines if e.behavior_name != old]
        data.securities = [s for s in data.securities if s.action_name != old]
        return
    new = replacement.name
    if new == old:
        return
    for rule in data.rules:
        if rule.behavior == old:
            rule.behavior = new
        rule.data_supplements = [new if name == old else name for name in rule.data_supplements]
    for setting in data.securities:
        if setting.action_name == old:
            setting.action_name = new
    for engine in data.data_engines:
        if engine.behavior_name == old:
            engine.behavior_name = new
