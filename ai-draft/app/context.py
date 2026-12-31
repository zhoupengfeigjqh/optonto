"""运行上下文：阶段计时、事件、状态快照与模型调用（含 inflight 标记与响应缓存）。"""
from __future__ import annotations

import time
import hashlib
import json

import contract

from . import config
from .llm import ModelClient, ModelError
from .workspace import CancelledError, StageError, Workspace, now_iso

# 与各角色提示词对应。允许缺省可选集合，但不能把字符串或错误对象当作空列表。
_RESPONSE_FIELDS = {
    "CQAtomization": ("atoms",),
    "TermExtraction": ("candidates", "named_mentions"),
    "TermIdentification": ("terms", "dropped"),
    "TermRefinement": ("classes", "object_properties", "data_properties", "merges", "pruned"),
    "AxiomGeneration": ("axioms", "clarifications"),
    "TestGeneration": ("tests",),
    "OntoGeneration": ("classes", "object_properties", "data_properties"),
    "OntoCorrection": ("classes", "object_properties", "data_properties", "subclasses", "relations"),
}


def validate_response(agent: str, data) -> None:
    fields = _RESPONSE_FIELDS.get(agent, ())
    if not isinstance(data, dict) or (fields and not any(k in data for k in fields)):
        raise StageError("invalid_response", f"{agent} 未返回预期的 JSON 字段")
    for field in fields:
        rows = data.get(field, [])
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise StageError("invalid_response", f"{agent}.{field} 格式错误")
        for row in rows:
            for name in ("sources", "aliases", "merged"):
                if name in row and (not isinstance(row[name], list)
                                    or not all(isinstance(v, str) for v in row[name])):
                    raise StageError("invalid_response", f"{agent}.{field}.{name} 应为字符串数组")


STAGE_STATUS_RUNNING = "process"
STAGE_STATUS_DONE = "finish"
STAGE_STATUS_SKIPPED = "skip"
STAGE_STATUS_ERROR = "error"


def _event_status(stage_status: str) -> str:
    return {
        STAGE_STATUS_DONE: "ok",
        STAGE_STATUS_SKIPPED: "skipped",
        STAGE_STATUS_ERROR: "failed",
        STAGE_STATUS_RUNNING: "running",
    }.get(stage_status, "ok")


class RunContext:
    """单次 run 的执行上下文；所有状态写入工作区，core 通过轮询镜像。"""

    def __init__(self, payload: dict, workspace: Workspace, client: ModelClient | None = None):
        self.payload = payload or {}
        self.ws = workspace
        self.client = client if client is not None else ModelClient(
            _client_config(self.payload))
        self.run_id = str(self.payload.get("run_id") or workspace.run_id)
        self.base_uri = str(self.payload.get("base_uri") or "")
        self.mode = str(self.payload.get("mode") or "standard")
        self.options = contract.effective_options(self.mode, self.payload.get("options"))
        self.questions = list(self.payload.get("questions") or [])
        self.aux = dict(self.payload.get("aux") or {})
        self.provider = str(self.payload.get("provider") or "online")
        self.model = str(self.payload.get("model") or "")
        self.claro_lang = contract.effective_claro_lang(self.payload.get("claro_lang"))
        self.decisions = list(self.payload.get("decisions") or [])
        self.parent_run_id = self.payload.get("parent_run_id")
        self.resume = bool(self.payload.get("resume"))
        self.reused_from = str((self.payload.get("reuse") or {}).get("source_run_id") or "")
        self.exclusions = [dict(item) for item in (self.payload.get("exclusions") or [])
                           if isinstance(item, dict) and item.get("signature")]
        self.revision = (dict(self.payload["revision"])
                         if isinstance(self.payload.get("revision"), dict) else None)

        existing = self.ws.read_status()
        self.stage_records: dict[str, dict] = {
            item["key"]: dict(item) for item in (existing.get("stages") or []) if item.get("key")
        }
        self.term_calls: dict[str, dict] = {
            item["key"]: dict(item) for item in (existing.get("term_calls") or []) if item.get("key")
        }
        self.stats: dict = dict(existing.get("stats") or _empty_stats())
        self.checks: list[dict] = list(existing.get("checks") or [])
        self.corrections = self.ws.read_json("corrections.json") or []
        self.phase_starts: dict[str, float] = {}
        self.route: str | None = None
        self.failure: dict | None = None
        self.cancelled = False
        self.started_monotonic = time.monotonic()
        self.started_at = existing.get("started_at") or now_iso()

    # ── 取消与阶段 ────────────────────────────────────────────

    def check_cancel(self) -> None:
        if self.ws.cancelled():
            raise CancelledError()

    def _dependencies(self) -> str:
        # 不记录密钥或原始请求。状态恢复只接受相同模型和建模输入。
        values = [self.payload.get(k) for k in (
            "input_fingerprint", "questions", "aux", "decisions", "parent_run_id", "base_uri",
            "provider", "model", "mode", "options", "claro_lang", "exclusions", "revision")]
        return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()

    def check_revision_reuse(self) -> None:
        """确定性排除修订必须复用父稿产物；缺少即显式失败，绝不回退到调用模型。"""
        revision = self.revision or {}
        if revision.get("kind") != "exclusions":
            return
        required = ("atoms.json", "cq_terms.json", "cq_identified_terms.json",
                    "cq_refined_terms.json", "axiom.json", "answer.json", "tests.json")
        if not self.reused_from or not all(self.ws.exists(name) for name in required):
            raise StageError("invalid_revision", "确定性排除修订缺少复用产物或未启用复用，已停止（不调用模型）")

    def checkpoint(self, outputs: list[str]) -> None:
        hashes = self.ws.read_json("checkpoint.json") or {}
        for name in outputs:
            content = self.ws.read_text(name)
            if content is not None:
                hashes[name] = hashlib.sha256(content.encode()).hexdigest()
        hashes["dependencies"] = self._dependencies()
        self.ws.write_json("checkpoint.json", hashes)

    def can_resume(self) -> bool:
        saved = self.ws.read_json("checkpoint.json")
        if not isinstance(saved, dict) or saved.pop("dependencies", None) != self._dependencies():
            return False
        for name, digest in saved.items():
            if name not in contract.ARTIFACT_FILES and name != "corrections.json":
                return False
            content = self.ws.read_text(name)
            if content is None or hashlib.sha256(content.encode()).hexdigest() != digest:
                return False
        return all(name in saved for key, stage in self.stage_records.items()
                   if key != "package" and self.stage_done(key) for name in stage.get("outputs", []))

    def stage_done(self, key: str) -> bool:
        """恢复/复用场景下该阶段是否已经完成。axioms 为必需阶段，跳过记录不算完成。"""
        record = self.stage_records.get(key) or {}
        if key == "axioms":
            return record.get("status") == STAGE_STATUS_DONE
        return record.get("status") in (STAGE_STATUS_DONE, STAGE_STATUS_SKIPPED)

    def begin_stage(self, key: str) -> None:
        self.check_cancel()
        self.phase_starts[key] = time.monotonic()
        record = {
            "key": key, "status": STAGE_STATUS_RUNNING, "started_at": now_iso(),
            "finished_at": None, "duration_ms": None, "detail": "",
            "warnings": [], "retries": 0, "reused_from": None, "outputs": [],
        }
        self.stage_records[key] = record
        self.ws.emit(key, "stage.started", key, "running", contract.STAGE_LABELS[key])
        self._persist(stage=key)

    def finish_stage(self, key: str, detail: str = "", *, warnings: list[str] | None = None,
                     reused_from: str | None = None, outputs: list[str] | None = None,
                     status: str = STAGE_STATUS_DONE, event_status: str | None = None) -> None:
        record = self.stage_records.setdefault(key, {"key": key, "retries": 0})
        started = self.phase_starts.get(key)
        if reused_from or status == STAGE_STATUS_SKIPPED:
            duration = None
        elif started is not None:
            duration = int((time.monotonic() - started) * 1000)
        else:
            duration = record.get("duration_ms")
        record.update(
            status=status, finished_at=now_iso(), duration_ms=duration,
            detail=detail, reused_from=reused_from,
            warnings=list(warnings or record.get("warnings") or []),
            outputs=list(outputs or []),
        )
        self.checkpoint(record["outputs"])
        ev_status = event_status or _event_status(status)
        self.ws.emit(key, "stage.finished", key, ev_status, contract.STAGE_LABELS[key], detail)
        self._persist(stage=key)

    def skip_stage(self, key: str, reason: str, detail: str = "", *, reused_from: str | None = None) -> None:
        self.finish_stage(key, detail or reason, status=STAGE_STATUS_SKIPPED,
                          event_status="skipped", reused_from=reused_from,
                          outputs={"axioms": ["axiom.json"], "tests": ["tests.json"]}.get(key))

    def fail_stage(self, key: str, detail: str, code: str = "stage_failed") -> None:
        record = self.stage_records.setdefault(key, {"key": key, "retries": 0})
        started = self.phase_starts.get(key)
        record.update(
            status=STAGE_STATUS_ERROR, finished_at=now_iso(),
            duration_ms=int((time.monotonic() - started) * 1000) if started is not None else None,
            detail=detail,
        )
        self.ws.emit(key, "stage.finished", key, "failed", contract.STAGE_LABELS[key], detail,
                     data={"code": code})
        self._persist(stage=key)

    # ── terms 三子调用 ────────────────────────────────────────

    def begin_term_call(self, key: str) -> None:
        self.phase_starts[f"term:{key}"] = time.monotonic()
        self.term_calls[key] = {
            "key": key, "label": next((c["label"] for c in contract.TERM_SUBCALLS if c["key"] == key), key),
            "status": STAGE_STATUS_RUNNING, "duration_ms": None, "detail": "", "reused_from": None,
        }
        self._persist()

    def finish_term_call(self, key: str, detail: str = "", *, status: str = STAGE_STATUS_DONE,
                         reused_from: str | None = None) -> None:
        started = self.phase_starts.get(f"term:{key}")
        record = self.term_calls.setdefault(key, {"key": key, "label": key})
        record.update(
            status=status,
            duration_ms=None if (started is None or reused_from or status == STAGE_STATUS_SKIPPED)
            else int((time.monotonic() - started) * 1000),
            detail=detail, reused_from=reused_from,
        )
        self._persist()

    # ── 模型调用（inflight 标记 + 响应缓存防重复计费）──────────

    async def agent_json(self, stage: str, agent: str, system: str, user: str, *,
                         key: str, max_tokens: int | None = None,
                         attempts: int | None = None):
        """调用模型并返回 JSON。成功响应立即写入 responses/{key}.json 后清除 inflight。

        若同一 key 的响应已保存（重启恢复/阶段内重试），直接复用而不重复调用模型。
        attempts 可覆盖传输层重试次数（修复轮默认只调用一次，失败由调用方回退）。
        """
        cache_name = f"responses/{key}.json"
        cached = self.ws.read_json(cache_name)
        if self.ws.exists(cache_name):
            if cached is None:
                raise StageError("invalid_checkpoint", f"{agent} 已保存响应损坏，停止重复请求")
            validate_response(agent, cached)
            return cached
        last_error: ModelError | None = None
        total = max(1, int(attempts if attempts is not None else config.LLM_ATTEMPTS))
        for attempt in range(1, total + 1):
            self.check_cancel()
            self.ws.patch_status(inflight={
                "stage": stage, "agent": agent, "key": key, "started_at": now_iso(),
            })
            try:
                data = await self.client.chat_json(system, user, max_tokens=max_tokens)
            except ModelError as error:
                last_error = error
                self.ws.patch_status(inflight=None)
                self.stats["llm_calls"] = int(self.stats.get("llm_calls") or 0) + 1
                self._persist()
                if error.code == "timeout":
                    raise StageError("timeout", f"{agent} 请求超时，模型是否已处理未知，已停止自动重试") from error
                if error.code == "output_truncated":
                    self.ws.emit(stage, "agent.failed", agent, "failed",
                                 f"{agent}：模型输出超过输出预算被截断", error.message,
                                 data={"code": error.code})
                    raise StageError(error.code, f"{agent}：{error.message}") from error
                if attempt < total:
                    record = self.stage_records.setdefault(stage, {"key": stage})
                    record["retries"] = record.get("retries", 0) + 1
                    self.ws.emit(stage, "agent.retry", agent, "warn",
                                 f"{agent} 调用失败（{error.message}），自动重试（{attempt}/{total - 1}）")
                    continue
                self.ws.emit(stage, "agent.failed", agent, "failed",
                             f"{agent} 调用失败：{error.message}", data={"code": error.code})
                raise StageError(error.code, f"{agent}：{error.message}") from error
            self.stats["llm_calls"] = int(self.stats.get("llm_calls") or 0) + 1
            try:
                validate_response(agent, data)
            except StageError:
                self.ws.patch_status(inflight=None)
                raise
            self.ws.write_json(cache_name, data)
            self.ws.patch_status(inflight=None)
            self._persist()
            return data
        raise StageError("model_failed", str(last_error or "模型调用失败"))

    # ── 状态快照 ──────────────────────────────────────────────

    def _stages_snapshot(self) -> list[dict]:
        ordered = []
        for key in contract.STAGE_KEYS:
            record = self.stage_records.get(key) or {
                "key": key, "status": "wait", "started_at": None, "finished_at": None,
                "duration_ms": None, "detail": "", "warnings": [], "retries": 0,
                "reused_from": None, "outputs": [],
            }
            ordered.append(record)
        return ordered

    def _term_snapshot(self) -> list[dict]:
        ordered = []
        for item in contract.TERM_SUBCALLS:
            record = self.term_calls.get(item["key"]) or {
                "key": item["key"], "label": item["label"], "status": "wait",
                "duration_ms": None, "detail": "", "reused_from": None,
            }
            ordered.append(record)
        return ordered

    def _persist(self, **extra) -> dict:
        self.stats["elapsed_ms"] = int((time.monotonic() - self.started_monotonic) * 1000)
        snapshot = {
            **extra,
            "run_id": self.run_id,
            "status": "running",
            "started_at": self.started_at,
            "stage": extra.get("stage") or self._current_stage(),
            "stages": self._stages_snapshot(),
            "term_calls": self._term_snapshot(),
            "stats": dict(self.stats),
            "checks": list(self.checks),
            "last_event_id": self.ws.last_seq,
            "mode": self.mode, "options": self.options,
            "provider": self.provider, "model": self.model,
            "base_uri": self.base_uri,
            "parent_run_id": self.parent_run_id,
        }
        current = self.ws.read_status()
        # 已取消/终态任务不得被运行中写入覆盖（取消与终态互斥）
        if current.get("status") in ("cancelled", "succeeded", "failed"):
            snapshot["status"] = current["status"]
        merged = {**current, **snapshot}
        self.ws.write_json("status.json", merged)
        self.ws.write_json("steps.json", {
            "run_id": self.run_id, "stages": self._stages_snapshot(),
            "term_calls": self._term_snapshot(),
        })
        return merged

    def _current_stage(self) -> str | None:
        for record in self.stage_records.values():
            if record.get("status") == STAGE_STATUS_RUNNING:
                return record["key"]
        return None


def _empty_stats() -> dict:
    return {
        "cq_count": 0, "atomic_cq_count": 0, "class_count": 0,
        "object_property_count": 0, "datatype_property_count": 0,
        "axiom_count": 0, "test_count": 0, "checks_passed": 0,
        "checks_total": 0, "llm_calls": 0, "elapsed_ms": 0,
        "corrections": 0,
    }


def _client_config(payload: dict):
    from .llm import ModelConfig
    cfg = payload.get("model_config") or {}
    return ModelConfig(
        provider=str(payload.get("provider") or "online"),
        model=str(payload.get("model") or ""),
        base_url=str(cfg.get("base_url") or ""),
        api_key=str(cfg.get("api_key") or ""),
    )
