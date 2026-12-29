"""任务工作区：引擎只写独立工作区，阶段产物、事件与状态均落在此目录。"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


class Workspace:
    """单个 run 的隔离工作区。所有写入先写临时文件再 os.replace。"""

    def __init__(self, run_id: str, root: Path | None = None):
        self.run_id = run_id
        self.dir = (root or config.WORKSPACE_ROOT) / run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.cancel_event = threading.Event()
        self._event_lock = threading.Lock()
        self._seq = self._load_last_seq()

    # ── 基础文件 ──────────────────────────────────────────────

    def path(self, name: str) -> Path:
        return self.dir / name

    def exists(self, name: str) -> bool:
        return self.path(name).is_file()

    def write_text(self, name: str, content: str) -> None:
        target = self.path(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f"{target.name}.tmp")
        tmp.write_text(content, encoding="utf-8")
        os.replace(tmp, target)

    def read_text(self, name: str, default: str | None = None) -> str | None:
        target = self.path(name)
        if not target.is_file():
            return default
        return target.read_text(encoding="utf-8")

    def write_json(self, name: str, data: Any) -> None:
        # 中文不转义；写入走原子替换，避免半成品被读取
        self.write_text(name, json.dumps(data, ensure_ascii=False, indent=2))

    def read_json(self, name: str, default: Any = None) -> Any:
        raw = self.read_text(name)
        if raw is None or not raw.strip():
            return default
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return default

    def ensure_json(self, name: str, factory) -> Any:
        data = self.read_json(name)
        if data is None:
            data = factory()
            self.write_json(name, data)
        return data

    # ── 状态快照 ──────────────────────────────────────────────

    def read_status(self) -> dict:
        return self.read_json("status.json") or {}

    def patch_status(self, **changes: Any) -> dict:
        current = self.read_status()
        current.update(changes)
        self.write_json("status.json", current)
        return current

    # ── 事件流 ────────────────────────────────────────────────

    def _load_last_seq(self) -> int:
        target = self.path("events.jsonl")
        last = 0
        if target.is_file():
            for line in target.read_text(encoding="utf-8").splitlines():
                try:
                    last = max(last, int(json.loads(line).get("seq", 0)))
                except (json.JSONDecodeError, TypeError, ValueError):
                    continue
        return last

    def emit(self, stage: str, event_type: str, actor: str, status: str,
             message: str, detail: str = "", data: dict | None = None) -> dict:
        with self._event_lock:
            self._seq += 1
            event = {
                "seq": self._seq,
                "ts": now_iso(),
                "stage": stage,
                "type": event_type,
                "actor": actor,
                "status": status,
                "message": message,
                "detail": detail,
            }
            if data:
                event["data"] = data
            with self.path("events.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(event, ensure_ascii=False) + "\n")
            return event

    @property
    def last_seq(self) -> int:
        return self._seq

    def cancelled(self) -> bool:
        return self.cancel_event.is_set() or self.path("cancel.flag").exists()

    def request_cancel(self) -> None:
        self.cancel_event.set()


class CancelledError(Exception):
    """任务被用户取消（非异常失败）。"""


class StageError(Exception):
    """阶段失败：携带稳定错误码与中文说明。"""

    def __init__(self, code: str, message: str, details: list[dict] | None = None):
        self.code = code
        self.message = message
        self.details = details or []
        super().__init__(message)
