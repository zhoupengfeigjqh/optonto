"""公共工具：环境变量加载、LLM 构建、LLM 调用壳、Markdown 代码围栏剥离。

此前各 router 各自复制了一份 .env 加载 + _build_llm + 围栏剥离 + ainvoke + json.loads，
统一收拢到这里：llm_json / llm_text 是 LLM 调用壳的单一实现，保证行为一致、减少重复。
"""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from errors import NotConfiguredError

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"

try:
    from langchain_openai import ChatOpenAI
except ImportError:
    ChatOpenAI = None


def load_env() -> None:
    """从项目根 config/.env 加载环境变量（幂等，已在环境中则不覆盖）。"""
    try:
        from dotenv import load_dotenv
        env_path = CONFIG_DIR / ".env"
        if env_path.exists():
            load_dotenv(env_path)
    except ImportError:
        pass


load_env()


@dataclass(frozen=True)
class ModelConfig:
    model: str
    key_env: str
    base_url: str


def read_model_config() -> ModelConfig:
    """每次调用使用 models 首项。配置只保存变量名，不保存密钥值。"""
    try:
        data = yaml.safe_load((CONFIG_DIR / "config.yaml").read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        # YAML 解析异常可能带原文，不能直接写入响应或日志。
        raise NotConfiguredError("无法读取 config/config.yaml，请检查文件和 YAML 格式") from None
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list) or not models or not isinstance(models[0], dict):
        raise NotConfiguredError("config/config.yaml 的 models 必须是非空模型列表")
    entry = models[0]
    model = entry.get("model")
    if not isinstance(model, str) or not model.strip():
        raise NotConfiguredError("请配置 config/config.yaml 的 models[0].model")
    key_ref = entry.get("api_key")
    if not isinstance(key_ref, str) or not re.fullmatch(r"\$[A-Za-z_][A-Za-z0-9_]*", key_ref):
        raise NotConfiguredError("models[0].api_key 只接受 $环境变量名，密钥请放在 config/.env")
    url = entry.get("base_url")
    if url is None and key_ref == "$DEEPSEEK_API_KEY":
        url = "https://api.deepseek.com"
    if not isinstance(url, str) or not url.strip().startswith(("https://", "http://")):
        raise NotConfiguredError("请为当前模型配置 models[0].base_url，避免将密钥发送给错误的服务")
    return ModelConfig(model.strip(), key_ref[1:], url.strip())


def build_llm(
    temperature: float = 0.7,
    streaming: bool = True,
    max_tokens: int | None = None,
    timeout: int | None = None,
    *,
    model_config: ModelConfig | None = None,
):
    """构建 LangChain 聊天模型。未安装依赖时返回 None，模型配置错误则明确报 503。

    ``max_tokens`` / ``timeout`` 仅在显式传入时下发：历史上各调用方均未设置输出上限，
    这里保持「不传即不改变既有行为」，只让新增调用（对话/摘要/本体生成）显式声明。
    """
    if ChatOpenAI is None:
        return None
    cfg = model_config or read_model_config()
    api_key = os.environ.get(cfg.key_env, "").strip()
    if not api_key:
        raise NotConfiguredError(f"未配置 LLM API Key，请在 config/.env 中设置 {cfg.key_env}")
    kwargs: dict = {
        "model": cfg.model,
        "openai_api_key": api_key,
        "openai_api_base": cfg.base_url,
        "temperature": temperature,
        "streaming": streaming,
    }
    if max_tokens:
        kwargs["max_tokens"] = max_tokens
    if timeout:
        kwargs["timeout"] = timeout
    return ChatOpenAI(**kwargs)


def strip_code_fence(text: str) -> str:
    """剥离 Markdown 代码围栏（```...```，含 ```json/```sql 语言标记）；无围栏时原样返回。"""
    text = text.strip()
    if text.startswith("```"):
        parts = text.split("\n", 1)
        text = parts[1] if len(parts) > 1 else text[3:]  # 无换行（如 ```json）时也安全
        text = text.rsplit("```", 1)[0]
        text = text.strip()
    return text


async def llm_text(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.3,
    max_tokens: int | None = None,
    timeout: int | None = None,
    *,
    model_config: ModelConfig | None = None,
):
    """调 LLM 取文本（剥离围栏）。返回 (text, raw)：
    - LLM 依赖不可用 → (None, None)
    - 成功 → (text, raw)
    """
    llm = build_llm(temperature=temperature, streaming=False, max_tokens=max_tokens, timeout=timeout,
                    model_config=model_config)
    if llm is None:
        return None, None
    from langchain_core.messages import HumanMessage, SystemMessage
    response = await llm.ainvoke([SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)])
    raw = str(response.content or "").strip()
    return strip_code_fence(raw), raw


async def llm_json(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.3,
    max_tokens: int | None = None,
    timeout: int | None = None,
    *,
    model_config: ModelConfig | None = None,
):
    """调 LLM 取 JSON（剥离围栏 + json.loads）。返回 (parsed, stripped)：
    - LLM 依赖不可用 → (None, None)
    - JSON 解析失败 → (None, stripped_text)，调用方自行决定报错文案
    - 成功 → (dict, stripped_text)
    """
    text, _ = await llm_text(system_prompt, user_prompt, temperature, max_tokens=max_tokens,
                             timeout=timeout, model_config=model_config)
    if text is None:
        return None, None
    try:
        return json.loads(text), text
    except json.JSONDecodeError:
        return None, text
