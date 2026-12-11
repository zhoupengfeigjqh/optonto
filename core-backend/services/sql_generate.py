"""自然语言 → SQL（LLM，仅填写编辑器，不落盘、不执行、不拥有执行权）。

三道闸（spec FR-029 / plan D20）：
1. **只填编辑器**：结果原样返回给前端，保存仍走 ``POST .../interfaces``；
2. **同一套校验**：生成结果必须过 ``sql_guard``（与手写完全相同），失败回喂一次；
3. **失败可区分**：未配置模型 → 503；模型超时 → 504；仍不合规 → 200 + warnings（返回原文，由前端提示）。

LLM 调用全部经 ``llm_utils.llm_text``（已有打桩点），本模块不直接持有 SDK。
"""

import asyncio
import logging

from errors import DomainError, InvalidInputError, NotConfiguredError, UpstreamTimeoutError
from llm_utils import llm_text
from prompts.sql_generate import build_system_prompt
from services import database_connections, interface_schema, sql_guard

logger = logging.getLogger("core-backend")

TEMPERATURE = 0.2     # 生成 SQL 要稳定，温度必须低（spec FR-029）
TIMEOUT_S = 30        # 模型超时 30s（契约 §8.3）
MAX_TOKENS = 2_000    # 一条 SELECT 足够，防止模型长篇解释
# SDK 未必遵守 timeout 参数（部分版本只在建立连接时生效），外层再等 5s 兜底：
# 超 30s 由 SDK 自己抛，超 35s 仍无响应才由本模块判 504，避免请求永久挂住。
_SDK_GRACE_S = 5
_RETRY_HINT = "\n\n上一次生成的 SQL 未通过校验：{reason}。请修正后只输出一条 SQL。"


async def _call_llm(system_prompt: str, user_prompt: str) -> str:
    try:
        text, _raw = await asyncio.wait_for(
            llm_text(
                system_prompt,
                user_prompt,
                temperature=TEMPERATURE,
                max_tokens=MAX_TOKENS,
                timeout=TIMEOUT_S,
            ),
            timeout=TIMEOUT_S + _SDK_GRACE_S,
        )
    except asyncio.TimeoutError:
        raise UpstreamTimeoutError("SQL 生成模型") from None
    if text is None:
        # 未配置 LLM_API_KEY / 未装依赖：不得返回伪造 SQL，明确报 503
        raise NotConfiguredError("未配置 LLM_API_KEY，无法生成 SQL，请手写")
    return text.strip()


async def generate(connection_name: str, payload: dict) -> dict:
    """生成 SQL 并过校验；返回 ``{statement, warnings}``。"""
    conn = database_connections.find_connection(connection_name)
    if not conn.allow_custom_sql:
        raise InvalidInputError("该连接未开启「允许自定义 SQL」，无法使用 AI 生成")

    tables = [str(name).strip() for name in payload.get("tables") or [] if str(name).strip()]
    if not tables:
        raise InvalidInputError("请先勾选本次使用的表")
    description = str(payload.get("description") or "").strip()
    if not description:
        raise InvalidInputError("请填写查询描述")

    # 表结构是 system prompt 的唯一事实源（模型只看到本次勾选表，减小越界面）
    schemas = [await database_connections.get_table_schema(conn.name, table) for table in tables]
    system_prompt = build_system_prompt(schemas, interface_schema.MAX_ROWS)

    statement = await _call_llm(system_prompt, description)
    warnings: list[str] = []
    try:
        sql_guard.validate(statement, tables)
        return {"statement": statement, "warnings": warnings}
    except DomainError as exc:
        first_reason = str(exc.detail)
        logger.info("AI 生成的 SQL 未通过校验，回喂一次：%s", first_reason)

    statement = await _call_llm(system_prompt, description + _RETRY_HINT.format(reason=first_reason))
    try:
        sql_guard.validate(statement, tables)
        warnings.append(f"首次生成未通过校验（{first_reason}），已自动重试一次")
    except DomainError as second:
        warnings.append(f"生成结果未通过校验：{second.detail}；请手写或修改后再保存")
    return {"statement": statement, "warnings": warnings}
