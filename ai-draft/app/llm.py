"""模型适配层：仅本模块访问配置的模型地址（在线 API 或 Ollama）。

边界（方案 §3）：
- 提供方由调用方显式指定，二者之间不自动回退；
- Ollama 请求不携带在线密钥；
- 密钥只在内存中使用，绝不写入工作区或日志。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

import httpx

from . import config


class ModelError(Exception):
    """模型调用失败：code 供结构化分类，message 为面向用户的中文说明。"""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class ModelConfig:
    provider: str          # online | ollama
    model: str
    base_url: str = ""
    api_key: str = ""      # 仅在线 API 使用，不落盘


def _strip_fence(text: str) -> str:
    text = (text or "").strip()
    if text.startswith("```"):
        parts = text.split("\n", 1)
        text = parts[1] if len(parts) > 1 else text[3:]
        text = text.rsplit("```", 1)[0].strip()
    return text


def parse_json_content(content: str):
    """模型输出 → JSON；剥离围栏并在必要时提取首个 JSON 结构。"""
    text = _strip_fence(content)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"[\[{]", text)
        if match:
            try:
                return json.JSONDecoder().raw_decode(text, match.start())[0]
            except json.JSONDecodeError:
                pass
        raise ModelError("invalid_json", "模型返回内容不是有效 JSON") from None


class ModelClient:
    """异步模型客户端（在线 OpenAI 兼容接口 / Ollama /api/chat）。"""

    def __init__(self, cfg: ModelConfig):
        self.cfg = cfg

    async def chat_text(self, system: str, user: str, *, max_tokens: int | None = None,
                        temperature: float = 0.0) -> str:
        timeout = config.LLM_TIMEOUT
        limit = max_tokens or config.LLM_MAX_TOKENS
        if self.cfg.provider == "online":
            return await self._chat_online(system, user, limit, temperature, timeout)
        if self.cfg.provider == "ollama":
            return await self._chat_ollama(system, user, limit, temperature, timeout)
        raise ModelError("provider_invalid", "不支持的模型提供方")

    async def chat_json(self, system: str, user: str, *, max_tokens: int | None = None,
                        temperature: float = 0.0):
        content = await self.chat_text(system, user, max_tokens=max_tokens, temperature=temperature)
        return parse_json_content(content)

    async def _chat_online(self, system: str, user: str, limit: int,
                           temperature: float, timeout: int) -> str:
        if not self.cfg.base_url or not self.cfg.model:
            raise ModelError("not_configured", "在线模型尚未配置")
        url = self.cfg.base_url.rstrip("/") + "/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.cfg.api_key:
            headers["Authorization"] = f"Bearer {self.cfg.api_key}"
        payload = {
            "model": self.cfg.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": limit,
            "stream": False,
        }
        try:
            async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
                response = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException:
            raise ModelError("timeout", "模型服务响应超时") from None
        except httpx.HTTPError:
            raise ModelError("unreachable", "无法连接配置的模型服务") from None
        if response.status_code >= 400:
            raise ModelError("upstream_error", f"模型服务返回错误（HTTP {response.status_code}）")
        try:
            data = response.json()
            choice = data["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ModelError("output_truncated", "模型输出超过输出预算被截断")
            content = choice["message"]["content"]
            if not isinstance(content, str):
                raise ValueError()
            return content
        except ModelError:
            raise
        except (KeyError, IndexError, TypeError, ValueError):
            raise ModelError("invalid_response", "模型服务返回结构无法解析") from None

    async def _chat_ollama(self, system: str, user: str, limit: int,
                           temperature: float, timeout: int) -> str:
        if not self.cfg.base_url or not self.cfg.model:
            raise ModelError("not_configured", "Ollama 模型尚未配置")
        url = self.cfg.base_url.rstrip("/") + "/api/chat"
        payload = {
            "model": self.cfg.model,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": limit},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        try:
            # trust_env=False + 不设 Authorization：Ollama 不携带在线密钥
            async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
                response = await client.post(url, json=payload)
        except httpx.TimeoutException:
            raise ModelError("timeout", "Ollama 服务响应超时") from None
        except httpx.HTTPError:
            raise ModelError("unreachable", "无法连接配置的 Ollama 服务") from None
        if response.status_code >= 400:
            raise ModelError("upstream_error", f"Ollama 服务返回错误（HTTP {response.status_code}）")
        try:
            data = response.json()
            if isinstance(data, dict) and data.get("done_reason") == "length":
                raise ModelError("output_truncated", "Ollama 输出超过预算被截断")
            content = data["message"]["content"]
            if not isinstance(content, str):
                raise ValueError()
            return content
        except (KeyError, TypeError, ValueError):
            raise ModelError("invalid_response", "Ollama 服务返回结构无法解析") from None
