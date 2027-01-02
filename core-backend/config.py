"""Application configuration and centralized prompt management.

提示词常量已迁移至 prompts.py；此处仅保留路径配置 + 再导出，兼容历史 `from config import X`。
"""

import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(BASE_DIR / "mcp-shared"))


def _env_int(name: str, default: int) -> int:
    """读整数环境变量；未设置/非法值一律回退默认值（配置不应让进程起不来）。"""
    try:
        return int(os.environ.get(name, "").strip() or default)
    except (TypeError, ValueError):
        return default

# 统一数据目录（项目根目录 .data，与 backend 同级）
DATA_DIR = BASE_DIR / ".data"
ONTO_MARKET_DIR = DATA_DIR / "onto_market"

# 会话线程按本体保存：onto_market/{场景}/{本体}/versions/threads/{thread_id}/
# （路径构造与读写统一收口在 services.thread_store）

# 数据库连接清单（平台级共享，无本体归属；清单文件常量见 services.database_connections）
DATABASE_DIR = DATA_DIR / "database"

# Ensure directories exist
ONTO_MARKET_DIR.mkdir(parents=True, exist_ok=True)
DATABASE_DIR.mkdir(parents=True, exist_ok=True)

# SQLite 已移除，元数据改用 meta.json 文件存储

# ─── 上下文压缩（人机定稿，2026-11-20 定稿） ──────────────────────────────────
# 不按"模型名义窗口"做预算：全量塞满会带来成本、延迟与长上下文信息衰减问题，
# 因此只用轮数 / tokens 双阈值触发。全部可用环境变量覆盖（模型会换，禁止硬编码）。
# 触发阈值：未压缩轮数超过 120，或估算 tokens（system + 摘要 + 未压原文）达到 200K
CONTEXT_TRIGGER_ROUNDS = _env_int("CONTEXT_TRIGGER_ROUNDS", 120)
CONTEXT_TRIGGER_TOKENS = _env_int("CONTEXT_TRIGGER_TOKENS", 200_000)
# 轮数触发时的保留窗口（最近 40 轮），其余归档；稳态每次归档约 80 轮
CONTEXT_KEEP_ROUNDS = _env_int("CONTEXT_KEEP_ROUNDS", 40)
# token 触发时的保留窗口按 tokens 反推，且不少于该轮数（触底保护，防模型"断片"）
CONTEXT_KEEP_TOKENS = _env_int("CONTEXT_KEEP_TOKENS", 40_000)
CONTEXT_MIN_KEEP_ROUNDS = _env_int("CONTEXT_MIN_KEEP_ROUNDS", 8)
# 摘要硬上限（注入 system prompt 的长度）与单条消息硬上限（防单条粘贴打爆）
CONTEXT_SUMMARY_MAX_TOKENS = _env_int("CONTEXT_SUMMARY_MAX_TOKENS", 12_000)
CONTEXT_SINGLE_MSG_MAX_TOKENS = _env_int("CONTEXT_SINGLE_MSG_MAX_TOKENS", 20_000)
# 摘要源对话上限：一次只归档能完整放入预算的轮次
CONTEXT_SUMMARY_SOURCE_MAX_TOKENS = _env_int("CONTEXT_SUMMARY_SOURCE_MAX_TOKENS", 120_000)

# ─── 存量本体引用（人机定稿新建时选择要复用的本体，spec 010） ──────────────────
# 注入上限：引用段拼进 system prompt 的体量上限。与 CONTEXT_SINGLE_MSG_MAX_TOKENS 同量级；
# 判定与注入共用 context_compactor.estimate_tokens，不存在第二套度量。
ONTOLOGY_REF_MAX_TOKENS = _env_int("ONTOLOGY_REF_MAX_TOKENS", 20_000)
# 单次引用数量上限：防手滑全选的前置闸门，不替代体量校验
ONTOLOGY_REF_MAX_COUNT = _env_int("ONTOLOGY_REF_MAX_COUNT", 20)
# ─── 本体草稿引用（人机定稿新建时可选引用当前本体的 AI 初稿，方案 B） ──────────────
# 草稿是未部署的参考建议（非硬约束）；提取内容注入 system prompt 的体量上限
ONTOLOGY_DRAFT_REF_MAX_TOKENS = _env_int("ONTOLOGY_DRAFT_REF_MAX_TOKENS", 8_000)

# LLM 调用参数（此前未设置，输出上限缺失会导致生成本体时 YAML 被截断）
LLM_MAX_TOKENS_CHAT = _env_int("LLM_MAX_TOKENS_CHAT", 16_384)
# 摘要调用还需容纳 digest 增量和 JSON 包装。
LLM_MAX_TOKENS_SUMMARY = _env_int("LLM_MAX_TOKENS_SUMMARY", 16_384)
LLM_MAX_TOKENS_ONTOLOGY = _env_int("LLM_MAX_TOKENS_ONTOLOGY", 8_192)
LLM_TIMEOUT_CHAT = _env_int("LLM_TIMEOUT_CHAT", 120)
LLM_TIMEOUT_SUMMARY = _env_int("LLM_TIMEOUT_SUMMARY", 60)

# ─── LLM Prompts ──────────────────────────────────────────────────────────────
# 提示词已拆分至 prompts.py，此处再导出以保持 from config import X 兼容
from prompts import (  # noqa: E402,F401
    ANALYSIS_STABLE_PROMPT,
    VALIDATION_SYSTEM_PROMPT,
    VALIDATION_PROMPT_TEMPLATE,
    TITLE_SUMMARIZE_PROMPT,
    ONTOLOGY_GENERATE_SYSTEM_PROMPT,
    ONTOLOGY_GENERATE_PROMPT_TEMPLATE,
    ONTOLOGY_TEMPLATE_YAML,
    MAPPING_ANALYSIS_SYSTEM_PROMPT,
    MAPPING_ANALYSIS_PROMPT,
    FUNCTION_CODE_SYSTEM_PROMPT,
    FUNCTION_CODE_PROMPT,
    RULE_DESIGN_GENERATE_SYSTEM_PROMPT,
    RULE_DESIGN_GENERATE_PROMPT,
    GRILLING_PROMPT,
    CONTEXT_SUMMARY_SYSTEM_PROMPT,
    CONTEXT_SUMMARY_PROMPT_TEMPLATE,
    RULE_OBJECT_DIRECTION,
    RULE_BEHAVIOR_PARAMS,
    RULE_INHERITANCE_CHAIN,
    RULE_CQ_COVERAGE,
    SHARED_RULES,
    compose_rules,
)
