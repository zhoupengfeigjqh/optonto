"""行为索引：行为名 → 归属条目（**不再发布 MCP 工具**）。

2026-10-19 方案 B（语义收敛，用户拍板）：数据引擎执行服务降为**零工具执行底座**
（`transport=none`）——它对 Agent 的唯一行为工具面是「自建发布」（core 编译清单、
门面只做转发）。本模块因此只保留 REST 入口需要的一件事：

- 已就绪行为 → 归属条目（`/call-behavior` 的归属一致性校验与报错文案）。

就绪判据仍是 ``mcp-shared/tool_contract.ready_behavior_names``（与 core 发布面同源，
**勿单边改动**）。未就绪行为只记一条本体级 WARNING、不建索引——调用时会由执行器报
「该行为未绑定数据引擎」，无需为此维护第二份名单。工具 schema 编译的唯一实现是
``mcp-shared/tool_contract``，由 core 的自建发布面使用——本服务不发布工具，就不该再有
一份发布逻辑。

（原名 ``behavior_tools.py``：职责曾是"把本体行为发布成一等 MCP 工具"，工具面下线后
改名，避免名字继续承诺一件已不存在的事。）
"""

import logging
import threading
import time

import data_store
from tool_contract import ready_behavior_names

logger = logging.getLogger(__name__)

# 缓存：指纹（mtime 组合）、已就绪条目、上次校验时间。
# 刷新校验按 _REFRESH_INTERVAL_S 限流：实例视图 BFS 会批量并发打同一目录，
# 每次调用都复核指纹会把请求串在磁盘 IO 上；限流后 0.5s 内复用结果，变更最多延迟 0.5s 生效。
_BEHAVIOR_CACHE: dict = {"fingerprint": None, "entries": {}, "checked_at": 0.0}
_BEHAVIOR_LOCK = threading.RLock()
# 重建串行锁：并发首请求只做一次全量 BFS，其余在缓存锁上短等后直接复用结果。
_REBUILD_LOCK = threading.Lock()
_REFRESH_INTERVAL_S = 0.5


def _is_fresh(cache: dict, now: float, force: bool) -> bool:
    """限流窗口内（或未知指纹时）是否可直接复用缓存。"""
    if force or cache["fingerprint"] is None:
        return False
    return now - cache["checked_at"] < _REFRESH_INTERVAL_S


def _build_entries() -> dict[str, dict]:
    """全量 BFS 构建索引：只读 .data，不持有缓存锁（copy-on-write 的「复制」阶段）。"""
    entries_raw: list[dict] = []
    for onto in data_store.list_all_ontologies():
        oid = onto.get("id")
        sc_name, on_name = onto.get("scenario_name"), onto.get("ontology_name")
        if oid is None or not sc_name or not on_name:
            continue
        try:
            data = data_store.load_ontology_data(sc_name, on_name)
        except Exception:
            continue
        # 契约 ⑥：只把**已就绪**（已映射）的行为记为可路由；未就绪者留痕供报错区分
        ready = ready_behavior_names(data)
        skipped: list[str] = []
        for behavior in data.get("behaviors") or []:
            if not isinstance(behavior, dict) or not behavior.get("name"):
                continue
            name = behavior["name"]
            if name not in ready:
                skipped.append(name)
                continue
            entries_raw.append({
                "ontology_id": oid,
                "ontology_name": on_name,
                "scenario_id": onto.get("scenario_id"),
                "scenario_name": sc_name,
                "name": name,
                "title": behavior.get("title"),
                "description": behavior.get("description"),
                "op_type": behavior.get("op_type"),
            })
        if skipped:
            # 本体级一行（未映射的本体常常整批未就绪，逐行为一条会刷屏）；设计器仍可见这些行为
            logger.warning("本体「%s」有 %d 个行为未就绪（映射缺失、冲突或权限受限），不可路由: %s",
                           on_name, len(skipped), "、".join(skipped))

    # 行为名跨本体重名：名字维度无法共存，entries 互相覆盖会静默路由到错误本体 →
    # 记 ERROR 并保留先出现者（确定性），由设计侧改名解决。
    entries: dict[str, dict] = {}
    for entry in entries_raw:
        name = entry["name"]
        if name in entries:
            logger.error(
                "行为名跨本体重名：%s 已由本体「%s」注册，本体「%s」的同名行为未注册（请改名）",
                name, entries[name].get("ontology_name"), entry.get("ontology_name"),
            )
            continue
        entries[name] = entry
    return entries


def load_behavior_index(force: bool = False) -> dict[str, dict]:
    """（重新）构建 行为名 → 归属条目，只收录**已就绪**行为；返回 entries。

    指纹未变时直接复用缓存；非强制刷新在限流窗口内直接复用上次结果（热加载语义，限流窗口 ≤0.5s）。
    全量 BFS 在 ``_REBUILD_LOCK`` 内串行（并发首请求不重复打磁盘），但**不持有 ``_BEHAVIOR_LOCK``**——
    构建完成后一次性原子替换（copy-on-write），读者不会在缓存锁上排成一列等 IO。
    """
    with _BEHAVIOR_LOCK:
        if _is_fresh(_BEHAVIOR_CACHE, time.monotonic(), force):
            return _BEHAVIOR_CACHE["entries"]

    with _REBUILD_LOCK:
        with _BEHAVIOR_LOCK:
            now = time.monotonic()
            if _is_fresh(_BEHAVIOR_CACHE, now, force):
                return _BEHAVIOR_CACHE["entries"]
            fingerprint = data_store.ontology_market_fingerprint()
            if (not force and _BEHAVIOR_CACHE["fingerprint"] is not None
                    and _BEHAVIOR_CACHE["fingerprint"] == fingerprint):
                _BEHAVIOR_CACHE["checked_at"] = time.monotonic()
                return _BEHAVIOR_CACHE["entries"]

        entries = _build_entries()
        with _BEHAVIOR_LOCK:
            _BEHAVIOR_CACHE.update(fingerprint=fingerprint, entries=entries,
                                   checked_at=time.monotonic())
        return entries


def behavior_entries() -> dict[str, dict]:
    """行为名 → 归属条目（只含已就绪行为；供 REST 入口做归属校验）。"""
    load_behavior_index()
    return _BEHAVIOR_CACHE["entries"]
