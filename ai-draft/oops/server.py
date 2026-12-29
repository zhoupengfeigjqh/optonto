"""隔离的 OOPS! 执行单元（内部 HTTP，仅 ai-draft 引擎访问）。

只负责：校验规则白名单 → 在断网一次性容器内运行固定版本 OOPS! 离线镜像 → 返回结构化结果。
不接受任意命令、不开放公网接口、无全量扫描入口。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import contract  # noqa: E402

DOCKER_BIN = os.getenv("AI_DRAFT_DOCKER_BIN", "docker")
OOPS_IMAGE = os.getenv("AI_DRAFT_OOPS_IMAGE", "optonto-oops:offline")
TIMEOUT = int(os.getenv("AI_DRAFT_TOOL_TIMEOUT", "125"))
_cache = {"ts": 0.0, "ok": False, "detail": ""}


def _image_ready() -> tuple[bool, str]:
    now = time.monotonic()
    if now - _cache["ts"] < 10:
        return _cache["ok"], _cache["detail"]
    ok, detail = False, ""
    try:
        result = subprocess.run([DOCKER_BIN, "image", "inspect", OOPS_IMAGE],
                                capture_output=True, timeout=8)
        ok = result.returncode == 0
        if not ok:
            detail = f"本地镜像 {OOPS_IMAGE} 不可用"
    except Exception as error:
        detail = f"无法调用容器运行时：{type(error).__name__}"
    _cache.update(ts=now, ok=ok, detail=detail)
    return ok, detail


def validate_rules(rules) -> list[int]:
    if not isinstance(rules, list) or not rules:
        raise HTTPException(status_code=422, detail="OOPS! 规则集合不能为空（禁止全量扫描）")
    cleaned: list[int] = []
    for rule in rules:
        if not isinstance(rule, int) or isinstance(rule, bool):
            raise HTTPException(status_code=422, detail="OOPS! 规则编号必须是整数")
        if rule in contract.OOPS_FORBIDDEN:
            raise HTTPException(status_code=422, detail=f"禁用的 OOPS! 规则：P{rule}")
        if rule not in contract.OOPS_ALLOWED:
            raise HTTPException(status_code=422, detail=f"未知的 OOPS! 规则：P{rule}")
        if rule not in cleaned:
            cleaned.append(rule)
    return cleaned


class ScanRequest(BaseModel):
    xml: str
    rules: list[int]


app = FastAPI(title="optonto-oops", docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/health")
async def health():
    ok, detail = _image_ready()
    return {"ok": ok, "detail": detail, "mode": "offline-container"}


@app.post("/scan")
async def scan(body: ScanRequest):
    rules = validate_rules(body.rules)
    if not body.xml.strip():
        raise HTTPException(status_code=422, detail="缺少待检查的本体内容")
    ok, detail = _image_ready()
    if not ok:
        raise HTTPException(status_code=503, detail=detail or "OOPS! 本地执行单元不可用")
    command = [
        DOCKER_BIN, "run", "--rm", "--pull=never", "-i", "--network=none",
        "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--memory=1536m", "--pids-limit=128",
        "--cpus=2", "--log-driver=none", OOPS_IMAGE, *[str(r) for r in rules],
    ]
    try:
        result = subprocess.run(command, input=body.xml.encode("utf-8"),
                                capture_output=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=504, detail="OOPS! 检查超时（未验证）") from None
    except Exception as error:
        raise HTTPException(status_code=503, detail=f"OOPS! 执行失败（{type(error).__name__}）") from None
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", "ignore").strip()
        raise HTTPException(status_code=422, detail=(stderr[:300] or "OOPS! 容器执行失败"))
    try:
        return json.loads(result.stdout.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=502, detail="OOPS! 返回内容不是有效 JSON（未验证）") from None
