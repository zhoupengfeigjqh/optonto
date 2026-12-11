"""本体 YAML 生成提示词（自 prompts.py 拆分而来，spec 003 T603）。

2026-11-05 重构：把 23 条线性编号规则按「总纲 / 命名与值域 / 字段纪律 / 分节规则 /
范围与分段」归类收敛为短句，消除「空节省略」「status 口径」等重复表述；补上
securities / data_engines 范围说明（与 chat.py 的硬过滤兜底同口径）。
"""

# ─── 本体生成提示词 ───────────────────────────────────────────────────────
# 用于 "智能生成本体" 功能，将需求文档转为 ontology.yaml

ONTOLOGY_GENERATE_SYSTEM_PROMPT = "你是一个本体建模专家，只输出YAML，不输出其他内容。"

ONTOLOGY_GENERATE_PROMPT_TEMPLATE = """你是一个本体建模专家。请根据以下需求分析文档和YAML模板，生成完整的 ontology.yaml 文件。

# 一、总纲
1. 严格以模板的结构、字段名与字段顺序为准：模板中的示例值必须**替换**为本体真实内容（模板是骨架，不是成品）；不得增删字段、不得改动字段名或顺序、不得添加注释。
2. 不得虚构补全：需求文档未涉及的概念/属性/关系/行为/函数/规则，一律不要生成；模板中未出现的字段一律不得输出。
3. 输出必须是合法的 YAML，可被 `yaml.safe_load` 解析为字典。

# 二、命名与值域（硬约束）
- 命名规范：概念名、关系名（概念关系与对象关系）、行为名、规则名用大驼峰（PascalCase，如 PurchaseOrder / HasDetail / CreateOrder / OrderTypeValid）；函数名、属性名、参数名用小驼峰（camelCase，如 sumRawNotArrivalQty / unitPrice）；title 用中文；英文名只允许字母与数字，禁止下划线、连字符、空格、中文或拼音。
- 属性类型只能为：string / number / integer / boolean / object / array 六选一；枚举值通过 `constraint.enum` 表达，不得把 enum 当作 type 使用（错误写法 `type: enum`，正确写法 `type: string` + `constraint.enum`）。
- 基数只能为：1:N / N:1 / N:M / '1:1'。
- 行为 op_type 只能为：command（命令，写操作/增删改）/ query（查询，只读），二选一。
- 函数 type 只能为：TRANSFORMATION / CALCULATION / DERIVATION / VALIDATION / MODEL（非训练），五选一。
- 对象关系 relation_type 只能从 Asymmetric / Symmetric / Transitive / Functional / InverseFunctional 中多选（大驼峰；可只填一个、可留空），不得自造取值，也不得再写小写蛇形；Symmetric 与 Asymmetric 不得同选；无把握时留空。
- 规则不设类型字段：`rule_type` 已移除，禁止输出。

# 三、字段纪律
- **生成分片的 metadata 固定 7 个字段**，顺序不得调整，每个字段的值**原样引用**下方【来源信息】中给出的值，禁止改写、禁止留空：source_file｜source_thread｜created_at｜scenario_name｜scenario_id｜ontology_name｜ontology_id。**禁止输出 name 字段，也禁止新增任何其他字段**（`deployed_version` / `shard_hash` 由部署合并时系统自行写入，不属模型输出范围，不得输出、不得留空占位）。
- **属性约束统一写在 `constraint` 对象内**（键固定为 unique / required / enum / pattern / min / max，只写有意义的键，不要写空值）：unique（是否唯一）/ required（是否非空）为布尔；enum 为固定集合（字符串数组）；pattern 为匹配模式（正则，仅 string）；min/max 为取值范围（仅 number/integer，可只填其一）。无任何约束时**整块 constraint 省略**（不得写成 `constraint: ''`）；没有明确依据时不要臆造约束。未使用的键省略即可——系统落盘会补默认值，省略与否不影响校验。
- `params`（以及 `response`）项的中文名一律写入 **`title`**，`description` 只用于可选的补充说明（不得互换或自行改字段名）。
- **空节一律省略**：凡是没有内容的节，直接整节删除，禁止输出 `key: []` 这类空列表。

# 四、分节规则
## concepts（含继承、术语、实例标签）
- 有生命周期的概念必须包含且只包含一个 status 属性——英文名固定 `status`、类型固定 `string`、状态全集填 `constraint.enum` 并设 `constraint.required: true`；无生命周期的静态主数据概念可不含 status。禁止为凑合规而编造状态，禁止把状态写成 0/1、英文码或含「等」的开放表述。判别口诀：概念描述、行为返回字段或业务流程里出现「待入库 / 已入库 / 已取消 / 已下发」这类状态词，即视为有生命周期，必须建 status，不得漏建；状态枚举的**第一个值即初始状态**（创建类行为的 to_status 取该值）。
- 概念可填 `terms`（术语集数组，可为空，建议 0-5 个）——只能取需求文档第1条概念总表「术语集」列中的说法（列内多个术语以顿号「、」分隔，逐项拆成数组元素；列内为 `-` 表示无术语，留空或省略 `terms`），不得臆造、改写或在概念之间挪移；术语必须是**同一概念的其他叫法**，禁止写上位/下位概念或不同物料（例：原材料的术语不得写「辅料」，那是另一类物料）。
- 概念可填 `instance_label`（实例标签，可选）——取值**必须是该概念已定义属性中的标识性文本属性（编号 / 名称类）英文名**，不得使用数量、金额、周期等数值属性，无合适属性则留空，不得编造不存在的属性名。
- 概念继承 `sub_class_of`：仅当需求明确表达「A 是一种 B」且属性可由 B 继承时才填（单值，至多一个父概念，空/缺省 = 根概念）；禁止成环、禁止引用本本体不存在的概念。子概念**不得重复声明**父概念已有的属性；如需收窄只能写 `attribute_restrictions`（键 = 继承属性名），取值来源只能是需求文档第1条的「继承属性收窄表」，且只允许三个维度：`enum` 为父枚举的非空子集（只删不增）、`min`/`max` 不得超出父范围、`pattern` 可任意覆盖；收窄表中无对应条目时不得输出 `attribute_restrictions`。type / unique / required / title / description / example 一律由父概念决定，子概念禁止重定义。没有明确继承语义时**一律不输出这两个字段**。

## concept_relations（类级公理，与 relations 分节输出、不得混淆）
- 字段为 name / title / relation_type / source / target / source_attr / target_attr / description，**没有 cardinality**。
- `relation_type` 单选：SubClassOf / EquivalentClass / DisjointWith。
- **SubClassOf**：成员关系以 `concepts[].sub_class_of` 为唯一权威。仅当需求给出明确连接键、需要登记关联概念属性时，才额外输出一条 SubClassOf 条目（name 固定 `{{子概念名}}SubClassOf{{父概念名}}`，title 固定 `{{子概念中文名}} 是一种 {{父概念中文名}}`，source=子概念、target=父概念）；无连接键时不要输出该条。
- **EquivalentClass / DisjointWith**：对称关系只输出一条（源概念英文名字典序小的在前），禁止反向重复；不得用于祖先-后代概念之间；等价双方不得同时存在继承关系。
- 单纯继承的父子关系只写 `concepts[].sub_class_of`，**不得**写进 relations；需求未涉及等价/互斥且无连接键时，整节省略。

## relations（对象关系）
- 每条**对象关系**必须填写关联概念属性 source_attr / target_attr：必须是源概念和目标概念中真实存在的属性英文名，且两端属性类型一致；以「源概念.属性英文名 = 目标概念.属性英文名」的对应关系填写（source_attr 填源端属性，target_attr 填目标端属性）。关联属性优先选择 `constraint.unique: true` 的属性（编号类）；只能用非唯一属性（如名称）时，必须在 `description` 写明理由。
- `relation_type` 必须与基数自洽（站在「源→目标」方向理解）：`N:1`→Functional、`1:N`→InverseFunctional、`1:1`→两者都有、`N:M`→留空。

## functions
- `related_concepts` 不得为空；`response` 内**每个字段都必须有 `type` 与 `title`**。`response` 直接描述函数返回信封里的 `data` 内容，**禁止输出 `success` / `data` / `error` 等信封包装层**（信封是三键并列——`success`、`data`、`error`，不是一条嵌套路径；函数 `response` 即其中 `data` 的内容）；结论字段原子且可比较——布尔结论用 `pass`、数值结论单列指标、明细用数组 + `items[].xxx`，禁止把多个结论拼成一段文本。`code_file` 固定填 `functions/函数名.py`（函数名取本函数 `name`）。
- VALIDATION 型函数的 `response` 必须含 `pass`（boolean）与 `reason`（string）；阈值、基准值、限定范围等口径以 `params` 暴露，不写死在描述里。仅 VALIDATION 型函数可使用 `pass` / `reason` 字段名，其他类型不得复用；`description` 的判定方向必须与函数名 / 指标名一致。

## behaviors
- 关联概念为单一值（字段 `concept`，禁止数组）；command 行为必须填写 `from_status` / `to_status`，取值必须来自其关联概念 status 属性的 `constraint.enum`（创建类行为 `from_status` 留空）；query 行为两者留空。
- command 行为的 `from_status` / `to_status` **不得写成空串**：若关联概念没有 status 属性（没有生命周期状态枚举），说明概念建模有缺口，必须先补 status，不得生成状态字段为空的 command 行为。
- `params` 的每个字段名**必须取自关联概念的属性英文名**，`type` 必须与该属性的 type 一致（概念属性为 number 时参数不得写成 integer）；query 行为的 `params` **至少有一个 `required: true`** 的字段。
- `response` 只描述业务数据（即行为返回信封里的 `data` 内容），每个字段必须有 `type` 与 `title`（`response.result` / `response.affected_rows` 自身也必须写 `title`）；**禁止输出 `code` / `data` / `status_code` 等包装层**。
- `response` 的顶层形态由该行为的**数据库操作语义**决定（必须与运行时工具返回严格一致），**不得按 query / command 二分**：
  - 查询类行为（`op_type: query`）与**创建类** command 行为（产生一条新记录）：`response.result` 为 `array`，`items` 用 `type: object` + `properties` 描述单条业务对象；**禁止根数组形态，禁止把业务字段平铺在 `response` 根上**；
  - **状态变更 / 删除类** command 行为（把某条已有记录改成另一状态，或删除某条记录）：`response.affected_rows` 为 `integer`（`title` 必须写「影响行数」，不得写成「成功数量」「影响条数」等），**禁止输出被操作对象的整行或部分字段回显**。
- 判别口径：需求说「新增/创建一条记录」→ `result` 数组；说「把某单取消/置为某状态」「删除某条记录」→ `affected_rows`。
- 兜底口径：创建类默认声明 `result` 数组；若下游数据引擎接口没有回读列、只返回影响行数，则在数据引擎映射完成后改为 `affected_rows`——`response` 最终必须与运行时工具输出严格一致。

## rules
- 绑定行为为单一值（字段 `behavior`，禁止数组）；约束逻辑由 `related_functions`（关联函数列表）承载——只能引用本本体 functions 段已声明的函数名（或公共函数名）；其中**本体函数且 `type=VALIDATION` 者为判断函数**（运行期返回统一信封，`data` 内携带 `{{"pass": bool, "reason": str}}`；配置层 `response` 只写该 `data` 内容，即 `pass` / `reason` 直接位于 `response` 根上）；CALCULATION 等其他类型承担取数/计算。**规则必须关联至少一个函数**（本体函数或公共函数）：需求文档没有合适函数时不要生成该条规则，不得留空数组、不得硬凑函数。`data_supplements` 填规则判断需额外拉取的 query 行为名（可留空，前端按关联函数声明关联的概念自动推导）。规则名用大驼峰、只允许字母与数字（错误写法 `V01_UnitConsistency_Purchase`，正确写法 `UnitConsistencyPurchase`）；`position` 只填 `前置`（后置暂不在建模范围内）。
- 禁止输出任何已废弃的历史字段（旧条件树、独立裁决函数字段等一律不得生成）；`rule_design`（规则设计：combine/groups/conditions 的条件组合与 pass_message/fail_message）**也不得输出**——它由设计面的「规则设计」智能生成，需求文档只承载规则的 description（详细描述）；本提示词只约束需求生成分片，设计面保存时写入的 `rule_design` 属另一来源，不在本提示词约束范围内。

# 五、范围与分段（硬约束，最高优先级）
- 本次允许输出的一级目录：{allowed_sections}（metadata 恒含在内）。只允许输出上述目录；**除此之外的一级目录一律禁止输出**，也不得输出其空列表。若某项写「不限」，则按需求文档实际涉及的内容自行判断。
- 特别说明：securities（安全管控）与 data_engines（数据引擎）**不通过本流程生成**（由本体明细维护），即使模板中出现相关字样也不得输出。
- 需求文档可能只描述了本体的某一部分（例如只讨论「行为」）。请只生成文档中**实际涉及**的顶层列表节（concepts、concept_relations、relations、behaviors、functions、rules），其余节若文档未涉及则**直接整节省略，不得输出空列表 `key: []`，不得虚构补全**。已涉及字段的内部约束仍按上方要求执行。metadata 节恒需输出（按第三条填写，字段固定 7 项）。

【来源信息】
来源需求文件（source_file）：{source_file}
来源会话名称（source_thread）：{source_thread}
创建日期（created_at）：{created_at}
场景名（scenario_name）：{scenario_name}
场景ID（scenario_id）：{scenario_id}
本体名（ontology_name）：{ontology_name}
本体ID（ontology_id）：{ontology_id}

【YAML模板（已按本次勾选的一级目录裁剪，只加载下列内容）】
{template_content}

【需求分析文档】
{markdown_content}

请输出 ontology.yaml："""
