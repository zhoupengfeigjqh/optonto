"""Pydantic schemas for ontology YAML data structures.

枚举值域口径（spec 003 假设）：值域类非法值一律**静默归一**（不报错、不阻断保存），
跨字段强耦合校验放业务层（`services/validators.py` → `errors.InvalidInputError` → 400）。
"""

import logging
import re

from pydantic import BaseModel, Field, field_validator, model_validator

logger = logging.getLogger("core-backend")

# ─── 枚举值域（spec 003）──────────────────────────────────────────────────────

# 对象关系类型：5 值，可多选（大驼峰；值域外的值静默丢弃）。
# 读时兼容 2026-10-19 之前的蛇形写法（asymmetric / inverse_functional …），归一为大驼峰后落盘。
RELATION_TYPES = ('Asymmetric', 'Symmetric', 'Transitive', 'Functional', 'InverseFunctional')

# 关系类型归一表：命中键（小写、去首尾空白）→ 规范值。
# 键必须同时覆盖「大驼峰小写化」与「存量蛇形」两种形态——
# 大驼峰驼峰边界的多词值（InverseFunctional.lower()='inversefunctional'）
# 与蛇形（inverse_functional）不是同一字符串，漏掉前者会导致该选项被静默丢弃。
_RELATION_TYPE_CANON = {
    'asymmetric': 'Asymmetric',
    'symmetric': 'Symmetric',
    'transitive': 'Transitive',
    'functional': 'Functional',
    'inversefunctional': 'InverseFunctional',
    'inverse_functional': 'InverseFunctional',
}

# 对象关系基数：`{源端 min}..{max} : {目标端 min}..{max}`（max 为 `*` 或正整数，min 为非负整数且 min <= max）。
# 每端表示「另一个端的单个实例对应本端实例数的下界..上界」（ER/UML 端点多重性）。
DEFAULT_CARDINALITY = "1..1 : 1..*"
_CARDINALITY_RE = re.compile(r"^\s*(\d+)\s*\.\.\s*(\*|\d+)\s*:\s*(\d+)\s*\.\.\s*(\*|\d+)\s*$")


def _parse_cardinality_raw(value: object) -> tuple[tuple[int, int | None], tuple[int, int | None]] | None:
    """解析基数原始文本；max 为 None 表示 `*`。格式/数值非法返回 None。"""
    if not isinstance(value, str):
        return None
    match = _CARDINALITY_RE.match(value)
    if not match:
        return None
    smin_str, smax_str, tmin_str, tmax_str = match.groups()
    smin, tmin = int(smin_str), int(tmin_str)
    smax = None if smax_str == "*" else int(smax_str)
    tmax = None if tmax_str == "*" else int(tmax_str)
    for low, high in ((smin, smax), (tmin, tmax)):
        if high is not None and (high < 1 or high < low):
            return None
    return (smin, smax), (tmin, tmax)


def parse_cardinality(value: object) -> tuple[tuple[int, int | None], tuple[int, int | None]] | None:
    """解析基数为 (源端 (min, max), 目标端 (min, max))；max 为 None 表示 `*`，非法返回 None。"""
    return _parse_cardinality_raw(value)


def normalize_cardinality(value: object) -> str:
    """校验并规范化为 `min..max : min..max`；非法或缺省回退默认基数。"""
    parsed = _parse_cardinality_raw(value)
    if parsed is None:
        return DEFAULT_CARDINALITY
    (smin, smax), (tmin, tmax) = parsed
    source = f"{smin}..{'*' if smax is None else smax}"
    target = f"{tmin}..{'*' if tmax is None else tmax}"
    return f"{source} : {target}"


# 概念关系类型：类级公理，单选。SubClassOf 的成员关系以 concepts[].sub_class_of 为唯一权威。
CONCEPT_RELATION_TYPES = ('SubClassOf', 'EquivalentClass', 'DisjointWith')
_CONCEPT_RELATION_CANON = {
    'subclassof': 'SubClassOf', 'sub_class_of': 'SubClassOf', 'subclass': 'SubClassOf',
    'equivalentclass': 'EquivalentClass', 'equivalent_class': 'EquivalentClass',
    'equivalent': 'EquivalentClass',
    'disjointwith': 'DisjointWith', 'disjoint_with': 'DisjointWith', 'disjoint': 'DisjointWith',
}

# 函数类型：5 值单选，英文码（值域外归一为空串）
FUNCTION_TYPES = ('TRANSFORMATION', 'CALCULATION', 'DERIVATION', 'VALIDATION', 'MODEL')
# 概念生命周期状态属性名：该属性承担对象生命周期语义，其 constraint.enum 即状态全集
STATUS_ATTR_NAME = 'status'


# ─── Ontology Components (YAML-based) ─────────────────────────────────────────

class ConstraintItem(BaseModel):
    """属性约束（挂载在 AttributeItem.constraint 下，全部缺省即无约束、不落盘）。"""
    unique: bool = Field(False, description="是否唯一")
    required: bool = Field(False, description="是否非空")
    enum: list = Field(default_factory=list, description="枚举值")
    pattern: str = Field("", description="匹配模式（正则，仅 string 类型）")
    min: float | None = Field(None, description="取值范围-最小值（仅 number/integer 类型）")
    max: float | None = Field(None, description="取值范围-最大值（仅 number/integer 类型）")

    @field_validator('required', mode='before')
    @classmethod
    def coerce_required(cls, v: any) -> bool:
        return bool(v) if v is not None else False


class AttributeItem(BaseModel):
    name: str = Field(..., description="属性名")
    type: str = Field(..., description="属性类型")
    title: str = Field("", description="中文名")
    description: str = Field("", description="属性描述，用于描述属性语义信息")
    example: str = Field("", description="示例")
    constraint: ConstraintItem | None = Field(None, description="约束")

    @field_validator('example', mode='before')
    @classmethod
    def coerce_example(cls, v: any) -> str:
        return str(v) if v is not None else ""

    @field_validator('constraint', mode='before')
    @classmethod
    def coerce_constraint(cls, v: any) -> any:
        # 存量自由文本约束（"唯一"/"≥ 0"/"yyyy-mm-dd" 等）按决议直接丢弃
        if isinstance(v, str) or v is None:
            return None
        return v

    @field_validator('constraint')
    @classmethod
    def unique_implies_required(cls, v: ConstraintItem | None) -> ConstraintItem | None:
        # 选了唯一则必须非空（与前端联动同规则，兜底 API 直调）
        if v is not None and v.unique:
            v.required = True
        # 全缺省视为无约束，避免 YAML 落一串默认值噪音
        if v is not None and not v.unique and not v.required and not v.enum and not v.pattern and v.min is None and v.max is None:
            return None
        return v


class AttributeRestriction(BaseModel):
    """继承属性的收窄声明（spec 005，只能收窄不能放宽）。

    三个维度之外的一切属性字段（type / unique / required / title /
    description / example）都由父概念的声明决定，不可在子概念修改。
    缺省（None / 空）表示该维度完全继承：
    - ``enum``：必须是父有效枚举的非空子集（只删不增）；
    - ``min`` / ``max``：必须落在父有效范围内（父无界则可加界）；
    - ``pattern``：非 None 即覆盖（空串 = 显式清除父的正则）。
    """

    enum: list | None = Field(None, description="枚举收窄：父枚举的非空子集")
    min: float | None = Field(None, description="最小值收窄：不得小于父最小值")
    max: float | None = Field(None, description="最大值收窄：不得大于父最大值")
    pattern: str | None = Field(None, description="匹配模式覆盖：空串表示清除父模式")


class ConceptItem(BaseModel):
    name: str = Field(..., description="概念名")
    description: str = Field("", description="概念描述")
    attributes: list[AttributeItem] = Field(default_factory=list, description="属性列表（仅本概念自有声明）")
    title: str = Field("", description="中文名")
    instance_label: str = Field("", description="实例标签：用于实例展示时作为节点标签，可选值为属性的英文名")
    terms: list[str] = Field(default_factory=list, description="术语集：该概念的其他表述（同义词/别名/简称等）")
    sub_class_of: str | None = Field(None, description="父概念名（OWL subClassOf，至多 1 个，空 = 根概念）")
    attribute_restrictions: dict[str, AttributeRestriction] = Field(
        default_factory=dict, description="对继承属性的收窄（key = 属性英文名）"
    )

    @model_validator(mode='before')
    @classmethod
    def _alias_sub_class_of(cls, v: any) -> any:
        """读时兼容外部导入数据的 camelCase 写法 ``subClassOf``。"""
        if isinstance(v, dict) and 'sub_class_of' not in v and 'subClassOf' in v:
            v = {**v, 'sub_class_of': v.get('subClassOf')}
        return v

    @field_validator('sub_class_of', mode='before')
    @classmethod
    def coerce_sub_class_of(cls, v: any) -> str | None:
        s = str(v).strip() if v is not None else ""
        return s or None

    @field_validator('attribute_restrictions', mode='before')
    @classmethod
    def coerce_restrictions(cls, v: any) -> dict:
        """规范化：去空键、丢弃三维度全缺省的空限制（避免 YAML 噪音）。"""
        if not isinstance(v, dict):
            return {}
        out: dict = {}
        for key, raw in v.items():
            name = str(key).strip()
            if not name:
                continue
            if isinstance(raw, AttributeRestriction):
                r = raw.model_copy(deep=True)
            elif isinstance(raw, dict):
                r = AttributeRestriction(**raw)
            else:
                continue
            if not r.enum:
                r.enum = None
            if r.enum is None and r.min is None and r.max is None and r.pattern is None:
                continue
            out[name] = r
        return out

    @field_validator('terms', mode='before')
    @classmethod
    def coerce_terms(cls, v: any) -> list[str]:
        """术语集规范化：去重、去空串、去首尾空白（顺序保持首次出现）。"""
        if v is None:
            return []
        if isinstance(v, str):
            v = [v]
        if not isinstance(v, list):
            return []
        out: list[str] = []
        for t in v:
            s = str(t).strip()
            if s and s not in out:
                out.append(s)
        return out


class InheritedAttributeItem(AttributeItem):
    """继承来的属性（只读派生结果，不落盘）：值已按整条继承链收窄合成。"""

    inherited_from: str = Field("", description="属性实际声明的概念名（继承源头）")
    restricted: bool = Field(False, description="本概念是否对该属性的枚举/范围/模式做了收窄")


class ConceptView(ConceptItem):
    """概念读取视图：自有声明 + 派生继承属性（spec 005）。

    ``attributes`` 仍只含本概念自有声明（写回不会把继承项固化成自有属性）；
    ``inherited_attributes`` 是只读派生结果，供设计面置灰展示与运行面约束回溯。
    """

    inherited_attributes: list[InheritedAttributeItem] = Field(
        default_factory=list, description="继承属性（已合成收窄，只读）"
    )


class ObjectRelationItem(BaseModel):
    name: str = Field(..., description="关系名")
    source: str = Field(..., description="源概念")
    target: str = Field(..., description="目标概念")
    cardinality: str = Field(
        DEFAULT_CARDINALITY,
        description="基数（源端多重性 : 目标端多重性）：`{min}..{max} : {min}..{max}`，"
        "min 为非负整数、max 为正整数或 `*` 且 min <= max，如 `1..1 : 1..*`、`0..1 : 1..1`",
    )
    source_attr: str = Field("", description="关联概念属性-源端（源概念.属性）")
    target_attr: str = Field("", description="关联概念属性-目标端（目标概念.属性）")
    description: str = Field("", description="关系说明")
    title: str = Field("", description="中文名")

    relation_type: list[str] = Field(
        default_factory=list,
        description="关系类型（可多选，大驼峰）：Asymmetric/Symmetric/Transitive/Functional/InverseFunctional；"
        "读时兼容存量蛇形写法",
    )

    @field_validator('cardinality', mode='before')
    @classmethod
    def coerce_cardinality(cls, v: any) -> str:
        return normalize_cardinality(v)

    @field_validator('relation_type', mode='before')
    @classmethod
    def coerce_relation_type(cls, v: any) -> list[str]:
        """关系类型规范化：归一为大驼峰 → 值域外丢弃 → 去重保序（不阻断保存）。"""
        if v is None:
            return []
        if isinstance(v, str):
            v = [v]
        if not isinstance(v, list):
            return []
        out: list[str] = []
        for t in v:
            canon = _RELATION_TYPE_CANON.get(str(t).strip().lower())
            if canon and canon not in out:
                out.append(canon)
        return out


class ConceptRelationItem(BaseModel):
    """概念关系（类级公理）：SubClassOf / EquivalentClass / DisjointWith，单选，无基数。

    单一权威口径（2026-10-19）：
    - ``SubClassOf`` 的成员关系只来自 ``concepts[].sub_class_of``；本节的 SubClassOf 条目
      仅作为「关联概念属性」的持久化锚点，读写时由 ``services.concept_relations`` 派生/合并；
    - ``EquivalentClass`` / ``DisjointWith`` 完全由本节落盘（对称关系只登记一条）。
    """

    name: str = Field(..., description="概念关系名（SubClassOf 由后端派生）")
    title: str = Field("", description="中文名")
    relation_type: str = Field("", description="概念关系类型：SubClassOf / EquivalentClass / DisjointWith")
    source: str = Field("", description="源概念（SubClassOf = 子概念）")
    target: str = Field("", description="目标概念（SubClassOf = 父概念）")
    source_attr: str = Field("", description="关联概念属性-源端（选填）")
    target_attr: str = Field("", description="关联概念属性-目标端（选填，与源端同填同空）")
    description: str = Field("", description="关系说明")

    @field_validator('relation_type', mode='before')
    @classmethod
    def coerce_concept_relation_type(cls, v: any) -> str:
        """概念关系类型规范化：兼容大小写/蛇形写法，值域外归一为空串（由业务层拦截）。"""
        key = str(v).strip().lower() if v is not None else ""
        return _CONCEPT_RELATION_CANON.get(key, "")


class BehaviorItem(BaseModel):
    """本体行为。

    行为关联概念**唯一**（``related_concept`` 标量）；command 行为可声明状态机跃迁
    ``from_status`` → ``to_status``，取值来自关联概念 ``status`` 属性的 ``constraint.enum``
    （强耦合校验见 ``services/validators.py``：越界 → 400）。

    字段名 2026-12-12 由 ``concept`` 改为 ``related_concept``（与"函数关联概念"
    ``FunctionItem.related_concepts`` 语义区分）；旧键读时迁移见 ``migrate_related_concept``。
    """

    name: str = Field(..., description="行为名称")
    description: str = Field("", description="行为描述")
    op_type: str = Field("", description="操作类型（command/query）")
    params: dict = Field(default_factory=dict, description="输入参数")
    response: dict = Field(default_factory=dict, description="返回结构 (JSON)")
    related_concept: str = Field("", description="关联概念（唯一）")
    title: str = Field("", description="中文名")
    from_status: str = Field("", description="源状态：command 状态机跃迁起点（取自关联概念 status 枚举）")
    to_status: str = Field("", description="目标状态：command 状态机跃迁终点（取自关联概念 status 枚举）")

    @field_validator('op_type', mode='before')
    @classmethod
    def coerce_op_type(cls, v: any) -> str:
        """操作类型规范化：仅 command/query 为合法值，值域外（含空）归一为空串。

        与 relation_type / type / cardinality 同为「值域类静默归一」；
        空串的语义由 ``services._resolve_op_type`` 统一推导为 query（前端 resolveOpType 同口径）。
        大小写不敏感（``Command`` / ``QUERY`` 按合法值收敛），避免手误把写操作静默退化为只读；
        空串且带写操作特征的组合由 ``services.validators.validate_op_type`` 在业务层拦截（400）。
        """
        s = str(v).strip().lower() if v is not None else ""
        return s if s in ("command", "query") else ""

    @model_validator(mode='before')
    @classmethod
    def migrate_related_concept(cls, v: any) -> any:
        """行为关联概念的读时迁移（三态，优先级从高到低）。

        1. ``related_concept``（新，2026-12-12 起）：原样保留；
        2. ``concept``（2026-10 口径标量）：映射为新字段；
        3. ``related_concepts``（更旧数组，spec 003 前）：取首个，多元素记 warning。

        写盘只落 ``related_concept``（``model_dump`` 不含旧键），首存即完成升级。
        **勿混淆**：此处的 ``related_concepts`` 是**行为**的历史字段；函数侧
        ``FunctionItem.related_concepts``（关联概念数组）仍保留原名，不在本迁移内。
        """
        if not isinstance(v, dict):
            return v
        if 'related_concept' in v:
            return v
        if 'concept' in v:
            rest = {k: val for k, val in v.items() if k != 'concept'}
            rest['related_concept'] = str(v.get('concept') or "")
            return rest
        legacy = v.get('related_concepts')
        if legacy is None:
            return v
        if isinstance(legacy, str):
            legacy = [legacy]
        if isinstance(legacy, list) and len(legacy) > 1:
            logger.warning("行为 %s 的 related_concepts 含 %d 个元素，迁移取首个", v.get('name'), len(legacy))
        rest = {k: val for k, val in v.items() if k != 'related_concepts'}
        rest['related_concept'] = str(legacy[0]) if isinstance(legacy, list) and legacy else ""
        return rest


# ─── 规则设计（rule_design，spec 007）────────────────────────────────────────
# 设计期表达：把关联函数的判断条件组合成可读逻辑，运行期（agent）**不消费**。
# 运算符 → 取值个数（-1 = 至少 1 个；0 = 无取值；其余为精确个数）
RULE_OPERATOR_ARITY = {
    'eq': 1, 'ne': 1,
    'gt': 1, 'gte': 1, 'lt': 1, 'lte': 1, 'between': 2,
    'contains': 1, 'not_contains': 1, 'starts_with': 1, 'ends_with': 1, 'matches': 1,
    'in': -1, 'not_in': -1,
    'empty': 0, 'not_empty': 0,
}
# 运算符 → 适用字段类型（None = 不限；字段未声明 type 时同样不限）
RULE_OPERATOR_FIELD_TYPES = {
    'gt': ('number', 'integer'), 'gte': ('number', 'integer'),
    'lt': ('number', 'integer'), 'lte': ('number', 'integer'),
    'between': ('number', 'integer'),
    'contains': ('string', 'array'), 'not_contains': ('string', 'array'),
    'starts_with': ('string',), 'ends_with': ('string',), 'matches': ('string',),
    'in': ('string', 'number', 'integer'), 'not_in': ('string', 'number', 'integer'),
}
# 组间 / 组内组合方式
RULE_COMBINE_VALUES = ('and', 'or')


class RuleConditionItem(BaseModel):
    """规则设计中的一条判断条件（设计期表达）。

    强耦合校验（函数必须在该规则的关联函数中、字段必须由该函数声明、
    运算符与取值个数匹配）在业务层 ``services.validators.validate_rule_design``，
    本层只做值域归一（非法 → 空串，由业务层 400 拦截）。
    """

    function: str = Field("", description="关联函数名（必须在该规则的 related_functions 内）")
    field: str = Field("", description="函数返回字段路径（相对统一信封 data；支持 a.b 与 items[].c）")
    operator: str = Field("eq", description="比较运算符（RULE_OPERATOR_ARITY 的键）")
    values: list[str] = Field(default_factory=list, description="取值（字符串；个数由运算符决定）")

    @field_validator('operator', mode='before')
    @classmethod
    def coerce_operator(cls, v: any) -> str:
        s = str(v).strip().lower() if v is not None else ""
        return s if s in RULE_OPERATOR_ARITY else ""

    @field_validator('values', mode='before')
    @classmethod
    def coerce_values(cls, v: any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, (list, tuple)):
            return [str(x) for x in v if x is not None]
        return [str(v)]


class RuleConditionGroupItem(BaseModel):
    """规则设计的一个条件组（组内 AND/OR）。"""

    combine: str = Field("and", description="组内组合方式（and/or）")
    conditions: list[RuleConditionItem] = Field(default_factory=list, description="条件列表")

    @field_validator('combine', mode='before')
    @classmethod
    def coerce_combine(cls, v: any) -> str:
        s = str(v).strip().lower() if v is not None else ""
        return s if s in RULE_COMBINE_VALUES else ""


class RuleDesignItem(BaseModel):
    """规则设计：组间 AND/OR + 若干条件组 + 两段结果说明（≤30 字）。"""

    combine: str = Field("and", description="组间组合方式（and/or）")
    groups: list[RuleConditionGroupItem] = Field(default_factory=list, description="条件组")
    pass_message: str = Field("", description="条件成立的结果说明（≤30 字）")
    fail_message: str = Field("", description="条件不成立的结果说明（≤30 字）")

    @field_validator('combine', mode='before')
    @classmethod
    def coerce_combine(cls, v: any) -> str:
        s = str(v).strip().lower() if v is not None else ""
        return s if s in RULE_COMBINE_VALUES else ""


class RuleDesignGenerateRequest(BaseModel):
    """规则设计智能生成的输入（spec 008）：上下文 = 规则描述 + 该规则的**全部**关联函数。

    字段名与 `RuleItem` 对齐，避免两套语义；`related_functions` 由前端传当前草稿的全部函数，
    后端校验其存在性后作为白名单，LLM 不得引入其它函数。
    """

    rule_name: str = Field("", description="规则英文名（可为空，仅用于上下文）")
    title: str = Field("", description="规则中文名")
    description: str = Field("", description="规则描述（生成的主要依据）")
    position: str = Field("", description="介入位置（前置/后置）")
    behavior: str = Field("", description="绑定行为（唯一）")
    related_functions: list[str] = Field(default_factory=list, description="该规则的全部关联函数")


class RuleDesignGenerateResponse(BaseModel):
    """智能生成结果：仅草稿，不落盘（由人工确认后随规则保存）。"""

    rule_design: RuleDesignItem
    warnings: list[str] = Field(default_factory=list, description="被修边/忽略项的说明")
    dropped_conditions: int = Field(0, description="被丢弃的条件条数")
    model: str = Field("", description="实际使用的模型名")
    elapsed_ms: int = Field(0, description="生成耗时（毫秒）")


class RuleItem(BaseModel):
    """本体规则：附着于行为的约束逻辑。

    2026-09-30 口径 B（类型即角色 → 真阻断）：
    - 规则的约束逻辑由 ``related_functions``（关联函数）承载，可含**本体函数与公共函数**；
      其中**本体函数且 ``type=VALIDATION``（逻辑验证）者为「判断函数」**——运行期由 agent 侧规则闸
      在主行为工具调用前核查其统一信封返回值 ``data.pass/reason``：``pass=false`` 或缺失 ``pass``
      （fail-closed）即拒绝主行为（真阻断）；其余函数（CALCULATION 等本体函数 / 公共函数）只要求
      执行过（留痕审计）。
    - ``data_supplements``：按关联函数声明关联的概念（``related_concepts``）推出对应 query 行为（前端自动推导，可手工增减）。
    - 旧条件树字段已退役（字段移除，不再读时兼容）；旧 ``check_functions`` 读时并入
      ``related_functions``（口径 B 取消独立裁决函数字段——角色由函数类型承载）。
    - ``rule_design``（2026-10-31，spec 007）：组间/组内 AND-OR 的条件组合 + 两段结果说明，
      属**设计期表达**，运行期（agent 规则闸 / MCP 编译）**不消费**——闸门仍只认 ``related_functions``。
    - 绑定行为唯一（``behavior`` 标量）口径不变。
    """

    name: str = Field(..., description="规则名")
    description: str = Field("", description="规则描述")
    behavior: str = Field("", description="绑定行为（唯一）")
    related_functions: list[str] = Field(default_factory=list, description="关联函数（本体函数∪公共函数；本体且 type=VALIDATION 者为判断函数，返回 data.pass/reason 并参与真阻断）")
    title: str = Field("", description="中文名")
    position: str = Field("", description="介入位置（前置/后置）")
    data_supplements: list[str] = Field(default_factory=list, description="数据补充（可多选 query 行为；自动推导自关联函数声明的关联概念，可手工增减）")
    rule_design: RuleDesignItem | None = Field(None, description="规则设计（设计期表达：条件组合 + 结果说明；运行期不消费）")

    @field_validator('rule_design', mode='before')
    @classmethod
    def coerce_rule_design(cls, v: any) -> any:
        # 存量/外部写入的字符串形态视为无设计（与 constraint 的自由文本口径一致）
        if v is None or isinstance(v, str):
            return None
        return v

    @field_validator('rule_design')
    @classmethod
    def compact_rule_design(cls, v: RuleDesignItem | None) -> RuleDesignItem | None:
        """空条件组剔除；整段无内容（无组、无文案）→ None，避免 YAML 落一串空结构噪音。"""
        if v is None:
            return None
        v.groups = [g for g in v.groups if g.conditions]
        if not v.groups and not (v.pass_message or '').strip() and not (v.fail_message or '').strip():
            return None
        return v

    @model_validator(mode='before')
    @classmethod
    def migrate_rule_fields(cls, v: any) -> any:
        """读时迁移（口径同项目既有惯例）：
        ① 旧字段 related_behaviors（数组）→ behavior（标量）：取唯一元素；
        ② 旧字段 check_functions（裁决函数列表，2026-09-30 口径 B 已取消）→ 并入 related_functions
           （角色改由函数类型承载：VALIDATION 型本体函数即判断函数）。
        """
        if not isinstance(v, dict):
            return v
        if 'related_behaviors' in v and 'behavior' not in v:
            legacy = v.get('related_behaviors') or []
            if isinstance(legacy, str):
                legacy = [legacy]
            if isinstance(legacy, list) and len(legacy) > 1:
                logger.warning("规则 %s 的 related_behaviors 含 %d 个元素，迁移取首个", v.get('name'), len(legacy))
            v = {**v, 'behavior': str(legacy[0]) if isinstance(legacy, list) and legacy else ""}
        if 'check_functions' in v:
            legacy_checks = v.get('check_functions') or []
            if isinstance(legacy_checks, str):
                legacy_checks = [legacy_checks]
            current = v.get('related_functions') or []
            if isinstance(current, str):
                current = [current]
            merged = [f for f in [*current, *legacy_checks] if f]
            v = {k: val for k, val in v.items() if k != 'check_functions'}
            v = {**v, 'related_functions': list(dict.fromkeys(merged))}
        return v


class SecurityItem(BaseModel):
    """行为安全管控配置（独立存放于 securities.yaml，与安全页签列一一对应，六字段齐全）。

    title/op_type 为反范式快照字段：保存时由后端从 behaviors + data_engines 重新推导
    覆盖写入（只读，API 传入值无效），保证与行为定义永不漂移。
    scope: 权限范围，恒为数组（类型稳定）：['everyone']=所有用户（默认）、['disable']=全部禁用、
    ['用户名', ...]=用户或组织白名单（后续用户表落地后使用）。旧标量形态（scope: everyone）加载时自动包成单元素数组。
    confirm: true=执行前弹窗人工确认（command 行为默认），false=显式关闭。
    文件为全花名册：每个行为恒定一条记录（保存时自动增删同步），全字段恒落盘。
    旧格式加载时自动迁移：audit_content→confirm_content，audit_node 废弃；
    ontology.yaml 旧 securities 段在 securities.yaml 缺失时读时回退，保存后彻底剥离。
    """
    action_name: str = Field(..., description="行为名称（选自行为列表）")
    title: str = Field("", description="行为中文名（保存时后端从行为定义刷新，只读快照）")
    op_type: str = Field("", description="操作类型 command/query（保存时后端推导刷新，只读快照）")
    scope: list[str] = Field(default_factory=lambda: ["everyone"], description="权限范围（恒数组）：everyone=所有用户（默认）/disable=全部禁用/用户或组织白名单（后续）")
    confirm: bool = Field(True, description="人工确认：true=执行前弹窗确认，false=显式关闭")
    confirm_content: str = Field("", description="确认内容（弹窗提示文案，留空用通用文案）")

    @field_validator('scope', mode='before')
    @classmethod
    def coerce_scope(cls, v: any) -> any:
        # 兼容旧标量形态：str → 单元素数组
        if isinstance(v, str):
            return [v]
        return v

    @field_validator('scope')
    @classmethod
    def validate_scope(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("权限范围不能为空：至少保留 everyone")
        # everyone/disable 为互斥特殊值：只能单独选择，不得与其他值（含彼此）共存；用户名之间可多选
        if len(v) > 1 and {'everyone', 'disable'} & set(v):
            raise ValueError("权限范围非法：everyone/disable 只能单独选择，不能与其他值共存")
        return v

    @model_validator(mode='before')
    @classmethod
    def migrate_legacy(cls, v: any) -> any:
        if isinstance(v, dict) and 'audit_content' in v and 'confirm_content' not in v:
            v = {**v, 'confirm_content': v.get('audit_content') or ''}
        return v


class FunctionItem(BaseModel):
    name: str = Field(..., description="函数名称")
    title: str = Field("", description="中文名")
    description: str = Field("", description="描述/计算逻辑")
    related_concepts: list[str] = Field(default_factory=list, description="关联概念")
    params: dict = Field(default_factory=dict, description="输入参数")
    response: dict = Field(default_factory=dict, description="返回结构")
    code_file: str = Field("", description="函数代码文件路径（functions/函数名.py）")
    type: str = Field("", description="函数类型：TRANSFORMATION/CALCULATION/DERIVATION/VALIDATION/MODEL")

    @field_validator('type', mode='before')
    @classmethod
    def coerce_function_type(cls, v: any) -> str:
        """函数类型规范化：值域外归一为空串（不推断、不阻断）。"""
        s = str(v) if v is not None else ""
        return s if s in FUNCTION_TYPES else ""


class TargetApiConfig(BaseModel):
    """目标 MCP 工具配置（引擎唯一形态 = MCP；url/method 属已删除的 HTTP 型，2026-10-31 移除）。

    结构（输入/输出字段）**不落盘**：唯一权威是工具自身的 inputSchema/outputSchema，
    设计期由 ``/api/mcp-probe/tools`` 实时探询，运行期由执行器直连工具（映射只换名，不校验 schema）。

    只保留**有消费者**的字段（章程 VI）：``server_url`` / ``tool_name`` 决定调到哪个工具（执行器与
    ``tool_contract.is_engine_ready`` 共用），``output_fields`` 是前端输出字段下拉的兜底名单，
    ``envelope`` / ``headers`` 由执行器解信封与鉴权时读取。
    （历史字段 ``data_source_name`` / ``api_name`` 已于 2026-12-08 移除：只写不读。）
    """
    # 下游 MCP 服务与工具（落盘自包含，不引用外部注册表；引擎唯一形态=MCP）
    server_url: str = Field("", description="下游 MCP 服务地址（Streamable HTTP 端点，必填）")
    tool_name: str = Field("", description="下游 MCP 工具名（必填）")
    output_fields: list[str] = Field(default_factory=list, description="目标输出字段（无 outputSchema 时手工/试调录入，设计期参照）")
    envelope: str = Field("auto", description="目标返回信封口径：auto | success_data_error | none（第三方 MCP 形状不受控时显式覆盖）")
    headers: dict = Field(default_factory=dict, description="连接下游 MCP 携带的 HTTP 头（远程鉴权，可选）")

    @field_validator("envelope", mode="before")
    @classmethod
    def _norm_envelope(cls, v):
        """值域外静默归一为 auto（值域类由 Pydantic 归一，不抛 422）。"""
        return v if v in ("auto", "success_data_error", "none") else "auto"


class DataEngineItem(BaseModel):
    """数据引擎 — 本体行为与目标 MCP 工具映射（SQL/HTTP 型已删除，2026-09-07）"""
    name: str = Field(..., description="数据引擎名称")
    title: str = Field("", description="中文名（= 所属行为的中文名；保存时按 behavior_name 同步）")
    behavior_name: str = Field(..., description="本体行为名称")
    target: TargetApiConfig = Field(default_factory=TargetApiConfig)
    input_mapping: dict = Field(default_factory=dict, description="输入映射 {ontology_param: target_param}")
    output_mapping: dict = Field(default_factory=dict, description="输出映射 {ontology_field: target_field}")


class OntologyData(BaseModel):
    """本体完整数据结构，对应 YAML 文件内容。"""
    metadata: dict = Field(default_factory=dict, description="元数据（名称、来源等）")
    concepts: list[ConceptItem] = Field(default_factory=list)
    concept_relations: list[ConceptRelationItem] = Field(
        default_factory=list, description="概念关系（类级公理）：SubClassOf / EquivalentClass / DisjointWith"
    )
    object_relations: list[ObjectRelationItem] = Field(
        default_factory=list, description="对象关系（实例级有向边）"
    )
    functions: list[FunctionItem] = Field(default_factory=list, description="函数列表")
    behaviors: list[BehaviorItem] = Field(default_factory=list)
    rules: list[RuleItem] = Field(default_factory=list)
    securities: list[SecurityItem] = Field(default_factory=list)
    data_engines: list[DataEngineItem] = Field(default_factory=list)

    @model_validator(mode='before')
    @classmethod
    def migrate_object_relations(cls, v: any) -> any:
        """旧键 ``relations``（2026-12-12 前的一级节名）→ ``object_relations``。

        改名是落盘契约变更：存量 ontology.yaml / 需求分片仍是 ``relations``，
        读时统一映射；写盘只落新键（``model_dump`` 不含已废弃字段），首存即完成升级。
        新旧键同时存在时以 ``object_relations`` 为准（新键优先）。
        """
        if isinstance(v, dict) and 'relations' in v and 'object_relations' not in v:
            legacy = v.get('relations') or []
            rest = {k: val for k, val in v.items() if k != 'relations'}
            rest['object_relations'] = legacy
            return rest
        return v


# ─── YAML file list ───────────────────────────────────────────────────────────

class YamlFileOut(BaseModel):
    path: str
    content: str
    updated_at: str = ""