"""数据库配置 API（接口层）。

章程 II：本模块只做参数拆解与转发，**不 import repositories**、不抛 ``HTTPException``
（失败一律由业务层的领域异常 + ``main.py`` 全局处理器映射为 ``{code,message,detail}``）。

请求体按平台约定收 ``dict``，字段校验统一在业务层完成——否则非法参数会一半 422
一半 400，与 ``contracts/rest-api.md`` 的「参数非法 → 400」冲突。

资源为平台级清单（无 ``ontology_id``），以 ``name`` 为标识，与 ``mcp_publish`` 同构。
"""

from fastapi import APIRouter

from services import database_connections as service

router = APIRouter(prefix="/api/database-connections", tags=["数据库配置"])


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
    """更新连接：密码留空表示不修改；仅改名不触发连通验证。"""
    return await service.update_connection(name, payload)


@router.delete("/{name}")
async def delete_database_connection(name: str) -> dict:
    """删除连接（配置记录随之移除）。"""
    return service.delete_connection(name)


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
