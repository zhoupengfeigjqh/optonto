"""固定服务重启与就绪轮询（services.mcp_lifecycle）。

覆盖：白名单外 404、容器不存在 404、Docker 操作失败 502、``/health`` 20s 未就绪 504（带日志尾部）、
成功返回、以及「生成接口后重启失败不回滚」的降级返回值。

docker 与 ``/health`` 全部打桩（章程 III：外部依赖 MUST 打桩、禁止真实网络）。
单条命令复现：
    cd core-backend && python -m unittest tests.test_mcp_lifecycle -v
"""

import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from errors import NotFoundError, ServiceUnavailableError, UpstreamTimeoutError  # noqa: E402
from services import mcp_lifecycle  # noqa: E402


class FakeContainer:
    def __init__(self):
        self.restarted = False

    def restart(self, timeout: int = 10) -> None:
        self.restarted = True


class FakeContainers:
    def __init__(self, container=None, error: Exception | None = None):
        self._container = container
        self._error = error

    def get(self, name: str):
        if self._error is not None:
            raise self._error
        return self._container


class FakeClient:
    def __init__(self, container=None, error: Exception | None = None):
        self.containers = FakeContainers(container, error)


class RestartCase(unittest.TestCase):
    def run_async(self, coro):
        return asyncio.run(coro)

    def test_unknown_service_404(self):
        with self.assertRaises(NotFoundError) as ctx:
            self.run_async(mcp_lifecycle.restart("published"))
        self.assertEqual(ctx.exception.status_code, 404)

    def test_container_missing_404(self):
        with patch.object(mcp_lifecycle, "_client", return_value=FakeClient(error=RuntimeError("no such"))), \
                patch.object(mcp_lifecycle, "_is_not_found", return_value=True):
            with self.assertRaises(NotFoundError) as ctx:
                self.run_async(mcp_lifecycle.restart("business"))
        self.assertIn("optonto-business-mcp", str(ctx.exception.detail))

    def test_docker_failure_502(self):
        with patch.object(mcp_lifecycle, "_client", return_value=FakeClient(error=RuntimeError("daemon down"))), \
                patch.object(mcp_lifecycle, "_is_not_found", return_value=False):
            with self.assertRaises(ServiceUnavailableError) as ctx:
                self.run_async(mcp_lifecycle.restart("business"))
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertIn("daemon down", str(ctx.exception.detail))

    def test_ready_timeout_504_with_log_tail(self):
        container = FakeContainer()
        with patch.object(mcp_lifecycle, "_client", return_value=FakeClient(container=container)), \
                patch.object(mcp_lifecycle, "READY_TIMEOUT_S", 0.01), \
                patch.object(mcp_lifecycle, "READY_INTERVAL_S", 0.001), \
                patch("services.mcp_publish_containers.container_state",
                      return_value={"status": "running", "running": True}), \
                patch.object(mcp_lifecycle, "_container_ip", return_value=None), \
                patch.object(mcp_lifecycle, "_log_tail", return_value="Traceback: bad config"):
            with self.assertRaises(UpstreamTimeoutError) as ctx:
                self.run_async(mcp_lifecycle.restart("business"))
        self.assertTrue(container.restarted)
        self.assertEqual(ctx.exception.status_code, 504)
        self.assertIn("bad config", str(ctx.exception.detail))

    def test_restart_success_returns_service_state(self):
        container = FakeContainer()
        with patch.object(mcp_lifecycle, "_client", return_value=FakeClient(container=container)), \
                patch.object(mcp_lifecycle, "wait_ready", new=AsyncMock()) as ready:
            result = self.run_async(mcp_lifecycle.restart("business"))
        self.assertTrue(container.restarted)
        ready.assert_awaited_once_with("optonto-business-mcp", 8004)
        self.assertEqual(result["service"], "business")
        self.assertTrue(result["running"])
        self.assertIn("已重启并就绪", result["message"])


class RestartBusinessCase(unittest.TestCase):
    """生成/删除接口后的重启入口：失败不抛，结果放进响应（文件不回滚）。"""

    def test_failure_is_reported_not_raised(self):
        failure = UpstreamTimeoutError("optonto-business-mcp", "未就绪")
        with patch.object(mcp_lifecycle, "restart", new=AsyncMock(side_effect=failure)):
            result = asyncio.run(mcp_lifecycle.restart_business())
        self.assertFalse(result["running"])
        self.assertEqual(result["service"], "business")
        self.assertIn("重启失败", result["message"])
        self.assertIn("未就绪", result["message"])

    def test_success_passes_through(self):
        ok = {"service": "business", "running": True, "message": "已重启并就绪"}
        with patch.object(mcp_lifecycle, "restart", new=AsyncMock(return_value=ok)):
            self.assertEqual(asyncio.run(mcp_lifecycle.restart_business()), ok)


if __name__ == "__main__":
    unittest.main()
