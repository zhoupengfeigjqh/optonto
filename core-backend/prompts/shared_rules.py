"""人机定稿共享规则片段（单点定义，多处组合引用）。

跨阶段重复出现的规则只在此处定义一次，再组合进阶段提示词片段与验证提示词模板，
避免改一处漏一处导致口径漂移。片段内不使用花括号，便于安全注入。
"""

RULE_OBJECT_DIRECTION = (
    "从属关系统一从单值端指向多值端（单值端 max=1、多值端 max 为 `*` 或 >1，"
    "写 `1..1 : 1..*`，单值端可选写 `0..1 : 1..*`）；"
    "其余（两端单值、多对多或基数暂不明确）从主体/整体/拥有者/父级/上游指向客体/部分/从属者/子级/下游；"
    "方向须与关系名、基数、关系类型一致，禁止同一事实正反重复登记。"
)

RULE_BEHAVIOR_PARAMS = (
    "**无论 query 还是 command**，行为输入参数的字段名和类型都必须严格取自关联概念的有效属性英文名"
    "（含继承属性），禁止编造概念中不存在的参数名（不得自行添加时间区间起止、排序、分页等控制参数）；"
    "若业务确需概念之外的查询/控制字段，应先回到阶段1B 确认将其建模为概念属性，否则不得写入 params。"
    "query 不强制必填参数（条件均不填时可返回全量清单）。"
)

RULE_INHERITANCE_CHAIN = (
    "父子关系是否单父、是否成环、根概念是否存在；子概念是否重复声明了父概念属性；"
    "属性收窄是否只删不增、未放宽范围。"
)

RULE_CQ_COVERAGE = (
    "每个已确认 CQ 逐条核对：检查项写编号和问题原文，按预期答案核对必要事实、导航路径、取数、计算与约束，"
    "只检查适用环节，不能只靠概念同名判定可回答；"
    "问题描述列写覆盖状态及证据：已覆盖或经确认范围外记通过，部分覆盖、未覆盖记存在问题并指出断点和补建建议；"
    "无 CQ 对应的元素仅提示复核必要性。缺清单标注「未提供，跳过」，不据此判定缺陷。"
)

SHARED_RULES = {
    "RULE_OBJECT_DIRECTION": RULE_OBJECT_DIRECTION,
    "RULE_BEHAVIOR_PARAMS": RULE_BEHAVIOR_PARAMS,
    "RULE_INHERITANCE_CHAIN": RULE_INHERITANCE_CHAIN,
    "RULE_CQ_COVERAGE": RULE_CQ_COVERAGE,
}


def compose_rules(text: str) -> str:
    """把共用约束片段注入提示词模板；不留未替换占位符。"""
    for key, rule in SHARED_RULES.items():
        text = text.replace("{" + key + "}", rule)
    return text
