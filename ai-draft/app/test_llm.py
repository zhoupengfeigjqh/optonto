"""模型适配层测试：提供方边界、JSON 提取、超时/错误映射与密钥不外泄（不发起真实网络）。"""
import json

import httpx
import pytest

from app import llm


class _Response:
    def __init__(self, status_code=200, data=None):
        self.status_code = status_code
        self._data = data if data is not None else {}

    def json(self):
        return self._data


class _FakeAsyncClient:
    def __init__(self, response=None, error=None):
        self.response = response or _Response()
        self.error = error
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, headers=None, json=None):
        self.calls.append({"url": url, "headers": headers, "json": json})
        if self.error is not None:
            raise self.error
        return self.response


def _install(monkeypatch, response=None, error=None):
    holder = {}

    def factory(**kwargs):
        client = _FakeAsyncClient(response, error)
        holder["client"] = client
        holder["timeout"] = kwargs.get("timeout")
        holder["trust_env"] = kwargs.get("trust_env")
        return client
    monkeypatch.setattr(llm.httpx, "AsyncClient", factory)
    return holder


def test_strip_fence_and_parse_json_content():
    assert llm._strip_fence("  ```json\n{\"a\": 1}\n```  ") == "{\"a\": 1}"
    assert llm._strip_fence("```plain") == "plain"
    assert llm.parse_json_content("{\"a\": 1}") == {"a": 1}
    assert llm.parse_json_content("说明文字 [1, 2] 结束") == [1, 2]
    with pytest.raises(llm.ModelError) as info:
        llm.parse_json_content("没有结构化内容")
    assert info.value.code == "invalid_json"
    with pytest.raises(llm.ModelError) as broken:
        llm.parse_json_content("{坏掉的")
    assert broken.value.code == "invalid_json"


def test_chat_dispatch_and_provider_errors(monkeypatch):
    client = llm.ModelClient(llm.ModelConfig(provider="other", model="m"))
    with pytest.raises(llm.ModelError) as info:
        __import__("asyncio").run(client.chat_text("s", "u"))
    assert info.value.code == "provider_invalid"

    async def fake_chat_text(system, user, **kwargs):
        return "```json\n{\"ok\": true}\n```"
    monkeypatch.setattr(client, "chat_text", fake_chat_text)
    assert __import__("asyncio").run(client.chat_json("s", "u")) == {"ok": True}

    for provider, message in (("online", "在线模型尚未配置"), ("ollama", "Ollama 模型尚未配置")):
        empty = llm.ModelClient(llm.ModelConfig(provider=provider, model="m", base_url=""))
        with pytest.raises(llm.ModelError) as err:
            __import__("asyncio").run(empty.chat_text("s", "u"))
        assert err.value.code == "not_configured" and err.value.message == message


def test_online_chat_paths(monkeypatch):
    payload = {"choices": [{"finish_reason": "stop", "message": {"content": "回答"}}]}
    response = _Response(200, payload)
    holder = _install(monkeypatch, response=response)
    cfg = llm.ModelConfig(provider="online", model="m", base_url="https://llm.example/", api_key="k")
    out = __import__("asyncio").run(llm.ModelClient(cfg).chat_text("系统", "用户", max_tokens=64))
    assert out == "回答"
    call = holder["client"].calls[0]
    assert call["url"] == "https://llm.example/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer k"
    assert call["json"]["max_tokens"] == 64 and call["json"]["stream"] is False
    assert holder["timeout"] == llm.config.LLM_TIMEOUT and holder["trust_env"] is False

    no_key = _install(monkeypatch, response=response)
    __import__("asyncio").run(llm.ModelClient(
        llm.ModelConfig(provider="online", model="m", base_url="https://llm.example")).chat_text("s", "u"))
    assert "Authorization" not in no_key["client"].calls[0]["headers"]

    cases = [
        (None, httpx.ReadTimeout("t"), "timeout"),
        (None, httpx.ConnectError("c"), "unreachable"),
        (_Response(500), None, "upstream_error"),
        (_Response(200, {"choices": [{"finish_reason": "length", "message": {"content": "x"}}]}),
         None, "output_truncated"),
        (_Response(200, {"choices": [{"message": {"content": 123}}]}), None, "invalid_response"),
        (_Response(200, {"choices": []}), None, "invalid_response"),
    ]
    for resp, err, code in cases:
        _install(monkeypatch, response=resp, error=err)
        with pytest.raises(llm.ModelError) as info:
            __import__("asyncio").run(llm.ModelClient(cfg).chat_text("s", "u"))
        assert info.value.code == code


def test_ollama_chat_paths(monkeypatch):
    response = _Response(200, {"message": {"content": "本地回答"}})
    holder = _install(monkeypatch, response=response)
    cfg = llm.ModelConfig(provider="ollama", model="qwen", base_url="http://ollama:11434/")
    out = __import__("asyncio").run(llm.ModelClient(cfg).chat_text("系统", "用户", temperature=0.2))
    assert out == "本地回答"
    call = holder["client"].calls[0]
    assert call["url"] == "http://ollama:11434/api/chat"
    assert call["headers"] is None
    assert call["json"]["options"] == {"temperature": 0.2, "num_predict": llm.config.LLM_MAX_TOKENS}

    cases = [
        (None, httpx.ReadTimeout("t"), "timeout"),
        (None, httpx.ConnectError("c"), "unreachable"),
        (_Response(503), None, "upstream_error"),
        (_Response(200, {"message": {"content": None}}), None, "invalid_response"),
        (_Response(200, {"message": {"content": "{}"}, "done_reason": "length"}), None, "output_truncated"),
        (_Response(200, {}), None, "invalid_response"),
    ]
    for resp, err, code in cases:
        _install(monkeypatch, response=resp, error=err)
        with pytest.raises(llm.ModelError) as info:
            __import__("asyncio").run(llm.ModelClient(cfg).chat_text("s", "u"))
        assert info.value.code == code
