"""单进程短期输入快照。原件和解析结果只在内存中共享，不写入任务历史。"""
from __future__ import annotations

import os
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass

from errors import UnprocessableError
from services import draft_inputs
from services.draft_contract import contract

TTL = max(1, int(os.getenv("AI_DRAFT_INPUT_TTL", "1800")))
MAX_BYTES = 256 * 1024 * 1024
EXPIRED = "输入快照已失效，请重新检查输入"


@dataclass(frozen=True)
class Material:
    category: str
    name: str
    raw: bytes
    result: object
    original: dict


@dataclass(frozen=True)
class Snapshot:
    scope: tuple
    expires: float
    parsed: dict
    files: tuple[Material, ...]
    size: int


_cache: OrderedDict[str, Snapshot] = OrderedDict()
_lock = threading.Lock()
_timer = None


def _prune():
    global _timer
    with _lock:
        _timer = None
        now = time.monotonic()
        while _cache and next(iter(_cache.values())).expires <= now:
            _cache.popitem(last=False)
        if _cache:
            _schedule()


def _schedule():
    global _timer
    if _timer is None:
        delay = next(iter(_cache.values())).expires - time.monotonic()
        _timer = threading.Timer(max(1, delay), _prune)
        _timer.daemon = True
        _timer.start()


def _scope(oid, payload):
    return oid, payload.get("session", "")


def _lookup(oid, payload, token):
    with _lock:
        item = _cache.get(token)
        if not item or item.scope != _scope(oid, payload) or item.expires <= time.monotonic():
            raise UnprocessableError(EXPIRED)
        return item


def prepare(oid, payload):
    previous = payload.get("previous_input_id")
    snapshot = _lookup(oid, payload, previous) if previous else None
    prior = snapshot.files if snapshot else ()
    cached_text = None
    if payload.get("reuse_text"):
        if not snapshot or payload.get("cqs_text") or snapshot.parsed["source"]["kind"] != "text":
            raise UnprocessableError(EXPIRED)
        payload = {**payload, "cqs_text": snapshot.parsed["originals"][0]["text"]}
        cached_text = snapshot.parsed["questions"], snapshot.parsed["question_warnings"]
    reused = {}
    files = []

    def resolve(category, value):
        if not isinstance(value, str):
            return value
        if not value.isascii() or not value.isdigit() or len(value) > 2 or int(value) >= len(prior):
            raise UnprocessableError(EXPIRED)
        item = prior[int(value)]
        if item.category != category:
            raise UnprocessableError("附件分类与原检查结果不一致")
        reused[(category, item.name, id(item.raw))] = item
        return item.name, item.raw

    def parse(category, name, raw):
        item = reused.get((category, name, id(raw)))
        if not item:
            result = (draft_inputs.parse_question_file(name, raw) if category == "questions"
                      else draft_inputs.parse_aux_file(category, name, raw))
            item = Material(category, name, raw, result, {
                "category": category, "filename": name, "size": len(raw),
                "text": draft_inputs.decode_original(name, raw),
            })
        files.append(item)
        return item.result

    uploads = payload.get("aux_files") or []
    if len(uploads) > contract.MAX_UPLOAD_FILES:
        raise UnprocessableError("上传文件数量超限")
    aux = []
    for entry in uploads:
        category = entry["category"]
        name, raw = resolve(category, entry.get("ref", (entry.get("filename"), entry.get("bytes"))))
        aux.append({"category": category, "filename": name, "bytes": raw})
    data = {**payload, "aux_files": aux, "cqs_file": resolve("questions", payload.get("cqs_file"))}
    parsed = draft_inputs.build_inputs(data, parse_file=parse, cached_text=cached_text)
    originals = [f.original for f in files]
    text = data.get("cqs_text") or ""
    if not data["cqs_file"]:
        originals.insert(0, {"category": "questions", "filename": "questions.txt",
                             "size": len(text.encode("utf-8")), "text": text})
    parsed["originals"] = originals
    token = secrets.token_urlsafe(32)
    size = sum(o["size"] for o in originals) + 65536
    with _lock:
        _cache[token] = Snapshot(_scope(oid, payload), time.monotonic() + TTL, parsed, tuple(files), size)
        total = sum(s.size for s in _cache.values())
        while len(_cache) > 1 and (total > MAX_BYTES or len(_cache) > 128):
            total -= _cache.popitem(last=False)[1].size
        _schedule()
    result = draft_inputs.precheck_payload(parsed, compact=True)
    return {**result, "input_id": token, "expires_in": TTL}


def restore(oid, payload, base_uri):
    parsed = _lookup(oid, payload, payload["input_id"]).parsed
    if (payload.get("cqs_file") or payload.get("cqs_text") or payload.get("aux_files")
            or payload.get("previous_input_id") or not payload.get("input_fingerprint")
            or base_uri != parsed["base_uri"]):
        raise UnprocessableError("输入与检查结果不一致，请重新检查输入")
    return parsed.copy()
