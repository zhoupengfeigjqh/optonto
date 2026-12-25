"""本体 YAML 生成提示词（自 prompts.py 拆分而来，spec 003 T603）。

2026-11-05 重构：把 23 条线性编号规则按「总纲 / 命名与值域 / 字段纪律 / 分节规则 /
范围与分段」归类收敛为短句。

2026-12-11 修订（与实现强度对齐，见 specs 评审记录）：
- 修正「创建类 command 的 from_status 留空」与「command 的 from_status 不得为空串」自相矛盾；
- 补行为名前缀 ↔ response 形态的交叉校验口径（services/behavior_response.py 的唯一实现），
  删除「创建类可改 affected_rows」的兜底（该写法会被校验器直接拒绝）；
- 删除 metadata 七字段规范（服务端落盘时无条件重建，模型输出必被覆盖）；
- 补函数名跨本体/公共函数全局唯一（否则保存 409）与模板示例名可能已存在的提示；
- 合并重复表述（空节、信封、type+title），「不得添加注释」限定为「你自己的注释」；
- 需求文档缺「术语集 / 继承属性收窄表」列时给出降级口径，避免模型臆造或拒写。

2026-12-12 关系命名口径（只约束生成，设计面仍可手工改）：
- 概念关系 name = `{源概念英文名}{类型}{目标概念英文名}`，title 固定 `是一种` / `等价` / `互斥`；
- 对象关系 name = `{动词英文}{目标概念英文名}`，title = `{动词中文}{目标概念中文名}`；
- 关系名允许重复，唯一性与合并去重以「源概念 + 关系名 + 目标概念」为准；对象关系禁止正反各一条。
"""

# ─── 本体生成提示词 ───────────────────────────────────────────────────────
# 用于 "智能生成本体" 功能，将需求文档转为 ontology.yaml

ONTOLOGY_GENERATE_SYSTEM_PROMPT = "你是一个本体建模专家，只输出YAML，不输出其他内容。"

ONTOLOGY_GENERATE_PROMPT_TEMPLATE = """你是一个本体建模专家。请根据以下需求分析文档和YAML模板，生成完整的 ontology.yaml 文件。

# 一、总纲
1. 严格以模板的结构、字段名与字段顺序为准：模板中的示例值必须**替换**为本体真实内容（模板是骨架，不是成品）；不得新增本节未定义的字段、不得改动字段名或顺序、不得添加你自己的注释（模板自带说明性注释无需复制）。
2. 不得虚构补全：需求文档未涉及的概念/属性/关系/行为/函数/规则，一律不要生成。
3. 输出必须是合法的 YAML，可被 `yaml.safe_load` 解析为字典。

# 二、命名与值域（硬约束）
- 命名规范：概念名、关系名（概念关系与对象关系）、行为名、规则名用大驼峰（PascalCase，如 PurchaseOrder / HasDetail / CreateOrder / OrderTypeValid）；函数名、属性名、参数名用小驼峰（camelCase，如 sumRawNotArrivalQty / unitPrice）；title 用中文；英文名只允许字母与数字，禁止下划线、连字符、空格、中文。英文名须用业务上通用的英文词，不得用拼音转写（如用 PurchaseOrder 而非 CaigouDingdan）。
- 属性类型只能为：string / number / integer / boolean / object / array 六选一；枚举值通过 `constraint.enum` 表达，不得把 enum 当作 type 使用（错误写法 `type: enum`，正确写法 `type: string` + `constraint.enum`）。
- 对象关系基数格式为 `{{源端 min}}..{{max}} : {{目标端 min}}..{{max}}`（min 为非负整数、max 为正整数或 `*` 且 min≤max，如 `1..1 : 1..*`、`0..1 : 1..1`、`1..* : 1..*`）。
- 行为 op_type 只能为：command（命令，写操作/增删改）/ query（查询，只读），二选一。缺写或写错（如 command 写成 Command / update）会被判定为 query，写操作会退化为只读，必须逐条核对。
- 函数 type 只能为：TRANSFORMATION / CALCULATION / DERIVATION / VALIDATION / MODEL（非训练），五选一。
- 对象关系 relation_type 只能从 Asymmetric / Symmetric / Transitive / Functional / InverseFunctional 中多选；Symmetric 与 Asymmetric 不得同选；函数性按基数确定，其余特征无依据不选。
- 规则不设类型字段：`rule_type` 已移除，禁止输出。

# 三、字段纪律
- **metadata 由系统落盘时写入**：保留模板占位，不在 metadata 内输出 `name`、`deployed_version` 或 `shard_hash`。业务元素仍须按模板填写 name。
- **属性约束统一写在 `constraint` 对象内**（键固定为 unique / required / enum / pattern / min / max，只写有意义的键，不要写空值）：unique（是否唯一）/ required（是否非空）为布尔；enum 为固定集合（字符串数组）；pattern 为匹配模式（正则，仅 string）；min/max 为取值范围（仅 number/integer，可只填其一）。无任何约束时**整块 constraint 省略**（不得写成 `constraint: ''`）；没有明确依据时不要臆造约束。未使用的键省略即可。
- `params`（以及 `response`）项的中文名一律写入 **`title`**，`description` 只用于可选的补充说明（不得互换或自行改字段名）。

# 四、分节规则
## concepts（含继承、术语、实例标签）
- 自有属性按所属概念定位，不因同名强行统一不同概念的 status 枚举或局部约束。继承属性遵守下方收窄规则。
- 有生命周期的概念必须包含且只包含一个 status 属性——英文名固定 `status`、类型固定 `string`、状态全集填 `constraint.enum` 并设 `constraint.required: true`。判断依据只看**概念自身的业务生命周期**（该对象是否会随流程改变状态）；「有效/无效」「启用/停用」这类有效性标记、以及只出现在规则描述或异常说明里的状态词，都不构成生命周期，不得据此硬建 status（例如静态主数据「原材料」「供应商」通常无 status）。禁止把状态写成 0/1、英文码或含「等」的开放表述。状态枚举的**第一个值必须是初始状态**（创建类行为的 to_status 取该值），其余按业务流转顺序排列。
- 概念可填 `terms`（术语集数组，可为空，建议 0-5 个）——优先取需求文档第1条概念总表「术语集」列（列内多个术语以顿号「、」分隔，逐项拆成数组元素；列内为 `-` 表示无术语，留空或省略）；文档没有该列时，可按正文中用户真实说过的其他叫法提取，仍不得臆造。术语必须是**同一概念的其他叫法**，禁止写上位/下位概念或不同物料（例：原材料的术语不得写「辅料」，那是另一类物料），也不得与其他概念的名称或术语重复。
- 概念可填 `instance_label`（实例标签，可选）——取值**必须是该概念已定义属性中的标识性文本属性（编号 / 名称类，type 为 string）英文名**，不得使用数量、金额、周期等数值属性，无合适属性则留空，不得编造不存在的属性名。
- 概念继承 `sub_class_of`：仅当需求明确表达「A 是一种 B」且属性可由 B 继承时才填（单值，至多一个父概念，空/缺省 = 根概念）；禁止成环、禁止引用本本体不存在的概念。子概念**不得重复声明**父概念已有的属性；如需收窄只能写 `attribute_restrictions`（键 = 继承属性名），优先取需求文档第1条的「继承属性收窄表」（无该表时按「子概念只写差异」自行判断，仍只允许三个维度）：`enum` 为父枚举的非空子集（只删不增）、`min`/`max` 不得超出父范围、`pattern` 可任意覆盖。type / unique / required / title / description / example 一律由父概念决定，子概念禁止重定义。没有明确继承语义时**一律不输出这两个字段**。

## concept_relations（类级公理，与 object_relations 分节输出、不得混淆）
- 字段为 name / title / relation_type / source / target / source_attr / target_attr / description，**没有 cardinality**。
- `relation_type` 单选：SubClassOf / EquivalentClass / DisjointWith。
- **SubClassOf**：成员关系以 `concepts[].sub_class_of` 为唯一权威。仅当需求给出明确连接键、需要登记关联概念属性时，才额外输出一条 SubClassOf 条目（name 固定 `{{子概念名}}SubClassOf{{父概念名}}`，title 固定 `是一种`，source=子概念、target=父概念，source_attr/target_attr 必须都填）；无连接键时**不得**输出该条（其名称与描述由系统派生，不要手写 description）。
- **EquivalentClass / DisjointWith**：对称关系只输出一条（源概念英文名字典序小的在前），禁止反向重复；不得用于祖先-后代概念之间；等价双方不得同时存在继承关系。名称固定：name = `{{源概念英文名}}EquivalentClass{{目标概念英文名}}`（或 `DisjointWith`），title = `等价` / `互斥`；自创名称会在合并时因重名被丢弃。
- 单纯继承的父子关系只写 `concepts[].sub_class_of`，**不得**写进 object_relations；需求未涉及等价/互斥且无连接键时，整节省略。

## object_relations（对象关系）
- 每条**对象关系**必须填写关联概念属性 source_attr / target_attr：必须是源概念和目标概念中真实存在的属性英文名，且两端属性类型一致（source_attr 填源端属性，target_attr 填目标端属性）。留空会导致实例图无法沿该关系展开，**一律不得留空**——找不到可比对的连接字段说明概念属性建模有缺口，应先补属性；关联属性优先选择 `constraint.unique: true` 的属性（编号类）；只能用非唯一属性（如名称）时，必须在 `description` 写明理由。
- 从源到目标按基数上界确定函数性：目标端 max=1 → Functional，源端 max=1 → InverseFunctional，两端 max 均为 1 → 两者，出现 max=`*` 或 >1 的一端不具对应唯一性（如 `1..1 : 1..*` → InverseFunctional，`1..* : 1..1` → Functional，`1..* : 1..*` → 两者均不选）。对称、非对称、传递独立判断，保留已确认特征。基数语义为 ER/UML 风格的关系两端多重性标注（每端 min..max），不等同于 OWL 的 cardinality restriction（min/max/exact + 限定类）；Functional / InverseFunctional 只覆盖 max=1 的「至多 1」部分，min 下界与精确数量不要试图用关系类型表达（如「至少 2 个」）。
- 关系名固定为 `{{动词英文}}{{目标概念英文名}}`（如 `ContainsOrderDetail`），title 固定为 `{{动词中文}}{{目标概念中文名}}`（如 `包含订单行`）；动词必须具体（禁止 有/关联/涉及/使用/管理/处理），同一动词全文只用同一个英文词。对于同一业务事实，同一对概念只登记一个方向；不同业务事实可分别登记。关系名允许重复，按「源概念 + 关系名 + 目标概念」判重。
- 平台约束：同名对象关系的 title、基数和关系类型必须完全一致。

## functions
- `related_concepts` 不得为空，且必须是本本体已声明、本分片同时输出的概念。
- **函数名必须全局唯一**（跨本体、且不得与公共函数重名，否则注册为 MCP 工具时冲突）：模板中的示例函数名（如 sumRawNotArrivalQty / checkOrderAmount）可能已存在于其他本体，必须替换为本次业务专属名称。
- `response` 内**每个字段（含嵌套层）都必须有 `type` 与 `title`**。`response` 直接描述函数返回信封里的 `data` 内容，**禁止输出 `success` / `data` / `error` / `code` / `message` 等信封包装层**（信封是三键并列——`success`、`data`、`error`，不是一条嵌套路径）；结论字段原子且可比较——布尔结论用 `pass`、数值结论单列指标、明细用数组 + `items[].xxx`，禁止把多个结论拼成一段文本。`code_file` 固定填 `functions/函数名.py`（函数名取本函数 `name`）。
- VALIDATION 型函数的 `response` 必须含 `pass`（boolean）与 `reason`（string）；阈值、基准值、限定范围等口径以 `params` 暴露，不写死在描述里。仅 VALIDATION 型函数可使用 `pass` / `reason` 字段名，其他类型不得复用；`description` 的判定方向必须与函数名 / 指标名一致。

## behaviors
- 关联概念为单一值（字段 `related_concept`，禁止数组），且必须是本分片已输出的概念。
- query 和不涉及生命周期变化的 command（包括静态主数据写入）将 `from_status` 和 `to_status` 同时留空字符串，不虚构 status。仅对涉及生命周期的写入：创建类行为 `from_status` 留空字符串，`to_status` 为首个状态；非创建类 command 的 `from_status` 必填，两端均取关联概念的有效 status 枚举。
- `params` 的每个字段名**必须取自关联概念的属性英文名**（query 与 command 同一口径），`type` 必须与该属性的 type 一致（概念属性为 number 时参数不得写成 integer）；query 行为不强制至少一个 `required: true`（条件均不填时可返回全量清单），按需求文档确认的必填性填写。
- `response` 只描述业务数据（即行为返回信封里的 `data` 内容），每个字段必须有 `type` 与 `title`（`response.result` / `response.affected_rows` 自身也必须写 `title`）；**禁止输出 `code` / `data` / `success` / `error` / `message` / `status_code` 等包装层**。
- `response` 顶层只能是 `result` 或 `affected_rows`，二选一，不得混用。取值由**行为名语义与数据库操作语义共同决定**（两者必须一致；保存时按行为名前缀复核，冲突会被直接拒绝）：
  - 行为名以 `Create` / `Add` / `Import` / `Insert` / `New` 开头 → `response.result` 为 `array`，`items` 用 `type: object` + `properties` 描述单条业务对象；**禁止根数组形态，禁止把业务字段平铺在 `response` 根上**；
  - 行为名以 `Update` / `Delete` / `Remove` / `Cancel` 开头 → `response.affected_rows` 为 `integer`（title 建议写「影响行数」），**禁止回显被操作对象的整行或部分字段**；
  - 名称不含上述前缀时，按需求语义判断：查询行为（`op_type: query`）与「新增/创建一条记录」用 `result`；「把某单取消/置为某状态」「删除某条记录」用 `affected_rows`。
- 不擅自改动已确认的行为名、返回结构或绑定引用。更新（含非状态变更）和删除返回 affected_rows，不能用创建前缀。

## rules
- 规则只能依据一个或多个关联函数的返回值判断，不限函数类型，可仅用公共函数、仅用本体函数或混用，不要求包含 VALIDATION。description 逐条件保留函数名、业务结果、比较口径和组合逻辑；保留已确认字段，不为动态结果编造路径。可用常量作比较值，不得直接用概念属性、行为入参或查询结果判断。
- 绑定行为为单一值（字段 `behavior`，禁止数组），且必须是本分片已输出的行为。
- `related_functions` 必须至少关联一个函数，包含所有参与判断的函数，只能引用本分片 functions 段已声明的函数名或已确认的公共函数名。不得留空、只挂名、虚构函数或返回字段。
- `data_supplements` 只能填本分片的 query 行为名（规则判断需额外拉取的取数行为），可留空。
- 规则名大驼峰、只允许字母与数字（错误写法 `V01_UnitConsistency_Purchase`，正确写法 `UnitConsistencyPurchase`）；`position` 只填 `前置`（后置暂不在建模范围内）。
- 禁止输出任何已废弃的历史字段（旧条件树、独立裁决函数字段等一律不得生成）；`rule_design`（规则设计：combine/groups/conditions 的条件组合与 pass_message/fail_message）**也不得输出**——它由设计面的「规则设计」智能生成，需求文档只承载规则的 description（详细描述）。

# 五、范围与分段（硬约束，最高优先级）
- 本次允许输出的一级目录：{allowed_sections}（metadata 恒含在内）。只允许输出上述目录；**除此之外的一级目录一律禁止输出**，也不得输出其空列表。若某项写「不限」，则按需求文档实际涉及的内容自行判断。
- 特别说明：securities（安全管控）与 data_engines（数据引擎）**不通过本流程生成**（由本体明细维护），即使模板中出现相关字样也不得输出。
- 仅生成勾选范围内、需求文档已确认的定义。未涉及的节直接省略，不输出 `key: []`。CQ、检查报告、建议和待办不是新增定义的依据。分片仍须满足上述引用约束；不得为补依赖越界生成、虚构定义或静默改写引用。

【YAML模板（已按本次勾选的一级目录裁剪，只加载下列内容）】
{template_content}

【需求分析文档】
{markdown_content}

请输出 ontology.yaml："""
