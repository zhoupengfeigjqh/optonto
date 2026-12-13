"""本体 → SKILL.md 确定性渲染（无模板、无 LLM）—— 纯函数，无 I/O。

口径见 ``specs/014-ontology-skill-render/spec.md``「术语与边界」：

- **格式常量硬编码**：章节标题、五元组列头、字段标签、分隔符、占位符全部写死在本模块，是契约的一部分；
- **业务内容数据驱动**：所有字段值每次从 ``OntologyData`` 现读，代码中不得出现任何本体的具体内容，
  也不得为某个本体准备默认值或特例兜底（缺失只能落成占位符）；
- **零模型调用**：不读模板文件、不拼提示词、不依赖 LLM / API Key。

章节固定四节且顺序不可变：① 关系五元组 ② 行为 ③ 函数 ④ 规则。
不产出叙述性段落（"关系体系逻辑说明"之类已明确不在范围内）。
"""

import json
from typing import NamedTuple

from schemas import OntologyData
from services.op_type import resolve_op_type

# ─── 格式常量（硬编码契约，测试直接 import 比对，避免测试里再抄一遍）───────────────

SECTION_TITLES = (
    "## 1 本体关系网络（五元组）",
    "## 2 本体行为定义（关联概念）",
    "## 3 本体函数定义（关联概念）",
    "## 4 本体规则定义（关联函数）",
)

OBJECT_RELATION_TABLE_HEADER = (
    "| 行为（左端） | 概念（左端） | 关系 | 概念（右端） | 行为（右端） |",
    "|---|---|---|---|---|",
)

EMPTY = "-"
BEHAVIOR_SEP = "；"
LIST_SEP = "、"

OP_TYPE_LABELS = {"command": "command（写入类）", "query": "query（查询类）"}
FUNCTION_TYPE_LABELS = {
    "VALIDATION": "VALIDATION（校验型）",
    "CALCULATION": "CALCULATION（计算型）",
    "TRANSFORMATION": "TRANSFORMATION（变换型）",
    "DERIVATION": "DERIVATION（推导型）",
    "MODEL": "MODEL（模型型）",
}
POSITION_LABELS = {"前置": "前置（行为执行前校验）", "后置": "后置（行为执行后校验）"}

BEHAVIOR_CALL_HINT = "直接调用同名 MCP 工具"
FUNCTION_CALL_HINT = "由关联规则在行为执行时自动调用"


class Counts(NamedTuple):
    """章末统计与自动简介用到的条目数（与本体数据一一对应）。"""

    concepts: int
    object_relations: int
    behaviors: int
    functions: int
    rules: int


# ─── 小工具 ────────────────────────────────────────────────────────────────────

def _text(value) -> str:
    """任意值 → 去首尾空白的字符串（None → 空串）。"""
    return str(value).strip() if value is not None else ""


def _cell(value) -> str:
    """表格单元格：折叠换行/连续空白并转义竖线，避免破坏列数。"""
    return " ".join(_text(value).split()).replace("|", "\\|")


def _labeled(name: str, title: str) -> str:
    """``Name（中文名）``；中文名为空时只留 ``Name``。"""
    return f"{name}（{title}）" if title else name


def _heading(name: str, title: str) -> str:
    return f"### {_labeled(_text(name), _text(title))}"


def _concept_titles(concepts) -> dict[str, str]:
    return {c.name: _text(c.title) for c in concepts}


def _concept_label(titles: dict[str, str], name) -> str:
    """概念单元格：本体里存在则该概念的 ``Name（中文名）``；不存在时标注为 ``Name（-）``。"""
    concept = _text(name)
    if not concept:
        return EMPTY
    if concept not in titles:
        return f"{concept}（{EMPTY}）"
    return _labeled(concept, titles[concept])


def _join_concepts(titles: dict[str, str], names) -> str:
    labels = [_concept_label(titles, n) for n in (names or []) if _text(n)]
    return LIST_SEP.join(labels) if labels else EMPTY


def _join_names(names) -> str:
    values = [_text(n) for n in (names or []) if _text(n)]
    return LIST_SEP.join(values) if values else EMPTY


def _bullet(label: str, value: str) -> str:
    return f"- **{label}**：{value if value else EMPTY}"


def _behaviors_cell(names: list[str]) -> str:
    return BEHAVIOR_SEP.join(_cell(n) for n in names) if names else EMPTY


def _relation_label(relation) -> str:
    name = _text(relation.name)
    title = _text(relation.title)
    cardinality = _text(relation.cardinality) or EMPTY
    return f"{_labeled(name, title)}·{cardinality}"


def _behaviors_by_concept(behaviors) -> dict[str, list[str]]:
    """概念名 → 该概念上挂载的行为名（按本体列表顺序，保序）。"""
    grouped: dict[str, list[str]] = {}
    for behavior in behaviors:
        concept = _text(behavior.related_concept)
        if concept:
            grouped.setdefault(concept, []).append(_text(behavior.name))
    return grouped


# ─── 四节 ──────────────────────────────────────────────────────────────────────

def _render_object_relations(data: OntologyData) -> list[str]:
    """第 1 节：一行一条对象关系，五元组 = 行为-概念-关系-概念-行为（方向恒 source → target）。"""
    titles = _concept_titles(data.concepts)
    grouped = _behaviors_by_concept(data.behaviors)

    lines = ["", SECTION_TITLES[0], ""]
    if data.object_relations:
        lines.extend(OBJECT_RELATION_TABLE_HEADER)
        for relation in data.object_relations:
            lines.append(
                "| {left_behavior} | {left_concept} | {relation} | {right_concept} | {right_behavior} |".format(
                    left_behavior=_behaviors_cell(grouped.get(_text(relation.source), [])),
                    left_concept=_cell(_concept_label(titles, relation.source)),
                    relation=_cell(_relation_label(relation)),
                    right_concept=_cell(_concept_label(titles, relation.target)),
                    right_behavior=_behaviors_cell(grouped.get(_text(relation.target), [])),
                )
            )
    else:
        lines.append(EMPTY)
    lines.append("")
    lines.append(
        f"共 {len(data.concepts)} 个概念、{len(data.object_relations)} 条对象关系、{len(data.behaviors)} 个行为。"
    )
    return lines


def _render_behaviors(data: OntologyData) -> list[str]:
    """第 2 节：行为定义 + 关联概念（工具名即行为名）。"""
    titles = _concept_titles(data.concepts)
    lines = ["", SECTION_TITLES[1], ""]
    if not data.behaviors:
        return lines + [EMPTY]

    for index, behavior in enumerate(data.behaviors):
        if index:
            lines.append("")
        lines.extend([
            _heading(behavior.name, behavior.title),
            "",
            _bullet("所属概念", _concept_label(titles, behavior.related_concept)),
            _bullet("类型", OP_TYPE_LABELS.get(resolve_op_type(behavior), EMPTY)),
            _bullet("行为描述", _text(behavior.description)),
            _bullet("执行方式", f"{BEHAVIOR_CALL_HINT} `{_text(behavior.name)}`"),
        ])
    return lines


def _render_functions(data: OntologyData) -> list[str]:
    """第 3 节：函数定义 + 关联概念（由规则在行为执行时调用）。"""
    titles = _concept_titles(data.concepts)
    lines = ["", SECTION_TITLES[2], ""]
    if not data.functions:
        return lines + [EMPTY]

    for index, function in enumerate(data.functions):
        if index:
            lines.append("")
        lines.extend([
            _heading(function.name, function.title),
            "",
            _bullet("类型", FUNCTION_TYPE_LABELS.get(_text(function.type), EMPTY)),
            _bullet("函数描述", _text(function.description)),
            _bullet("关联概念", _join_concepts(titles, function.related_concepts)),
            _bullet("调用方式", FUNCTION_CALL_HINT),
        ])
    return lines


def _render_rules(data: OntologyData) -> list[str]:
    """第 4 节：规则定义 + 关联函数（通过/不通过文案原样取自 rule_design）。"""
    lines = ["", SECTION_TITLES[3], ""]
    if not data.rules:
        return lines + [EMPTY]

    for index, rule in enumerate(data.rules):
        if index:
            lines.append("")
        design = rule.rule_design
        passed = _text(design.pass_message) if design else ""
        failed = _text(design.fail_message) if design else ""
        lines.extend([
            _heading(rule.name, rule.title),
            "",
            _bullet("触发位置", POSITION_LABELS.get(_text(rule.position), EMPTY)),
            _bullet("所属行为", _text(rule.behavior)),
            _bullet("关联函数", _join_names(rule.related_functions)),
            _bullet("规则描述", _text(rule.description)),
            _bullet("数据补充", _join_names(rule.data_supplements)),
            "- **判定与提示**：",
            f"  - 通过：{passed or EMPTY}",
            f"  - 不通过：{failed or EMPTY}",
        ])
    return lines


# ─── 组装 ──────────────────────────────────────────────────────────────────────

def default_description(*, ontology_name: str, scenario_name: str, counts: Counts) -> str:
    """用户未填「技能简介」时的确定性文案（由条目数拼成，不是模型撰写）。"""
    return (
        f"《{scenario_name}》/《{ontology_name}》本体技能："
        f"{counts.object_relations} 条对象关系、{counts.behaviors} 个行为、"
        f"{counts.functions} 个函数、{counts.rules} 条规则"
    )


def render_skill(
    data: OntologyData,
    *,
    skill_name: str,
    description: str | None,
    ontology_name: str,
    scenario_name: str,
) -> str:
    """渲染完整 SKILL.md（frontmatter 只含 name/description；metadata 由落盘前另行注入）。"""
    counts = Counts(
        concepts=len(data.concepts),
        object_relations=len(data.object_relations),
        behaviors=len(data.behaviors),
        functions=len(data.functions),
        rules=len(data.rules),
    )
    text = _text(description) or default_description(
        ontology_name=ontology_name, scenario_name=scenario_name, counts=counts
    )

    lines = [
        "---",
        f"name: {_text(skill_name)}",
        # 用 JSON 字符串形式写入：description 含 `:`、引号或换行时仍是合法的 YAML 双引号标量
        f"description: {json.dumps(text, ensure_ascii=False)}",
        "---",
        "",
        f"# {ontology_name}本体技能",
    ]
    lines.extend(_render_object_relations(data))
    lines.extend(_render_behaviors(data))
    lines.extend(_render_functions(data))
    lines.extend(_render_rules(data))
    return "\n".join(lines).rstrip("\n") + "\n"
