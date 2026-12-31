"""AI 初稿跨服务契约（唯一权威定义，core 与 ai-draft 引擎共用；仅依赖标准库）。

约束（方案 §3 / 章程 技术治理）：
- 阶段枚举、状态映射、交付判定、限额与白名单只在此处定义一份；
- core 通过 `services/draft_contract.py` 按文件路径加载本模块，引擎直接 import；
- 禁止按中文提示文本比较结果来决定交付或下载，判定只读 kind/code 等结构化字段。
"""

from __future__ import annotations

import hashlib
import os
import re
import unicodedata

# ─── 八阶段（步骤条、事件、归档共用）──────────────────────────────────────────

STAGES = [
    {"key": "input", "label": "任务初始化"},
    {"key": "atomize", "label": "CQ 原子化"},
    {"key": "terms", "label": "术语精炼"},
    {"key": "axioms", "label": "公理生成"},
    {"key": "tests", "label": "测试生成"},
    {"key": "generate", "label": "TBox 生成"},
    {"key": "validate", "label": "本地校验闭环"},
    {"key": "package", "label": "产出打包"},
]
STAGE_KEYS = [item["key"] for item in STAGES]
STAGE_LABELS = {item["key"]: item["label"] for item in STAGES}

# terms 阶段内的三个独立子调用（步骤条 terms 只占一格，展开可见三次调用）。
TERM_SUBCALLS = [
    {"key": "TermExtraction", "label": "术语抽取"},
    {"key": "TermIdentification", "label": "术语识别"},
    {"key": "TermRefinement", "label": "术语精炼"},
]

# MASEO 八个角色
AGENTS = [
    "CQAtomization",
    "TermExtraction",
    "TermIdentification",
    "TermRefinement",
    "AxiomGeneration",
    "TestGeneration",
    "OntoGeneration",
    "OntoCorrection",
]

# ─── 六项本地检查 ─────────────────────────────────────────────────────────────

TOOLS = [
    {"key": "syntax_check", "label": "语法检查", "sub": "RDF/XML 可解析"},
    {"key": "tbox_guard", "label": "TBox 闸门", "sub": "允许公理 / 零个体 / 图等价"},
    {"key": "cq_coverage", "label": "CQ 覆盖", "sub": "术语与关系来源"},
    {"key": "oops_scan", "label": "OOPS! 陷阱", "sub": "断网容器 29 条白名单"},
    {"key": "hermit_consistency", "label": "HermiT 一致性", "sub": "本地 OWLAPI / HermiT"},
    {"key": "themis_test", "label": "Themis 测试", "sub": "本地服务端引擎"},
]
TOOL_KEYS = [item["key"] for item in TOOLS]
TOOL_LABELS = {item["key"]: item["label"] for item in TOOLS}

# 校验顺序（方案 §7）
VALIDATION_ORDER = [
    "syntax_check",
    "tbox_guard",
    "cq_coverage",
    "oops_scan",
    "hermit_consistency",
    "themis_test",
]

# 必须通过才能导出主文件的检查（图等价与解析并入 tbox_guard）
MANDATORY_TOOLS = ("syntax_check", "tbox_guard", "hermit_consistency")

# 检查结果 kind（结构化，禁止用中文文本判定）
CHECK_KINDS = ("pass", "fail", "error", "skipped")
# 可选工具不可用/跳过时的原因码
SKIP_CODES = {
    "skipped_fast": "快速模式主动跳过",
    "skipped_option": "自定义模式关闭该环节",
    "skipped_no_valid_tests": "无有效测试表达式",
    "skipped_disabled": "检查未启用",
    "unsupported_syntax": "测试语法不在本地支持范围",
    "tool_unavailable": "本地检查容器或工具不可用",
    "tool_error": "检查执行异常",
}

# OOPS! 规则白名单（方案 §4）：允许 29 条，P38 仅文本；禁止 P37/P39/P40/P41 与未知编号。
OOPS_ALLOWED = [2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 19, 20, 21, 22,
                24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 38]
OOPS_FORBIDDEN = [37, 39, 40, 41]
# 按业务域降级为仅提示的规则：P10（缺互斥）在本项目领域不预设互斥语义，
# 且 OntoCorrection 不得凭空捏造 disjointWith，故即便检出 Important 也只记录不阻断。
OOPS_ADVISORY_RULES = {10}

# Themis 本地服务端引擎判定：只有 Passed 计通过。
THEMIS_VERDICTS = ("Passed", "Absent", "Undefined", "Conflict")
THEMIS_PASSED = "Passed"
_THEMIS_NAME = r"[\w-]+"
_THEMIS_TYPE = r"[\w:-]+"
_THEMIS_KEYWORDS = (
    "type|subclassof|disjointwith|equivalentto|domain|range|characteristic|"
    "some|only|min|max|exactly|and|or|that|class|property"
)
# 对齐 MASEO TestGeneration 的 Themis 表达式语法；关键字大小写不敏感，术语名保持原样。
THEMIS_SUPPORTED_PATTERNS = (
    re.compile(rf"^{_THEMIS_NAME}\s+type\s+(?:Class|Property)$", re.I),
    re.compile(rf"^{_THEMIS_NAME}\s+subclassof\s+{_THEMIS_NAME}$", re.I),
    re.compile(rf"^{_THEMIS_NAME}\s+subclassof\s+{_THEMIS_NAME}(?:\s+and\s+{_THEMIS_NAME})+$", re.I),
    re.compile(rf"^{_THEMIS_NAME}\s+subclassof\s+{_THEMIS_NAME}\s+some\s+{_THEMIS_NAME}"
               rf"(?:\s+(?:and|or)\s+{_THEMIS_NAME})*$", re.I),
    re.compile(rf"^{_THEMIS_NAME}\s+subclassof\s+{_THEMIS_NAME}\s+only\s+{_THEMIS_NAME}"
               rf"(?:\s+or\s+{_THEMIS_NAME})*$", re.I),
    re.compile(rf"^{_THEMIS_NAME}\s+subclassof\s+{_THEMIS_NAME}\s+(?:min|max|exactly)\s+\d+\s+{_THEMIS_NAME}$",
               re.I),
    re.compile(rf"^{_THEMIS_NAME}\s+disjointwith\s+{_THEMIS_NAME}$", re.I),
    re.compile(rf"^{_THEMIS_NAME}\s+equivalentto\s+{_THEMIS_NAME}$", re.I),
    re.compile(rf"^{_THEMIS_NAME}\s+domain\s+{_THEMIS_NAME}$", re.I),
    re.compile(rf"^{_THEMIS_NAME}\s+range\s+{_THEMIS_TYPE}$", re.I),
    re.compile(rf"^{_THEMIS_NAME}\s+characteristic\s+symmetricproperty$", re.I),
    # 关系三元组 <Class> <objectProperty> <Class> 与数据属性 <Class> <dataProperty> <datatype>；
    # 中间词不能是保留关键字，避免把 "Order some Task" 之类误判为关系表达式。
    re.compile(rf"^{_THEMIS_NAME}\s+(?!(?:{_THEMIS_KEYWORDS})\s+){_THEMIS_NAME}\s+{_THEMIS_TYPE}$", re.I),
)


def themis_syntax_supported(expression: str) -> bool:
    """本地 Themis 引擎支持的语法（对齐 MASEO TestGeneration 的表达式形式）。"""
    text = " ".join(str(expression or "").split())
    if not text:
        return False
    return any(p.match(text) for p in THEMIS_SUPPORTED_PATTERNS)


# ─── 任务状态、模式、选项 ─────────────────────────────────────────────────────

TASK_STATUSES = ("queued", "running", "succeeded", "failed", "cancelled")
ACTIVE_STATUSES = ("queued", "running")
TERMINAL_STATUSES = ("succeeded", "failed", "cancelled")

MODES = ("standard", "fast", "custom")
MODE_LABELS = {"standard": "标准", "fast": "快速", "custom": "自定义"}
OPTION_KEYS = ("atomic", "identification", "refinement", "tests")
DEFAULT_OPTIONS = {key: True for key in OPTION_KEYS}
# standard 全开；fast 关闭 TestGeneration 与 themis_test；custom 生效用户选项
# 公理生成（axioms）为必跑阶段，不提供关闭开关。
PRESET_OPTIONS = {
    "standard": {key: True for key in OPTION_KEYS},
    "fast": {key: (key != "tests") for key in OPTION_KEYS},
}


def effective_options(mode: str, options: dict | None = None) -> dict:
    """模式 → 4 个可关闭环节开关；options 仅 custom 生效。"""
    if mode == "custom":
        return {key: bool((options or {}).get(key, True)) for key in OPTION_KEYS}
    return dict(PRESET_OPTIONS.get(mode, PRESET_OPTIONS["standard"]))


PROVIDERS = ("online", "ollama")
PROVIDER_LABELS = {"online": "在线 API", "ollama": "Ollama"}

# CLaRO 模板语言：默认中文译制版；en 为 MASEO 英文原文
CLARO_LANGS = ("zh", "en")
DEFAULT_CLARO_LANG = "zh"


def effective_claro_lang(value) -> str:
    text = str(value or "").strip().lower()
    return text if text in CLARO_LANGS else DEFAULT_CLARO_LANG

# ─── 交付状态与结论（单一权威）───────────────────────────────────────────────

DELIVERY_STATUSES = {
    "needs_clarification": {"label": "需要澄清", "downloadable": False},
    "not_compliant": {"label": "未生成合规文件", "downloadable": False},
    "pending_review": {"label": "已生成，有待确认项", "downloadable": True},
    "partial_checks": {"label": "已生成，部分检查未执行", "downloadable": True},
    "passed_auto": {"label": "已通过自动检查，建议业务复核", "downloadable": True},
}
DELIVERY_ORDER = ("needs_clarification", "not_compliant", "pending_review", "partial_checks", "passed_auto")

# 逐题状态标签（五轴，互相独立）
QUESTION_STATES = [
    {"key": "extracted", "label": "已提取"},
    {"key": "pending_confirmation", "label": "待确认"},
    {"key": "confirmed", "label": "已确认"},
    {"key": "written", "label": "已写入"},
    {"key": "verified", "label": "已验证"},
]

# 规则选择：数量约束三选一；澄清项 确认/否认/暂不确定（均可附带补充说明）
CARDINALITY_CHOICES = {
    "optional": "允许暂时没有",
    "required": "每张至少一个",
    "review": "暂不确定",
}
CLARIFICATION_CHOICES = {
    "confirm": "确认",
    "deny": "否认",
    "uncertain": "暂不确定",
}
# 复核等级决定展示顺序，回答类型决定合法选项。保留旧稿的决定编码。
REVIEW_OPTIONS = {
    "upper": {"one": "最多一种", "many": "允许多种"},
    "minimum": {"required": "必须关联至少一个", "optional": "允许为空"},
    "relation": {"confirm": "采纳该关系", "deny": "不采纳该关系"},
    "restriction": {"confirm": "采纳该限制", "deny": "不采纳该限制", "uncertain": "暂不确定"},
    "open": {"explain": "补充业务说明"},
}
REVIEW_CODES = {"one", "many", "explain", "left", "right", "both"}
UPPER_QUESTION = re.compile(r"(?:一[种个件项条名家张份]|单一).{0,24}(?:还是|或者|或是|或).{0,20}多[种个件项条名家张份]|(?:能否|是否可以|可否).{0,12}(?:对应|包含|关联)多[种个件项条名家张份]")
MIN_QUESTION = re.compile(r"是否.{0,14}必须|必须.{0,18}吗|是否.*必填|能否为空|是否允许为空|是否.*至少一")


def review_key(row):
    return tuple(row.get(k) for k in ("subject", "predicate", "object"))


def review_target(rule, relations):
    """只允许对齐到明确的关系。禁止按顺序猜测第一条关系。"""
    proposal = rule.get("proposal") or {}
    if all(review_key(proposal)):
        return proposal
    text = rule.get("question") or ""
    matches = {}
    for rel in relations:
        if not all(review_key(rel)) or rule["question_id"] not in (rel.get("question_ids") or [rel.get("question_id")]):
            continue
        subj, obj = rel.get("subject_label"), rel.get("object_label")
        if subj and obj and subj in text and obj in text[text.index(subj) + len(subj):]:
            matches[review_key(rel)] = rel
    if len(matches) > 1:
        matches = {k: r for k, r in matches.items() if r.get("predicate_label") and r["predicate_label"] in text}
    if len(matches) != 1:
        return None
    row = next(iter(matches.values()))
    return {k: row[k] for k in ("subject", "predicate", "object", "subject_label", "predicate_label", "object_label") if k in row}


def describe_rule(rule, relations):
    if rule.get("answer_type"):
        return
    text = str(rule.get("question") or "").strip()
    level = "required"
    target = None
    if rule.get("kind", "cardinality") == "cardinality":
        kind, level = "minimum", "optional"
    elif isinstance(rule.get("proposal"), dict) and rule["proposal"].get("kind") == "restriction":
        kind, level = "restriction", "required"
        target = rule["proposal"]
    elif len(re.findall(r"[？?]", text)) > 1 or re.search(r"[？?].{2,}", text):
        # 多个子问题不能共用一个是非答案。
        kind = "open"
    elif re.search("是否.*(?:同义|同一概念|同一个概念)", text):
        kind = "semantic"
        labels = {"left": "视为同一概念", "right": "区分为不同概念", "explain": "其他，请说明"}
    elif UPPER_QUESTION.search(text):
        kind = "upper"
        target = review_target(rule, relations)
    elif MIN_QUESTION.search(text) and not re.search("禁止|冲突", text):
        kind = "minimum"
        target = review_target(rule, relations)
    elif re.search("还是|或者|或是", text):
        kind = "open"
        match = re.fullmatch(
            r"[^，,。？?]*?(?:属于|归属|是指|指的是|代表|采用|建模为|是)([^，,。？?]{1,36})"
            r"[，,]?(?:还是|或者|或是)(?:属于|归属|是指|代表|采用|建模为)?([^，,。？?]{1,36})[？?]?", text)
        if match and match[1] != match[2] and not re.search("是否|还是.*还是", text):
            kind = "semantic"
            labels = {"left": match[1], "right": match[2]}
            if re.search("属于|归属", text):
                labels["both"] = "两者均可"
            labels["explain"] = "其他，请说明"
    elif rule.get("proposal") and not re.search("如何|怎样|哪些|什么|为何|冲突|禁止|强制|多少|几种", text):
        kind, level = "relation", "recommended"
        target = rule["proposal"]
    else:
        kind = "open"
    if kind == "open" and not re.search("冲突|矛盾|强制与禁止|未从本题|缺少必要|未提取|未识别|无法|不明确|乱码|请补充问题", text):
        level = "recommended"
    if kind != "semantic":
        labels = dict(REVIEW_OPTIONS[kind])
        if kind == "upper" and "种" not in text:
            labels = {"one": "最多一个", "many": "允许多个"}
    labels["review" if rule.get("kind", "cardinality") == "cardinality" else "uncertain"] = "暂不确定"
    if rule.get("decision") and rule["decision"] not in labels:
        # 保留历史记录，但不能把旧的“确认”映射成第一种解释。
        rule["previous_decision"] = rule.pop("decision")
        rule.update(status="pending", binding_error="旧稿答案无法对应当前选项，请重新选择。")
    rule.update(answer_type=kind, priority=level, choices=list(labels), choice_labels=labels)
    if kind == "minimum" and level == "optional" and rule.get("subject_label") and rule.get("object_label"):
        rule["question"] = f"每个「{rule['subject_label']}」都必须至少关联一个「{rule['object_label']}」吗？"
    if target:
        rule["target"] = target


def review_pending(rule):
    return (rule.get("status", "pending") == "pending" and rule.get("status") != "excluded"
            and rule.get("priority") != "optional"
            and rule.get("decision") not in ("review", "uncertain"))


def prepare_reviews(rules, relations):
    """历史快照和新生成结果共用相同规则。跨题仅合并同一有向关系的同一约束。"""
    unique = {}
    for rule in rules:
        describe_rule(rule, relations)
        kind = rule["answer_type"]
        target = rule.get("target") or rule
        identity = review_key(target)
        key = (kind, identity) if all(identity) and kind in ("minimum", "upper", "relation") else (
            rule["question_id"], re.sub(r"[，,？?。 ]", "", rule.get("question") or "") or rule["rule_id"])
        previous = unique.get(key)
        if previous:
            if previous.get("decision") and rule.get("decision") and previous["decision"] != rule["decision"]:
                unique[rule["rule_id"]] = rule
                continue
            owner = previous
            if not previous.get("decision") and (rule.get("decision") or
                    (previous.get("priority") == "optional" and rule.get("priority") != "optional")):
                owner = rule
            owner["related_ids"] = list(dict.fromkeys((previous.get("related_ids") or [previous["question_id"]]) + [rule["question_id"]]))
            unique[key] = owner
        else:
            unique[key] = rule
    return list(unique.values())


def review_questions(questions):
    rules = []
    for q in questions:
        for r in q.get("rules") or []:
            r.setdefault("question_id", q["id"])
            r.setdefault("question_fingerprint", q.get("fingerprint") or question_fingerprint(q.get("text", "")))
            rules.append(r)
    if not rules:
        return
    kept = prepare_reviews(rules, [r for r in rules if r.get("kind") == "cardinality"])
    for q in questions:
        current = [r for r in kept if r["question_id"] == q["id"]]
        q["rules"] = current
        q["pending_items"] = [r["question"] for r in current if review_pending(r) and r.get("question")]
        if not q.get("statuses"):
            q["statuses"] = {}
        q["statuses"]["pending_confirmation"] = any(map(review_pending, current))


RULE_KINDS = ("cardinality", "clarification", "restriction")


def choice_label(rule_kind: str, choice: str) -> str:
    if rule_kind in ("clarification", "restriction"):
        return CLARIFICATION_CHOICES.get(choice, choice)
    return CARDINALITY_CHOICES.get(choice, choice)


def valid_choice(rule_kind: str, choice: str) -> bool:
    if rule_kind in ("clarification", "restriction"):
        return choice in CLARIFICATION_CHOICES
    return choice in CARDINALITY_CHOICES


# ─── 上传限制与格式（方案 §4 / §8）──────────────────────────────────────────

MAX_QUESTIONS = 100
MAX_QUESTION_CHARS = 1000
MAX_AUX_CHARS = 16000
MAX_UPLOAD_FILES = 8
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 40 * 1024 * 1024

# 辅助资料注入模型的预算与拼接顺序（预检预览与实际调用共用同一规则）
AUX_TITLES = [
    ("constraints", "建模约束"),
    ("glossary", "术语表"),
    ("reference", "参考本体术语"),
    ("doc", "领域文档"),
]
AUX_PROMPT_BUDGET_CHARS = min(6000, max(1, int(os.getenv("AI_DRAFT_AUX_CHARS", "6000"))))


def build_aux_context(aux: dict | None, limit: int | None = None, *, terminology=False, usage=None, glossary_only=False) -> str:
    """按固定顺序拼接辅助资料并截断到调用预算；预检与引擎使用同一实现。"""
    budget = limit or AUX_PROMPT_BUDGET_CHARS
    parts = []
    remaining = budget
    truncated = False
    for key, title in AUX_TITLES:
        text = str((aux or {}).get(key) or "").strip()
        if text:
            part = f"【{title}】\n{text}"
            if key == "constraints" and len(part) > budget:
                raise ValueError("建模约束超出模型输入预算，请精简后提交，避免强制规则被截断")
            # 先扣除预览中所有前置材料，再筛选阶段所需片段，不能扩大披露范围。
            if remaining != budget:
                remaining -= 2
            visible = part[:max(0, remaining)]
            if usage is not None:
                usage[key] = min(len(text), len(part) - len(visible))
            remaining -= len(part)
            if (key == "glossary" if glossary_only else not terminology or key in ("glossary", "reference")):
                if visible:
                    parts.append(visible)
                truncated |= visible != part
    joined = "\n\n".join(parts)
    if truncated and joined:
        joined += "\n…（辅助资料超出本次调用预算，已截断）"
    return joined

AUX_CATEGORIES = {
    "glossary": {
        "field": "aux_glossary", "label": "术语表",
        "formats": {"csv", "tsv", "md", "txt", "json"},
    },
    "reference": {
        "field": "aux_reference", "label": "参考本体",
        "formats": {"owl", "rdf", "ttl", "xml"},
    },
    "doc": {
        "field": "aux_doc", "label": "领域文档",
        "formats": {"md", "txt", "csv", "json"},
    },
    "constraints": {
        "field": "aux_constraints", "label": "建模约束",
        "formats": {"yaml", "yml", "txt"},
    },
}
QUESTION_FORMATS = {"txt", "md", "csv", "json"}

# ─── 事后修改：人工排除（请求校验、快照与前端共用）──────────────────────────
EXCLUSION_REASONS = ("business_changed", "wrong_source", "modeling_error", "other")
EXCLUSION_REASON_LABELS = {
    "business_changed": "业务已变更",
    "wrong_source": "依据有误",
    "modeling_error": "建模错误",
    "other": "其他",
}
MAX_EXCLUSIONS = 20
MAX_EXCLUSION_NOTE = 500
# 冲突定位预算与上限（引擎内部配置默认值，可在 config.py 中被环境变量覆盖）
CONFLICT_BUDGET_S = 45
CONFLICT_MAX_PROBES = 16
CONFLICT_MAX_CANDIDATES = 16
# 需在排除前给出醒目警告的约束来源
LOCKED_ORIGINS = ("user_question", "user_confirmed")

# ─── 阶段产物文件名（core 归档、引擎工作区、前端页签共用）─────────────────────

ARTIFACT_FILES = [
    "manifest.json",
    "cqs.json",
    "atoms.json",
    "cq_terms.json",
    "cq_identified_terms.json",
    "cq_refined_terms.json",
    "axiom.json",
    "tests.json",
    "answer.json",
    "draft_initial.owl",
    "draft.owl",
    "draft.ttl",
    "report.md",
    "provenance.json",
    "steps.json",
]
DELIVERABLE_FILES = ["draft.owl", "draft.ttl"]
# 阶段产物 JSON（核心归档用于恢复与溯源，不通过下载接口暴露）
ARCHIVE_ARTIFACTS = [name for name in ARTIFACT_FILES if name not in ("draft.owl", "draft.ttl", "report.md")]

# ─── 题目指纹与稳定标识 ──────────────────────────────────────────────────────


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(text or ""))).strip()


def question_fingerprint(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()[:32]


def stable_rule_id(kind: str, question_id: str, fingerprint: str, key: str) -> str:
    """规则稳定标识：绑定原题稳定 ID、题文指纹与规则内容，跨重生成保持一致。"""
    raw = f"{kind}|{question_id}|{fingerprint}|{key}"
    prefix = "card" if kind == "cardinality" else "clar"
    return f"{prefix}-{hashlib.sha1(raw.encode('utf-8')).hexdigest()[:12]}"


# ─── 交付判定（只读结构化字段，禁止读中文文本）──────────────────────────────


def _latest_by_tool(checks: list[dict]) -> dict:
    latest = {}
    for check in checks or []:
        tool = check.get("tool")
        if tool:
            latest[tool] = check
    return latest


def determine_delivery(*, checks: list[dict], questions: list[dict],
                       clarification_required: bool = False,
                       has_effective_ontology: bool = True) -> dict:
    """由最终检查与逐题结构化结论推导交付状态、附加标记与结论文案。

    返回 ``{"delivery_status", "flags", "conclusion", "downloadable"}``。
    ``flags`` 同时列出所有问题（多种问题同时展示，任务完成不能抵消未验证状态）。
    """
    latest = _latest_by_tool(checks)
    flags: list[str] = []

    # 1) 空图/无有效领域内容 → 需要澄清（不交付空初稿，不显示通过）
    if clarification_required or not has_effective_ontology:
        flags.append("needs_clarification")
        return _delivery_result("needs_clarification", flags)

    # 2) 必要检查必须全部 pass（失败或工具不可用 → 仅展示诊断）
    mandatory_ok = all(
        latest.get(tool, {}).get("kind") == "pass" for tool in MANDATORY_TOOLS
    )
    if not mandatory_ok:
        for tool in MANDATORY_TOOLS:
            check = latest.get(tool)
            if not check:
                flags.append(f"missing_{tool}")
            elif check.get("kind") == "error":
                flags.append(f"tool_unavailable:{tool}")
            elif check.get("kind") != "pass":
                flags.append(f"failed:{tool}")
        flags.append("not_compliant")
        return _delivery_result("not_compliant", flags)

    # 3) 业务歧义 / 缺失关系 / 测试失败
    has_pending = False
    has_missing = False
    has_test_failed = False
    for q in questions or []:
        statuses = q.get("statuses") or {}
        rules = q.get("rules") or []
        if (not rules and statuses.get("pending_confirmation")) or any(map(review_pending, rules)):
            has_pending = True
        coverage = q.get("coverage") or {}
        if coverage.get("state") != "covered":
            has_missing = True
        tests = q.get("effective_tests") or {}
        if tests.get("state") == "failed":
            has_test_failed = True
    if has_pending:
        flags.append("pending_confirmation")
    if has_missing:
        flags.append("missing_coverage")
    if has_test_failed:
        flags.append("test_failed")

    # 非必需工具（如 oops_scan）未通过时同样不能判为全自动通过，必须进入待复核。
    optional_failed = False
    for tool in VALIDATION_ORDER:
        if tool in MANDATORY_TOOLS:
            continue
        check = latest.get(tool)
        if check and check.get("kind") == "fail":
            flags.append(f"failed:{tool}")
            optional_failed = True

    # 4) 部分检查未执行（可选工具不可用/跳过、无有效测试、语法不支持）
    optional_not_run = False
    for tool in VALIDATION_ORDER:
        if tool in MANDATORY_TOOLS:
            continue
        check = latest.get(tool)
        if not check or check.get("kind") in ("error", "skipped"):
            optional_not_run = True
            flags.append(f"not_executed:{tool}")
    total_effective = sum(
        int((q.get("effective_tests") or {}).get("count") or 0) for q in questions or []
    )
    if any(not (q.get("effective_tests") or {}).get("count")
           or (q.get("effective_tests") or {}).get("state") not in ("passed", "failed")
           for q in questions or []):
        optional_not_run = True
        flags.append("untested_questions")
    if total_effective == 0:
        optional_not_run = True
        flags.append("no_valid_tests")

    if has_pending or has_missing or has_test_failed or optional_failed:
        return _delivery_result("pending_review", flags)
    if optional_not_run:
        return _delivery_result("partial_checks", flags)
    return _delivery_result("passed_auto", flags)


def _delivery_result(status: str, flags: list[str]) -> dict:
    meta = DELIVERY_STATUSES[status]
    return {
        "delivery_status": status,
        "flags": flags,
        "conclusion": meta["label"],
        "downloadable": bool(meta["downloadable"]),
    }


def delivery_downloadable(status: str) -> bool:
    return bool(DELIVERY_STATUSES.get(status, {}).get("downloadable"))


def allowed_file_names(delivery_status: str) -> list[str]:
    """用户下载仅提供本体文档，诊断文件保留在内部归档。"""
    return list(DELIVERABLE_FILES) if delivery_downloadable(delivery_status) else []


def summary_text(snapshot: dict) -> str:
    """复制到人机定稿的摘要：题号、确认结论、待确认项、验证范围。"""
    meta = DELIVERY_STATUSES.get(snapshot.get("delivery_status", ""), {})
    lines = [
        "# AI 初稿摘要（仅供人机定稿参考，未部署）",
        f"任务：{snapshot.get('run_id', '')} · 状态：{snapshot.get('status', '')} · 结论：{meta.get('label', '')}",
        f"模型：{snapshot.get('model', '')}（{PROVIDER_LABELS.get(snapshot.get('provider', ''), snapshot.get('provider', ''))}）",
        f"验证范围：{scope_text(snapshot)}",
    ]
    questions = snapshot.get("questions") or []
    lines.append("## 逐题结论")
    for index, q in enumerate(questions, 1):
        lines.append(f"{q.get('id', index)}：{q.get('text', '')}")
        decision_text = q.get("decision_text") or "无用户确认的变更"
        lines.append(f"  - 业务确认：{decision_text}")
        pending = q.get("pending_items") or []
        if pending:
            lines.append("  - 待确认：" + "；".join(pending))
        coverage = q.get("coverage") or {}
        lines.append("  - 覆盖：" + coverage.get("summary", "未评估"))
        tests = q.get("effective_tests") or {}
        lines.append("  - 测试：" + tests.get("summary", "未执行"))
    return "\n".join(lines)


def scope_text(snapshot: dict) -> str:
    checks = snapshot.get("checks") or []
    executed, skipped, failed = [], [], []
    for tool in VALIDATION_ORDER:
        rows = [c for c in checks if c.get("tool") == tool]
        if not rows:
            skipped.append(f"{TOOL_LABELS[tool]}（未执行）")
            continue
        last = rows[-1].get("kind")
        if last == "pass":
            executed.append(TOOL_LABELS[tool])
        elif last == "fail":
            failed.append(TOOL_LABELS[tool])
        else:
            skipped.append(f"{TOOL_LABELS[tool]}（{SKIP_CODES.get(rows[-1].get('code', ''), rows[-1].get('summary', '') or '未执行')}）")
    parts = ["技术检查通过：" + ("、".join(executed) if executed else "无")]
    if failed:
        parts.append("未通过：" + "、".join(failed))
    if skipped:
        parts.append("未执行/未验证：" + "、".join(skipped))
    return "；".join(parts)
