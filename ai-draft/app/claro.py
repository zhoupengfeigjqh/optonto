"""CLaRO 模板加载、编号规范化与原子化提示词装配（离线、纯函数、无新依赖）。

- 模板固定两份：claro_templates_zh.txt（中文译制，默认）与 claro_templates_en.txt（MASEO 原文）；
- 两语言同编号、同 atomic/compound 分类、同占位符集合，加载时自检；
- 只向提示词注入 atomic 子集（67 条），compound 编号一律落回 T0 并记原因。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from . import prompts

LANGUAGES = ("zh", "en")
DEFAULT_LANG = "zh"
EXPECTED_TOTAL = 93
EXPECTED_ATOMIC = 67
EXPECTED_COMPOUND = 26
PLACEHOLDER_TOKEN = "__CLARO_ATOMIC_TEMPLATES__"

_TEMPLATE_RE = re.compile(r"^(\d+)\.\s+(.+?)\s*\|\s*(atomic|compound)\s*$")
_PLACEHOLDER_RE = re.compile(r"\[(?:EC|PC)\d+\]")
_NUMBER_RE = re.compile(r"^[#Tt]?\s*(\d+)(?:\.)?$")
_NONE_VALUES = {"", "none", "null", "n/a", "t0", "无", "-", "—"}


@dataclass(frozen=True)
class ClaroTemplate:
    number: int
    text: str
    kind: str

    @property
    def is_atomic(self) -> bool:
        return self.kind == "atomic"


def _path_for(lang: str) -> Path:
    return Path(__file__).with_name(f"claro_templates_{lang}.txt")


@lru_cache(maxsize=None)
def _parse(lang: str) -> tuple[ClaroTemplate, ...]:
    templates: dict[int, ClaroTemplate] = {}
    for raw in _path_for(lang).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _TEMPLATE_RE.match(line)
        if not match:
            raise ValueError(f"CLaRO 模板格式错误（{lang}）：{line[:60]}")
        number = int(match.group(1))
        if number in templates:
            raise ValueError(f"CLaRO 模板编号重复（{lang}）：{number}")
        templates[number] = ClaroTemplate(number, match.group(2).strip(), match.group(3))
    numbers = set(templates)
    if numbers != set(range(1, EXPECTED_TOTAL + 1)):
        raise ValueError(f"CLaRO 模板编号不是 1-{EXPECTED_TOTAL}（{lang}）：共 {len(numbers)} 条")
    atomic = sum(1 for item in templates.values() if item.is_atomic)
    compound = len(templates) - atomic
    if (atomic, compound) != (EXPECTED_ATOMIC, EXPECTED_COMPOUND):
        raise ValueError(
            f"CLaRO 模板分类数量不符（{lang}）：atomic={atomic} compound={compound}，"
            f"期望 {EXPECTED_ATOMIC}/{EXPECTED_COMPOUND}")
    return tuple(templates[number] for number in sorted(templates))


def _check_parity() -> None:
    zh = {item.number: item for item in _parse("zh")}
    en = {item.number: item for item in _parse("en")}
    if set(zh) != set(en):
        raise ValueError("CLaRO 中英文模板编号集合不一致")
    for number, zh_item in zh.items():
        en_item = en[number]
        if zh_item.kind != en_item.kind:
            raise ValueError(f"CLaRO 模板 {number} 的 atomic/compound 分类中英文不一致")
        zh_slots = sorted(_PLACEHOLDER_RE.findall(zh_item.text))
        en_slots = sorted(_PLACEHOLDER_RE.findall(en_item.text))
        if zh_slots != en_slots:
            raise ValueError(f"CLaRO 模板 {number} 的占位符中英文不一致：{zh_slots} / {en_slots}")


def normalize_lang(value) -> str:
    """请求值 → 合法语言；未知值回落默认中文（API 层已严格校验）。"""
    text = str(value or "").strip().lower()
    return text if text in LANGUAGES else DEFAULT_LANG


@lru_cache(maxsize=None)
def load_templates(lang: str = DEFAULT_LANG) -> dict[int, ClaroTemplate]:
    selected = normalize_lang(lang)
    _parse("zh")
    _parse("en")
    _check_parity()
    return {item.number: item for item in _parse(selected)}


def atomic_templates(lang: str = DEFAULT_LANG) -> list[ClaroTemplate]:
    return [item for item in load_templates(lang).values() if item.is_atomic]


def atomic_block(lang: str = DEFAULT_LANG) -> str:
    return "\n".join(f"{item.number}. {item.text}" for item in atomic_templates(lang))


def template_text(template_id, lang: str = DEFAULT_LANG) -> str:
    text = str(template_id or "").strip()
    if not text.isdigit():
        return ""
    item = load_templates(lang).get(int(text))
    return item.text if item else ""


def normalize_claro(value) -> tuple[str, str]:
    """模型/请求给的 claRO → (模板编号或 "T0", 原因)。原因为空串表示有效 atomic 模板。"""
    raw = str(value if value is not None else "").strip().strip("`")
    if raw.casefold() in _NONE_VALUES:
        return "T0", "none"
    match = _NUMBER_RE.match(raw)
    if not match:
        return "T0", "invalid"
    item = load_templates(DEFAULT_LANG).get(int(match.group(1)))
    if item is None:
        return "T0", "invalid"
    if not item.is_atomic:
        return "T0", "compound"
    return str(item.number), ""


@lru_cache(maxsize=2)
def build_atomize_system(lang: str = DEFAULT_LANG) -> str:
    """按语言装配完整原子模板清单，由模型在拆解时直接选用。"""
    return prompts.ATOMIZE_SYSTEM.replace(PLACEHOLDER_TOKEN, atomic_block(normalize_lang(lang)))
