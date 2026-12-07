"""数据库配置与数据库接口 API（接口层）。

章程 II：本模块只做参数拆解与转发，**不 import repositories**、不抛 ``HTTPException``
（失败一律由业务层的领域异常 + ``main.py`` 全局处理器映射为 ``{code,message,detail}``）。

请求体按平台约定收 ``dict``，字段校验统一在业务层完成——否则非法参数会一半 422
一半 400，与 ``contracts/rest-api.md`` 的「参数非法 → 400」冲突。

路由分组：
- ``/api/database-connections``：连接 CRUD、表结构、以及**挂在连接下的接口**（生成/预览/删除/重新生成/
  自定义 SQL 辅助端点）；
- ``/api/database-interfaces``：跨连接的汇总计数（独立前缀，避免与 ``/{name}`` 路由冲突）。
"""

from fastapi import APIRouter

from services import database_connections as service
from services import database_interfaces as interfaces
from services import sql_generate

router = APIRouter(prefix="/api/database-connections", tags=["数据库配置"])
interfaces_router = APIRouter(prefix="/api/database-interfaces", tags=["数据库接口"])


# ─── 连接 ───────────────────────────────────────────────────────────────────


@router.get("")
async def list_database_connections() -> list[dict]:
    """连接清单（不含密码）。"""
    return service.list_connections()


@router.post("", status_code=201)
async def create_database_connection(payload: dict) -> dict:
    """创建连接：先验证连通与库存在，再落盘。"""
    return await service.create_connection(payload)


@router.post("/probe")
async def probe_database_connection(payload: dict) -> dict:
    """用请求体参数探测（前端「查询」）：不落盘，只返回可选数据库。"""
    return await service.probe(payload)


@router.put("/{name}")
async def update_database_connection(name: str, payload: dict) -> dict:
    """更新连接：密码留空表示不修改；改名会级联更新接口里的连接名。"""
    return await service.update_connection(name, payload)


@router.delete("/{name}")
async def delete_database_connection(name: str) -> dict:
    """删除连接：级联删除该连接下的接口（有接口被删时重启 business-mcp）。"""
    return await service.delete_connection(name)


@router.post("/{name}/probe")
async def probe_saved_database_connection(name: str) -> dict:
    """用已保存凭据探测（密码不回传前端时的重新选库入口）。"""
    return await service.probe_saved(name)


@router.get("/{name}/tables")
async def list_database_tables(name: str) -> dict:
    """该连接所指向数据库的表与视图清单。"""
    return await service.list_tables(name)


@router.get("/{name}/tables/{table}/schema")
async def get_database_table_schema(name: str, table: str) -> dict:
    """单表结构（字段 / 索引 / 建表语句，只读）。"""
    return await service.get_table_schema(name, table)


# ─── 接口定义（013）─────────────────────────────────────────────────────────


@router.get("/{name}/interfaces")
async def list_database_interfaces(name: str) -> dict:
    """该连接下的接口列表（只读：不写文件、不重启）。"""
    return await interfaces.list_interfaces(name)


@router.post("/{name}/interfaces/preview")
async def preview_database_interfaces(name: str, payload: dict) -> dict:
    """预览生成的工具声明（不落盘、不重启）。"""
    return await interfaces.preview_interfaces(name, payload)


@router.post("/{name}/interfaces")
async def create_database_interfaces(name: str, payload: dict) -> dict:
    """生成并落盘，随后重启 business-mcp（重启失败不回滚已写文件）。"""
    return await interfaces.create_interfaces(name, payload)


@router.delete("/{name}/interfaces/{tool}")
async def delete_database_interface(name: str, tool: str) -> dict:
    """删除接口并重启 business-mcp。"""
    return await interfaces.delete_interface(name, tool)


@router.post("/{name}/interfaces/{tool}/regenerate")
async def regenerate_database_interface(name: str, tool: str) -> dict:
    """按当前表结构重算 schema（保留工具名与描述）并重启。"""
    return await interfaces.regenerate_interface(name, tool)


@router.post("/{name}/sql/validate")
async def validate_custom_sql(name: str, payload: dict) -> dict:
    """校验自定义 SQL（解析 / 白名单 / 只读 / 参数提取）。"""
    return await interfaces.validate_sql(name, payload)


@router.post("/{name}/sql/probe")
async def probe_custom_sql(name: str, payload: dict) -> dict:
    """零行探测输出列，生成 ``outputSchema``。"""
    return await interfaces.probe_sql(name, payload)


@router.post("/{name}/sql/generate")
async def generate_custom_sql(name: str, payload: dict) -> dict:
    """自然语言生成 SQL（只填编辑器，不落盘）。"""
    return await sql_generate.generate(name, payload)


@interfaces_router.get("/summary")
async def summarize_database_interfaces() -> dict:
    """全部连接的接口计数（一次汇总，供卡片展示）。"""
    return interfaces.summary_interfaces()
