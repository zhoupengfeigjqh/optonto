"""固定 MCP 服务的重启与就绪轮询（运行时底座操作）。

与 ``routers.mcp_ctl``（接口层）的分工：本模块持有**服务键 → 容器/端口**的白名单事实源，
接口层只转发；容器操作与 ``/health`` 探活都在这里，业务层不 import fastapi。

就绪判据（spec FR-008 / plan D6）：``/health`` 返回 200，**而不是**容器 ``running``——
「容器起来了但配置非法、进程已退出」是最常见的假成功；只看 status 会把坏配置报成重启成功。

失败语义（与既有启停一致，章程 VI + plan D15）：
- 服务键不在白名单 → 404；
- 容器不存在 → 404；
- Docker 操作失败 → 502；
- 20s 内 ``/health`` 未就绪 → 504，附容器日志尾部（失败原因就在日志里）。
"""

import asyncio
import logging

import httpx

from errors import NotFoundError, ServiceUnavailableError, UpstreamTimeoutError

logger = logging.getLogger("core-backend")

# 就绪判定口径：20s 上限、0.5s 间隔（spec SC-003）
READY_TIMEOUT_S = 20.0
READY_INTERVAL_S = 0.5
HEALTH_TIMEOUT = httpx.Timeout(2.0, connect=1.0)

# 服务键 → 容器与容器内端口（唯一事实源；compose 的 container_name / Dockerfile 的 --port 应一致，
# 由 tests/test_service_topology_consistency.py 守护）。键名即角色，收不到任意容器名。
SERVICES: dict[str, dict] = {
    "ontology-query": {"container": "optonto-ontology-query-mcp", "port": 8002, "label": "本体查询 MCP"},
    "common-function": {"container": "optonto-common-function-mcp", "port": 8007, "label": "公共函数 MCP"},
    "function-executor": {"container": "optonto-ontology-function-executor", "port": 8006, "label": "函数执行服务"},
    "data-engine": {"container": "optonto-data-engine-executor", "port": 8005, "label": "数据引擎执行服务"},
    "business": {"container": "optonto-business-mcp", "port": 8004, "label": "business-mcp"},
}

# 接口层白名单（保持既有 ``routers.mcp_ctl.MCP_SERVICES`` 契约：键 → 容器名）
CONTAINERS: dict[str, str] = {key: spec["container"] for key, spec in SERVICES.items()}


def resolve(service_key: str) -> dict:
    """白名单校验：白名单外一律 404（docker.sock 等价宿主机 root，不能收任意容器名）。"""
    spec = SERVICES.get(service_key)
    if spec is None:
        raise NotFoundError(f"未知或不允许管控的 MCP 服务: {service_key}")
    return spec


def _client():
    import docker  # 延迟导入：无 docker 包时应用仍能正常启动
    return docker.from_env()


def _is_not_found(exc: Exception) -> bool:
    try:
        import docker
        return isinstance(exc, docker.errors.NotFound)
    except Exception:  # noqa: BLE001 —— 未安装 docker 包时按「非 NotFound」处理
        return False


def _log_tail(container_name: str, lines: int = 20) -> str:
    """容器日志尾部（≤1000 字符，契约上限；取不到返回空串，不遮蔽原始错误）。"""
    try:
        raw = _client().containers.get(container_name).logs(tail=lines)
        text = raw.decode("utf-8", errors="replace").strip()
    except Exception:  # noqa: BLE001 —— 日志只用于排障，失败不应改变错误类型
        return ""
    return text[-1000:]


def _container_ip(container_name: str) -> str | None:
    """容器在业务网络上的 IP（core 同网络可直连探活）；取不到返回 None。"""
    from services import mcp_publish_containers

    try:
        container = _client().containers.get(container_name)
        networks = (container.attrs.get("NetworkSettings") or {}).get("Networks") or {}
        entry = networks.get(mcp_publish_containers.resolve_network()) or next(iter(networks.values()), None)
        return (entry or {}).get("IPAddress") or None
    except Exception:  # noqa: BLE001
        return None


async def wait_ready(container_name: str, port: int) -> None:
    """轮询 ``/health`` 至 200；超时抛 504 并附日志尾部，进程已退出则提前失败。"""
    loop = asyncio.get_event_loop()
    deadline = loop.time() + READY_TIMEOUT_S
    last_state = "unknown"
    while loop.time() < deadline:
        from services import mcp_publish_containers

        state = mcp_publish_containers.container_state(container_name)
        last_state = state["status"]
        if not state["running"] and last_state in ("exited", "dead"):
            break  # 进程已退出（配置非法等）：此刻日志最有价值，不必等满超时
        if state["running"]:
            ip = _container_ip(container_name)
            if ip:
                try:
                    async with httpx.AsyncClient(timeout=HEALTH_TIMEOUT) as client:
                        resp = await client.get(f"http://{ip}:{port}/health")
                    if resp.status_code == 200:
                        return
                except Exception:  # noqa: BLE001 —— 未起来时的连接拒绝属预期，继续轮询
                    pass
        await asyncio.sleep(READY_INTERVAL_S)

    tail = _log_tail(container_name)
    raise UpstreamTimeoutError(
        container_name,
        f"20 秒内 /health 未就绪，状态: {last_state}" + (f"；容器日志: {tail}" if tail else ""),
    )


async def restart(service_key: str) -> dict:
    """重启并等待就绪。返回 ``{service, running, message}``（接口层直接作为响应体）。"""
    spec = resolve(service_key)
    container_name, port = spec["container"], spec["port"]

    try:
        container = _client().containers.get(container_name)
    except Exception as exc:  # noqa: BLE001 —— 驱动异常种类多，按 NotFound 分类
        if _is_not_found(exc):
            raise NotFoundError(f"容器 {container_name} 不存在（该固定服务未部署）") from exc
        raise ServiceUnavailableError(f"重启固定服务失败: {exc}") from exc

    try:
        container.restart(timeout=10)
    except Exception as exc:  # noqa: BLE001
        if _is_not_found(exc):
            raise NotFoundError(f"容器 {container_name} 不存在（该固定服务未部署）") from exc
        raise ServiceUnavailableError(f"重启固定服务失败: {exc}") from exc

    await wait_ready(container_name, port)
    logger.info("MCP 服务已重启并就绪：%s（%s）", service_key, container_name)
    return {
        "service": service_key,
        "running": True,
        "message": f"{spec['label']} 已重启并就绪",
    }


async def restart_business() -> dict:
    """生成/删除接口后的重启入口（失败不抛：结果放进响应，文件不回滚）。"""
    try:
        return await restart("business")
    except Exception as exc:  # noqa: BLE001 —— 重启失败不影响「已写入」，只如实回报
        logger.warning("business-mcp 重启失败：%s", exc)
        detail = getattr(exc, "detail", None) or str(exc)
        return {
            "service": "business",
            "running": False,
            "message": f"接口已写入，但 business-mcp 重启失败：{detail}",
        }
