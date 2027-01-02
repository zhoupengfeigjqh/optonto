"""阶段状态机 API —— 显式阶段动作（开始本阶段对话 / 顺序推进 / 跳过当前阶段 / 修改已完成阶段）。

分层（章程 II）：接口层只做参数校验、编排与响应组装；状态迁移与落盘全部经业务层
``services.stage_flow`` / ``services.stage_state`` / ``services.thread_store``，
不直接读写文件、不访问私有符号。
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from errors import InvalidInputError
from services import stage_flow

router = APIRouter(prefix="/api/threads", tags=["人机定稿"])


class StageActionBody(BaseModel):
    """阶段动作请求体（action 非法 / revision 非非负整数 → 422）。"""

    action: Literal["start", "advance", "skip", "modify"]
    revision: int = Field(ge=0)
    from_stage: str | None = None
    stage: str | None = None


@router.post("/{thread_id}/stage")
async def stage_action(thread_id: str, body: StageActionBody):
    """执行阶段动作，返回 ``{stage_state, next_stage}``。"""
    if body.action in ("advance", "skip") and not body.from_stage:
        raise InvalidInputError("缺少 from_stage")
    return stage_flow.run_action(
        thread_id,
        body.action,
        revision=body.revision,
        stage=body.stage,
        from_stage=body.from_stage,
    )
