"""加载跨服务共享契约（唯一权威定义在 ai-draft/contract.py）。

core 与 ai-draft 引擎共用同一份阶段枚举、状态映射、交付判定与限额，
禁止在 core 复制一份常量；容器内由 Dockerfile 将契约复制到 /app/ai-draft/contract.py。
"""
from __future__ import annotations

import importlib.util
import os
from functools import lru_cache
from pathlib import Path


def _candidates() -> list[Path]:
    configured = os.getenv("AI_DRAFT_CONTRACT_PATH", "").strip()
    paths = [Path(configured)] if configured else []
    repo_root = Path(__file__).resolve().parents[2]
    paths.extend([
        repo_root / "ai-draft" / "contract.py",
        repo_root / "ai-draft-contract.py",
        Path("/app/ai-draft/contract.py"),
    ])
    return paths


@lru_cache(maxsize=1)
def load():
    for path in _candidates():
        if path.is_file():
            spec = importlib.util.spec_from_file_location("ai_draft_contract", path)
            module = importlib.util.module_from_spec(spec)
            assert spec and spec.loader
            spec.loader.exec_module(module)
            return module
    raise RuntimeError("未找到 AI 初稿共享契约 ai-draft/contract.py")


contract = load()
