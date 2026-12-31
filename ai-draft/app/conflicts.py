"""冲突公理有界定位（纯诊断，不改变运行终态、检查结论与交付状态）。

反事实探测：从最终答案移除候选条目后重新编译，并用同一本地 HermiT 工具复判；
单条移除后不再 ``inconsistent/unsatisfiable`` 的条目列为候选；无单条候选时在预算内
用有界删除法求最小冲突集（MUS）。所有外部调用经注入的 ``probe(xml, timeout)`` 完成。
"""
from __future__ import annotations

import time

from . import config
from .compiler import compile_answer
from .exclusions import constraint_entries, remove_by_signatures

_UNSAT_CODES = ("inconsistent", "unsatisfiable")


def _remaining(deadline: float, now) -> float:
    return deadline - now()


def _summaries(entries: list[dict], indices) -> list[dict]:
    return [{key: entry.get(key) for key in
             ("signature", "axiom_id", "kind", "text", "sources", "locked", "origin")}
            for entry in (entries[index] for index in indices)]


class _Prober:
    """统计探测次数、执行剩余超时并解释 probe 结果。"""

    def __init__(self, answer: dict, base_uri: str, probe, *, deadline: float, max_probes: int,
                 now):
        self.answer = answer
        self.base_uri = base_uri
        self.probe = probe
        self.deadline = deadline
        self.max_probes = max(0, int(max_probes))
        self.now = now
        self.used = 0
        self.error: str | None = None
        self.exhausted: str | None = None

    def _guard(self) -> bool:
        remaining = _remaining(self.deadline, self.now)
        if remaining <= 0:
            self.exhausted = self.exhausted or "budget"
            return False
        if self.used >= self.max_probes:
            self.exhausted = self.exhausted or "probes"
            return False
        return True

    def run(self, subtract: set[str]) -> str | None:
        """返回 ``clear`` / ``unsat``；预算/次数耗尽返回 ``None``，探测异常记 error 并返回 None。"""
        if not self._guard():
            return None
        reduced, _ = remove_by_signatures(self.answer, subtract)
        try:
            xml, _ttl = compile_answer(reduced, self.base_uri)
        except Exception as error:  # 编译失败按探测异常降级
            self.error = f"反事实编译失败：{type(error).__name__}"
            return None
        remaining = max(0.1, _remaining(self.deadline, self.now))
        self.used += 1
        try:
            result = self.probe(xml, remaining)
        except Exception as error:
            self.error = f"探测异常：{type(error).__name__}"
            return None
        if not isinstance(result, dict):
            self.error = "探测结果格式异常"
            return None
        kind = result.get("kind")
        code = str(result.get("code") or "")
        if kind == "pass":
            return "clear"
        if kind == "fail" and code in _UNSAT_CODES:
            return "unsat"
        self.error = f"探测不可用（{code or kind or 'unknown'}）"
        return None


def locate_conflicts(answer: dict, base_uri: str, probe, *, budget_s: float | None = None,
                     max_probes: int | None = None, max_candidates: int | None = None,
                     now=None, code: str = "inconsistent") -> dict:
    """定位可解除 HermiT 冲突的约束公理，返回 conflict 结果（不抛出探测异常）。"""
    clock = now or time.monotonic
    budget = float(config.CONFLICT_BUDGET_S if budget_s is None else budget_s)
    probes_limit = int(config.CONFLICT_MAX_PROBES if max_probes is None else max_probes)
    candidate_limit = int(config.CONFLICT_MAX_CANDIDATES if max_candidates is None else max_candidates)
    deadline = clock() + max(0.0, budget)
    all_entries = constraint_entries(answer)
    entries = all_entries[:max(0, candidate_limit)]
    truncated = len(all_entries) > len(entries)
    result = {"code": code, "complete": False, "detail": "", "candidates": [], "groups": []}
    if not entries:
        result["detail"] = "终态答案不含可人工排除的约束公理，冲突可能来自不可排除的类/属性声明，可尝试编辑原问题或重新生成"
        return result

    prober = _Prober(answer, base_uri, probe, deadline=deadline, max_probes=probes_limit, now=clock)
    candidates: list[int] = []
    for index, entry in enumerate(entries):
        state = prober.run({entry["signature"]})
        if state is None:
            break
        if state == "clear":
            candidates.append(index)
    incomplete_reasons = []
    if truncated:
        incomplete_reasons.append(f"候选条目超过上限 {candidate_limit} 条，仅探测固定顺序前 {candidate_limit} 条")
    if prober.exhausted == "budget":
        incomplete_reasons.append(f"已用完 {budget:g} 秒定位预算")
    elif prober.exhausted == "probes":
        incomplete_reasons.append(f"已达到探测次数上限 {probes_limit} 次")
    if prober.error:
        incomplete_reasons.append(prober.error)

    complete = not incomplete_reasons
    if candidates:
        result["candidates"] = _summaries(entries, candidates)
        result["complete"] = complete
        prefix = f"已定位 {len(candidates)} 条可解除冲突的单条公理"
        result["detail"] = prefix if complete else prefix + "（定位未完成：" + "；".join(incomplete_reasons) + "）"
        return result

    # 无单条候选：在剩余预算/次数内用有界删除法求最小冲突集（MUS）
    group = list(range(len(entries)))
    all_indices = set(group)
    if complete:
        for index in list(group):
            trial = set(group)
            trial.discard(index)
            subtract = {entries[i]["signature"] for i in (all_indices - trial)}
            state = prober.run(subtract)
            if state is None:
                complete = False
                break
            if state == "unsat":
                group = sorted(trial)
        if prober.exhausted == "budget":
            incomplete_reasons.append(f"已用完 {budget:g} 秒定位预算")
        elif prober.exhausted == "probes":
            incomplete_reasons.append(f"已达到探测次数上限 {probes_limit} 次")
        if prober.error:
            incomplete_reasons.append(prober.error)
        complete = complete and not incomplete_reasons
        if complete and group:
            result["groups"] = [{"group_id": "g-1", "axioms": _summaries(entries, group)}]

    result["complete"] = complete
    if result["groups"]:
        prefix = f"已定位 {len(result['groups'])} 个最小冲突集（排除组内任一条可消除该组冲突）"
    elif not complete:
        prefix = "未能完成冲突定位"
    else:
        prefix = "未定位到可解除冲突的约束公理，冲突可能来自不可排除的类/属性声明"
    result["detail"] = prefix if complete and not incomplete_reasons else prefix + "（" + "；".join(incomplete_reasons) + "）"
    return result
