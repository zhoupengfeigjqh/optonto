"""AI 初稿引擎内部服务客户端（仅 core 调用；不对外暴露引擎接口）。

引擎通过环境变量 AI_DRAFT_URL 指定（例如 http://optonto-ai-draft:8010）。
连接失败返回领域异常，由路由/全局处理器映射为统一错误体。
"""
from __future__ import annotations

import os

import httpx

from errors import NotConfiguredError, ServiceUnavailableError, UpstreamUnavailableError


def base_url() -> str:
    return os.getenv("AI_DRAFT_URL", "").strip().rstrip("/")


def configured() -> bool:
    return bool(base_url())


def _client(timeout: float = 30.0) -> httpx.Client:
    if not configured():
        raise NotConfiguredError("AI 初稿引擎服务尚未配置（AI_DRAFT_URL）")
    return httpx.Client(base_url=base_url(), timeout=timeout, trust_env=False)


def _request(method: str, path: str, *, timeout: float = 30.0, **kwargs) -> httpx.Response:
    try:
        with _client(timeout) as client:
            response = client.request(method, path, **kwargs)
    except httpx.TimeoutException:
        raise ServiceUnavailableError("AI 初稿引擎服务响应超时") from None
    except httpx.HTTPError:
        raise UpstreamUnavailableError("AI 初稿引擎服务", base_url()) from None
    if response.status_code == 404:
        return response
    if response.status_code >= 500:
        raise ServiceUnavailableError(f"AI 初稿引擎服务返回错误（HTTP {response.status_code}）")
    if response.status_code >= 400:
        raise ServiceUnavailableError(f"AI 初稿引擎请求被拒绝（HTTP {response.status_code}）")
    return response


def health(timeout: float = 2.5) -> dict:
    if not configured():
        return {"ok": False, "configured": False, "detail": "引擎服务尚未配置（AI_DRAFT_URL）"}
    try:
        response = _request("GET", "/internal/health", timeout=timeout)
        data = response.json()
        return {**data, "configured": True}
    except Exception as error:
        return {"ok": False, "configured": True, "detail": getattr(error, "detail", "引擎服务不可达")}


def execute(run_id: str, payload: dict) -> dict:
    response = _request("POST", f"/internal/runs/{run_id}/execute", timeout=15,
                        json={"payload": payload})
    return response.json()


def snapshot(run_id: str) -> dict | None:
    response = _request("GET", f"/internal/runs/{run_id}/snapshot", timeout=10)
    if response.status_code == 404:
        return None
    return response.json()


def events(run_id: str, after: int = 0) -> dict | None:
    response = _request("GET", f"/internal/runs/{run_id}/events", timeout=10,
                        params={"after": int(after)})
    if response.status_code == 404:
        return None
    return response.json()


def cancel(run_id: str) -> dict | None:
    response = _request("POST", f"/internal/runs/{run_id}/cancel", timeout=10)
    if response.status_code == 404:
        return None
    return response.json()


def list_files(run_id: str) -> list[dict]:
    response = _request("GET", f"/internal/runs/{run_id}/files", timeout=10)
    if response.status_code == 404:
        return []
    return list((response.json() or {}).get("files") or [])


def read_file(run_id: str, name: str) -> str | None:
    response = _request("GET", f"/internal/runs/{run_id}/files/{name}", timeout=15)
    if response.status_code == 404:
        return None
    return response.text


def delete(run_id: str) -> bool:
    response = _request("DELETE", f"/internal/runs/{run_id}", timeout=10)
    if response.status_code == 404:
        return False
    return bool((response.json() or {}).get("deleted"))
