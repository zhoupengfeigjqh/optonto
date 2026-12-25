"""本体 → SKILL.md 确定性渲染（无模板、无 LLM）—— 纯函数，无 I/O。

口径见 ``specs/014-ontology-skill-render/spec.md``「术语与边界」：

- **格式常量硬编码**：章节标题、表格列头、分隔符、占位符全部写死在本模块，是契约的一部分；
- **业务内容数据驱动**：所有字段值每次从 ``OntologyData`` 现读，代码中不得出现任何本体的具体内容，
  也不得为某个本体准备默认值或特例兜底（缺失只能落成占位符）；
- **零模型调用**：不读模板文件、不拼提示词、不依赖 LLM / API Key。

章节固定三节且顺序不可变：① 本体概念 ② 本体概念属性 ③ 本体对象关系。
不输出行为、函数、规则，也不产出叙述性段落。
"""

import json
from typing import NamedTuple

from schemas import OntologyData
from services.inheritance import effective_map
from services.ontology_summary import format_constraint

# ─── 格式常量（硬编码契约，测试直接 import 比对，避免测试里再抄一遍）───────────────

SECTION_TITLES = (
    "## 1 本体概念",
    "## 2 本体概念属性",
    "## 3 本体对象关系",
)

CONCEPT_TABLE_HEADER = (
    "| 中文名 | 英文名 | 描述 |",
    "|---|---|---|",
)

ATTRIBUTE_TABLE_HEADER = (
    "| 中文名 | 英文名 | 类型 | 约束 |",
    "|---|---|---|---|",
)

OBJECT_RELATION_TABLE_HEADER = (
    "| 概念（左） | 关系 | 概念（右） |",
    "|---|---|---|",
)

EMPTY = "-"


class Counts(NamedTuple):
    """章末统计与自动简介用到的条目数（与本体数据一一对应）。"""

    concepts: int
    attributes: int
    object_relations: int


# ─── 小工具 ────────────────────────────────────────────────────────────────────

def _text(value) -> str:
    """任意值 → 去首尾空白的字符串（None → 空串）。"""
    return str(value).strip() if value is not None else ""


def _cell(value) -> str:
    """表格单元格：折叠换行/连续空白并转义竖线，避免破坏列数。"""
    return " ".join(_text(value).split()).replace("|", "\\|")


def _dash_cell(value) -> str:
    """表格单元格：空值落占位符 ``-``。"""
    return _cell(value) or EMPTY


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


def _relation_label(relation) -> str:
    name = _text(relation.name)
    title = _text(relation.title)
    cardinality = _text(relation.cardinality) or EMPTY
    return f"{_labeled(name, title)}·{cardinality}"


# ─── 三节 ──────────────────────────────────────────────────────────────────────

def _render_concepts(data: OntologyData) -> list[str]:
    """第 1 节：每个概念一行（中文名、英文名、描述）。"""
    lines = ["", SECTION_TITLES[0], ""]
    if not data.concepts:
        return lines + [EMPTY]
    lines.extend(CONCEPT_TABLE_HEADER)
    for concept in data.concepts:
        lines.append(
            f"| {_dash_cell(concept.title)} | {_dash_cell(concept.name)} | {_dash_cell(concept.description)} |"
        )
    return lines


def _render_attributes(data: OntologyData, effective: dict) -> list[str]:
    """第 2 节：按概念分组，每个概念下列出有效属性（中文名、英文名、类型、约束）。"""
    lines = ["", SECTION_TITLES[1], ""]
    if not data.concepts:
        return lines + [EMPTY]
    for index, concept in enumerate(data.concepts):
        if index:
            lines.append("")
        lines.append(_heading(concept.name, concept.title))
        lines.append("")
        resolved_attributes = effective.get(_text(concept.name), [])
        if not resolved_attributes:
            lines.append(EMPTY)
            continue
        lines.extend(ATTRIBUTE_TABLE_HEADER)
        for resolved in resolved_attributes:
            attribute = resolved.attribute
            lines.append(
                "| {title} | {name} | {type} | {constraint} |".format(
                    title=_dash_cell(attribute.title),
                    name=_dash_cell(attribute.name),
                    type=_dash_cell(attribute.type),
                    constraint=_dash_cell(format_constraint(attribute.constraint)),
                )
            )
    return lines


def _render_object_relations(data: OntologyData, counts: Counts) -> list[str]:
    """第 3 节：一行一条对象关系（概念（左） | 关系名（中文名）·基数 | 概念（右）），方向恒 source → target。"""
    titles = _concept_titles(data.concepts)
    lines = ["", SECTION_TITLES[2], ""]
    if data.object_relations:
        lines.extend(OBJECT_RELATION_TABLE_HEADER)
        for relation in data.object_relations:
            lines.append(
                "| {left_concept} | {relation} | {right_concept} |".format(
                    left_concept=_dash_cell(_concept_label(titles, relation.source)),
                    relation=_dash_cell(_relation_label(relation)),
                    right_concept=_dash_cell(_concept_label(titles, relation.target)),
                )
            )
    else:
        lines.append(EMPTY)
    lines.append("")
    lines.append(
        f"共 {counts.concepts} 个概念、{counts.attributes} 个属性、{counts.object_relations} 条对象关系。"
    )
    return lines


# ─── 组装 ──────────────────────────────────────────────────────────────────────

def default_description(*, ontology_name: str, scenario_name: str, counts: Counts) -> str:
    """用户未填「技能简介」时的确定性文案（由条目数拼成，不是模型撰写）。"""
    return (
        f"《{scenario_name}》/《{ontology_name}》本体技能："
        f"{counts.concepts} 个概念、{counts.attributes} 个属性、"
        f"{counts.object_relations} 条对象关系"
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
    effective = effective_map(data.concepts)
    counts = Counts(
        concepts=len(data.concepts),
        attributes=sum(len(attributes) for attributes in effective.values()),
        object_relations=len(data.object_relations),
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
    lines.extend(_render_concepts(data))
    lines.extend(_render_attributes(data, effective))
    lines.extend(_render_object_relations(data, counts))
    return "\n".join(lines).rstrip("\n") + "\n"
