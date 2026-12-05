"""数据库连接业务层：校验、编排、落盘与对外投影。

平台级清单（无 ``ontology_id``），落盘 ``.data/database/connections.json``（章程 II：经
``fs_store`` 读写，本层不碰 open/Path.write_text）。

三条硬约束：
- **密码只进不出**：对外一律经 ``public_view`` 剥离（spec FR-023）；
- **并发**：清单的「读 → 改 → 写」在模块级锁内完成，落盘由 ``fs_store`` 原子替换；
  当前部署为单进程（见 plan D7），多 worker 需升级为文件锁；
- **失败可区分**：驱动异常由 ``repositories.mysql_client`` 翻译成领域异常；
  总耗时由 ``asyncio.wait_for`` 兜住 10 秒（spec FR-022）。
"""

import asyncio
import logging
import threading
from datetime import datetime, timezone

from config import DATABASE_DIR
from errors import InvalidInputError, UpstreamTimeoutError
from repositories import fs_store, mysql_client
from schemas.database import DatabaseConnection
from services.entity_crud import ensure_unique, find_index

logger = logging.getLogger("core-backend")

CONNECTIONS_FILE = DATABASE_DIR / "connections.json"

SUPPORTED_TYPES = (mysql_client.MYSQL_TYPE,)
NAME_MAX_LEN = 64
_PORT_MIN, _PORT_MAX = 1, 65535
# 名称会进入资源路径，故禁止路径分隔符与控制字符（data-model §1）
_FORBIDDEN_NAME_CHARS = ("/", "\\")

_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _require_text(value, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise InvalidInputError(f"请填写{label}")
    return text


def _normalize_name(value) -> str:
    name = _require_text(value, "连接名称")
    if len(name) > NAME_MAX_LEN:
        raise InvalidInputError(f"连接名称不能超过 {NAME_MAX_LEN} 个字符")
    if any(ch in name for ch in _FORBIDDEN_NAME_CHARS) or any(ord(ch) < 32 for ch in name):
        raise InvalidInputError("连接名称不能包含 / \\ 或控制字符")
    return name


def _normalize_port(value) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise InvalidInputError("端口必须是 1–65535 的整数") from None
    if not _PORT_MIN <= port <= _PORT_MAX:
        raise InvalidInputError("端口必须是 1–65535 的整数")
    return port


def _normalize_type(value) -> str:
    db_type = str(value or mysql_client.MYSQL_TYPE).strip().lower()
    if db_type not in SUPPORTED_TYPES:
        raise InvalidInputError(f"暂不支持的数据库类型：{db_type or '（空）'}")
    return db_type


def _normalize_endpoint(payload: dict, *, require_password: bool) -> dict:
    """连接参数（host/port/user/password/type）校验，探测与保存共用。"""
    password = str(payload.get("password") or "")
    if require_password and not password:
        raise InvalidInputError("请填写数据库密码")
    return {
        "db_type": _normalize_type(payload.get("db_type")),
        "host": _require_text(payload.get("host"), "数据库地址"),
        "port": _normalize_port(payload.get("port")),
        "username": _require_text(payload.get("username"), "数据库用户名"),
        "password": password,
    }


def _normalize(payload: dict, *, require_password: bool) -> dict:
    """完整连接校验：连接参数 + 名称 + 数据库。"""
    data = _normalize_endpoint(payload, require_password=require_password)
    data["name"] = _normalize_name(payload.get("name"))
    data["database"] = _require_text(payload.get("database"), "数据库（请先查询并选择）")
    return data


def read_all() -> list[DatabaseConnection]:
    """读取清单；文件缺失/损坏/非数组一律按空清单降级（口径同 function_catalog）。"""
    raw = fs_store.read_json(CONNECTIONS_FILE, default=[])
    if not isinstance(raw, list):
        logger.warning("数据库连接清单格式异常（应为数组），按空清单处理：%s", CONNECTIONS_FILE)
        return []

    items: list[DatabaseConnection] = []
    for entry in raw:
        try:
            items.append(DatabaseConnection.model_validate(entry))
        except Exception:  # noqa: BLE001 —— 单条损坏不拖垮整份清单
            logger.warning("跳过损坏的数据库连接记录：%r", entry)
    return items


def _write_all(items: list[DatabaseConnection]) -> None:
    fs_store.write_json(CONNECTIONS_FILE, [item.model_dump() for item in items])


def public_view(conn: DatabaseConnection) -> dict:
    """对外投影：显式字段枚举，天然不含 ``password``（章程 VI：不写无消费者的字段）。"""
    return {
        "name": conn.name,
        "db_type": conn.db_type,
        "host": conn.host,
        "port": conn.port,
        "username": conn.username,
        "database": conn.database,
        "created_at": conn.created_at,
        "updated_at": conn.updated_at,
    }


def find_connection(name: str) -> DatabaseConnection:
    items = read_all()
    idx = find_index(items, (name or "").strip(), "数据库连接")
    return items[idx]


async def _mysql(fn, /, **kwargs):
    """在线程池里跑同步驱动，再用 ``wait_for`` 兜住总耗时（spec FR-022）。"""
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(fn, **kwargs),
            timeout=mysql_client.MYSQL_OPERATION_TIMEOUT_S,
        )
    except asyncio.TimeoutError:
        raise UpstreamTimeoutError("数据库") from None


def _driver_kwargs(data: dict) -> dict:
    """只把驱动认识的参数传下去（名称/类型属于平台概念，不是连接参数）。"""
    return {
        key: data[key]
        for key in ("host", "port", "username", "password", "database")
        if key in data
    }


def list_connections() -> list[dict]:
    """按 ``created_at`` 升序返回（稳定顺序，前端不重排）。"""
    return [public_view(conn) for conn in sorted(read_all(), key=lambda item: item.created_at)]


async def probe(payload: dict) -> dict:
    """用请求体参数探测（不落盘）：返回可选数据库名。"""
    endpoint = _normalize_endpoint(payload, require_password=True)
    databases = await _mysql(mysql_client.list_databases, **_driver_kwargs(endpoint))
    return {"databases": databases}


async def probe_saved(name: str) -> dict:
    """用**已保存凭据**探测：密码不回传前端，修改时重新选库只能走这里。"""
    conn = find_connection(name)
    databases = await _mysql(
        mysql_client.list_databases,
        host=conn.host, port=conn.port, username=conn.username, password=conn.password,
    )
    return {"databases": databases}


async def create_connection(payload: dict) -> dict:
    """校验 → 真实连通验证（含目标库存在）→ 落盘前查重 → 写清单。

    先验证后落盘：验证失败不留下任何记录（同 mcp_publish 的「先起容器、后落注册表」顺序）。
    """
    data = _normalize(payload, require_password=True)
    await _mysql(mysql_client.verify_database, **_driver_kwargs(data))

    with _LOCK:
        items = read_all()
        ensure_unique(items, data["name"], "数据库连接")
        stamp = _now()
        conn = DatabaseConnection(**data, created_at=stamp, updated_at=stamp)
        items.append(conn)
        _write_all(items)
    return public_view(conn)


def _merge_update(payload: dict, current: DatabaseConnection) -> dict:
    """更新语义：密码空串/缺省 → 沿用原值；其余字段全量替换（缺省字段沿用原值）。"""
    merged = current.model_dump()
    for key in ("db_type", "name", "host", "port", "username", "database"):
        if key in payload and payload[key] not in (None, ""):
            merged[key] = payload[key]
    new_password = str(payload.get("password") or "")
    merged["password"] = new_password or current.password
    return merged


async def update_connection(name: str, payload: dict) -> dict:
    """更新连接（spec FR-018）：仅改名不触发连通验证；连接参数变更才用新参数重验。"""
    current = find_connection(name)
    data = _normalize(_merge_update(payload, current), require_password=False)

    # database 也在服务端重验范围内：改库后必须确认新库真实可达
    changed = any(data[key] != getattr(current, key) for key in ("host", "port", "username", "password", "database"))
    if changed:
        await _mysql(mysql_client.verify_database, **_driver_kwargs(data))

    with _LOCK:
        items = read_all()
        idx = find_index(items, (name or "").strip(), "数据库连接")
        ensure_unique(items, data["name"], "数据库连接", exclude_name=(name or "").strip())
        updated = DatabaseConnection(**data, created_at=current.created_at, updated_at=_now())
        items[idx] = updated
        _write_all(items)
    return public_view(updated)


def delete_connection(name: str) -> dict:
    with _LOCK:
        items = read_all()
        idx = find_index(items, (name or "").strip(), "数据库连接")
        removed = items.pop(idx)
        _write_all(items)
    return {"name": removed.name, "message": f"已删除数据库连接「{removed.name}」"}


async def list_tables(name: str) -> dict:
    conn = find_connection(name)
    tables = await _mysql(
        mysql_client.list_tables,
        host=conn.host, port=conn.port, username=conn.username, password=conn.password, database=conn.database,
    )
    return {"database": conn.database, "tables": tables}


async def get_table_schema(name: str, table: str) -> dict:
    conn = find_connection(name)
    schema = await _mysql(
        mysql_client.table_schema,
        host=conn.host, port=conn.port, username=conn.username, password=conn.password,
        database=conn.database, table=table,
    )
    return schema
