"""引擎运行配置（全部来自环境变量，不保存密钥到磁盘）。"""
from __future__ import annotations

import os
from pathlib import Path

import contract

ENGINE_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = Path(os.getenv("AI_DRAFT_WORKSPACE", str(Path(os.getenv("TMPDIR", "/tmp")) / "ai-draft-workspace")))

# 校验闭环参数：单轮闭环，出现 fail 后每工具最多修正 1 次（检查最多 2 次），
# 再走 1 轮全量 verify 即结束，不反复进入下一轮；需要放宽时可用环境变量覆盖。
TOOL_RETRIES = int(os.getenv("AI_DRAFT_TOOL_RETRIES", "1"))
LOOP_ROUNDS = int(os.getenv("AI_DRAFT_LOOP_ROUNDS", "1"))

# 本地检查：断网容器以 stdio 方式调用；OOPS 可走隔离执行单元（内部 HTTP）或本地断网容器。
THEMIS_ENABLED = os.getenv("AI_DRAFT_THEMIS_ENABLED", "1") != "0"
DOCKER_BIN = os.getenv("AI_DRAFT_DOCKER_BIN", "docker")
THEMIS_IMAGE = os.getenv("AI_DRAFT_THEMIS_IMAGE", "optonto-themis:offline")
OOPS_IMAGE = os.getenv("AI_DRAFT_OOPS_IMAGE", "optonto-oops:offline")
OOPS_URL = os.getenv("AI_DRAFT_OOPS_URL", "").strip().rstrip("/")
OOPS_RULES = list(contract.OOPS_ALLOWED)
TOOL_TIMEOUT = int(os.getenv("AI_DRAFT_TOOL_TIMEOUT", "125"))

# 模型调用预算（单次调用的输入/输出上限）
LLM_TIMEOUT = int(os.getenv("AI_DRAFT_LLM_TIMEOUT", "300"))
LLM_MAX_TOKENS = int(os.getenv("AI_DRAFT_MAX_TOKENS", "16384"))
LLM_ATTEMPTS = int(os.getenv("AI_DRAFT_LLM_ATTEMPTS", "3"))
# 公理校验发现问题后，携带反馈重新调用模型的轮数上限（0 表示关闭）
AXIOM_REPAIR_ROUNDS = int(os.getenv("AI_DRAFT_AXIOM_REPAIR_ROUNDS", "3"))

# 单次辅助资料注入给模型的预算（字符）；默认与共享契约一致
AUX_PREVIEW_CHARS = contract.AUX_PROMPT_BUDGET_CHARS

# 冲突公理定位预算与上限（可按环境变量覆盖；默认值与共享契约一致）
CONFLICT_BUDGET_S = float(os.getenv("AI_DRAFT_CONFLICT_BUDGET_S", str(contract.CONFLICT_BUDGET_S)))
CONFLICT_MAX_PROBES = int(os.getenv("AI_DRAFT_CONFLICT_MAX_PROBES", str(contract.CONFLICT_MAX_PROBES)))
CONFLICT_MAX_CANDIDATES = int(os.getenv("AI_DRAFT_CONFLICT_MAX_CANDIDATES", str(contract.CONFLICT_MAX_CANDIDATES)))
