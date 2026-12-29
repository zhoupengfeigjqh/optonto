"""AI 初稿模型提供方选择与配置校验（不在两种提供方之间自动回退）。

- online：复用 llm_utils.read_model_config() 的校验规则与项目已配置的模型、地址、密钥引用；
  密钥只从环境变量读取并随内部请求传给模型适配层，不写盘、不入日志、不回传前端；
- ollama：仅当服务端同时配置 AI_DRAFT_OLLAMA_URL 与 AI_DRAFT_OLLAMA_MODEL 时可用，
  请求不携带在线密钥。
"""
from __future__ import annotations

import os
from urllib.parse import urlsplit

from errors import NotConfiguredError
from llm_utils import read_model_config
from services.draft_contract import contract


def _ollama() -> tuple[str, str]:
    url = os.getenv("AI_DRAFT_OLLAMA_URL", "").strip().rstrip("/")
    model = os.getenv("AI_DRAFT_OLLAMA_MODEL", "").strip()
    parts = urlsplit(url)
    if not model or parts.scheme not in {"http", "https"} or not parts.hostname:
        return "", ""
    return url, model


def online_status() -> dict:
    try:
        cfg = read_model_config()
    except NotConfiguredError as error:
        return {"available": False, "model": "", "detail": str(error.detail)}
    key = os.getenv(cfg.key_env, "").strip()
    if not key:
        return {"available": False, "model": cfg.model,
                "detail": f"未配置 LLM API Key，请在 config/.env 中设置 {cfg.key_env}"}
    return {"available": True, "model": cfg.model, "detail": ""}


def ollama_status() -> dict:
    url, model = _ollama()
    if url and model:
        return {"available": True, "model": model, "detail": ""}
    return {"available": False, "model": "",
            "detail": "服务端未同时配置 AI_DRAFT_OLLAMA_URL 与 AI_DRAFT_OLLAMA_MODEL"}


def availability_status() -> dict:
    """前端/健康检查使用的提供方可用性（不含密钥与完整配置细节）。"""
    return {"online": online_status(), "ollama": ollama_status(),
            "providers": list(contract.PROVIDERS),
            "labels": dict(contract.PROVIDER_LABELS)}


def available() -> dict[str, str]:
    """兼容旧接口：提供方 → 模型名（仅可用项）。"""
    status = availability_status()
    return {key: value["model"] for key, value in status.items()
            if key in contract.PROVIDERS and value.get("available")}


def resolve_provider(provider: str) -> dict:
    """解析提交/执行所用提供方配置；不可用时明确报错，禁止静默切换。"""
    if provider not in contract.PROVIDERS:
        raise NotConfiguredError("不支持的模型提供方")
    if provider == "online":
        status = online_status()
        if not status["available"]:
            raise NotConfiguredError(status["detail"] or "在线模型尚未配置")
        cfg = read_model_config()
        return {
            "provider": "online", "model": cfg.model, "base_url": cfg.base_url,
            "api_key": os.getenv(cfg.key_env, "").strip(),
        }
    status = ollama_status()
    if not status["available"]:
        raise NotConfiguredError(status["detail"] or "Ollama 模型尚未配置")
    url, model = _ollama()
    return {"provider": "ollama", "model": model, "base_url": url, "api_key": ""}


def public_model_config(provider: str) -> dict:
    """入库/回传用的模型信息（不含密钥）。"""
    if provider == "online":
        status = online_status()
        if not status["available"]:
            raise NotConfiguredError(status["detail"] or "在线模型尚未配置")
        return {"provider": "online", "model": status["model"]}
    status = ollama_status()
    if not status["available"]:
        raise NotConfiguredError(status["detail"] or "Ollama 模型尚未配置")
    return {"provider": "ollama", "model": status["model"]}
