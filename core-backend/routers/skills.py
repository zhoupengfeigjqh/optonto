"""技能管理 API —— CRUD + 按本体确定性生成。

分层（章程 II）：本模块为接口层，只做参数接收、编排与响应组装；
技能文件的读写经业务层 ``services.skill_store``（该领域唯一存储出口），
正文渲染经 ``services.skill_render``（纯函数，无 I/O、无模型调用），
注册表查询经 ``services.ontology_registry``。
"""

import logging
import re

from fastapi import APIRouter, Body

from errors import DomainError, InternalError, InvalidInputError
from dependencies import get_ontology_names
from services.ontology_versions import ontology_io
from services import load_ontology_data, ontology_registry, skill_render, skill_store

router = APIRouter(prefix="/api/ontologies/{ontology_id}/skills", tags=["技能"])
logger = logging.getLogger(__name__)


def _skill_meta(ontology_id: str, scenario_name: str, ontology_name: str) -> dict:
    """本体/场景四元组（写入 SKILL.md 头部 metadata）。

    键名与顺序同 ``ontology.yaml.metadata`` 与 agent 侧 SkillLoader 的口径；
    id 一律为**数字字符串**（``"1"``，不是 1）。场景查不到时**省略 scenario_id**
    （绝不写 null，回读会变字符串 "null"）。
    """
    scenario = ontology_registry.scenario_by_name(scenario_name)
    meta = {"ontology_id": str(ontology_id), "ontology_name": ontology_name}
    scenario_id = scenario.get("id") if scenario else None
    if scenario_id is not None:
        meta["scenario_id"] = str(scenario_id)
    meta["scenario_name"] = scenario_name
    return meta


# ─── List Skills ───────────────────────────────────────────────────────────

@router.get("")
async def list_skills(ontology_id: str):
    """技能列表：description 取自 SKILL.md frontmatter（不再读技能级 meta.json）。"""
    sc_name, on_name = await get_ontology_names(ontology_id)
    return skill_store.list_skills(sc_name, on_name)


# ─── Get Skill Content ─────────────────────────────────────────────────────

@router.get("/{skill_name}/content")
async def get_skill_content(ontology_id: str, skill_name: str):
    sc_name, on_name = await get_ontology_names(ontology_id)
    return {"content": skill_store.read_skill_md(sc_name, on_name, skill_name), "skill_name": skill_name}


# ─── Save Skill Content ────────────────────────────────────────────────────

@router.put("/{skill_name}/content")
async def save_skill_content(ontology_id: str, skill_name: str, body: dict):
    """保存技能正文。头部 ``metadata`` 由服务端按当前本体/场景注入（前端无需传、也不可篡改）。"""
    sc_name, on_name = await get_ontology_names(ontology_id)
    skill_store.write_skill_md(
        sc_name, on_name, skill_name, body.get("content", ""),
        meta=_skill_meta(ontology_id, sc_name, on_name),
    )
    return {"message": "技能文件已保存"}


# ─── Delete Skill ───────────────────────────────────────────────────────────

@router.delete("/{skill_name}")
async def delete_skill(ontology_id: str, skill_name: str):
    sc_name, on_name = await get_ontology_names(ontology_id)
    skill_store.delete_skill(sc_name, on_name, skill_name)
    return {"message": "技能已删除"}


# ─── Update Skill Description ────────────────────────────────────────────────

@router.put("/{skill_name}/meta")
async def update_skill_meta(ontology_id: str, skill_name: str, body: dict):
    """更新技能描述（**单一来源 = SKILL.md frontmatter**；技能名创建后固定）。

    只重写头部 frontmatter 的 description，正文与其他字段原样保留。
    因此这次修改**对 agent 立即生效**——agent 的 SkillLoader 读的就是 frontmatter
    （此前写 meta.json，agent 侧永远看不到改动）。
    """
    sc_name, on_name = await get_ontology_names(ontology_id)
    ok = skill_store.rewrite_description(
        sc_name, on_name, skill_name, str(body.get("description", "") or ""),
        meta=_skill_meta(ontology_id, sc_name, on_name),
    )
    if not ok:
        raise InvalidInputError("SKILL.md 头部 frontmatter 不合法，无法更新描述")
    return {"message": "技能已更新"}


# ─── Generate Skill ─────────────────────────────────────────────────────────

@router.post("/{skill_name}/generate")
async def generate_skill(ontology_id: str, skill_name: str, body: dict = Body(default={})):
    """按本体数据**确定性渲染** SKILL.md（不读模板、不调模型）。

    正文四节由 ``services.skill_render`` 纯函数产出；``description`` 与头部 ``metadata``
    仍经 ``services.skill_store`` 在落盘前注入，保证"技能描述唯一来源 = frontmatter"不变。
    """
    if not re.match(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$", skill_name) or len(skill_name) > 64:
        raise InvalidInputError("技能名称必须为小写字母/数字/连字符，1-64字符")
    if "claude" in skill_name.lower() or "anthropic" in skill_name.lower():
        raise InvalidInputError("技能名称包含保留字")

    sc_name, on_name = await get_ontology_names(ontology_id)
    with ontology_io(sc_name, on_name):
        data = load_ontology_data(sc_name, on_name)
        description = str(body.get("description", "") or "")
        meta = _skill_meta(ontology_id, sc_name, on_name)

        try:
            content = skill_render.render_skill(
                data,
                skill_name=skill_name,
                description=description,
                ontology_name=on_name,
                scenario_name=sc_name,
            )

            # 描述单一来源 = SKILL.md frontmatter：用户填了"技能简介"就以它为准（未填用渲染出的默认文案）
            if description.strip():
                content = skill_store.with_description(content, description.strip()) or content

            # 头部 metadata（本体/场景四元组）由服务端落盘前注入 —— 不依赖正文，且覆盖任何外部来源的 id
            content = skill_store.stamp_metadata(content, meta) or content

            skill_store.write_skill_md(sc_name, on_name, skill_name, content)

            return {"message": "技能已生成", "skill_name": skill_name, "content": content}
        except DomainError:
            raise
        except Exception as e:
            raise InternalError(f"技能生成失败: {str(e)}")
