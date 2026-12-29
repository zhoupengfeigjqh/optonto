"""CLaRO 双语模板加载与规范化单测。"""
import re

from app import claro

_SLOT_RE = re.compile(r"\[(?:EC|PC)\d+\]")


def test_templates_parse_both_languages_with_expected_counts():
    for lang in ("zh", "en"):
        items = claro.load_templates(lang)
        assert len(items) == 93
        assert sum(1 for item in items.values() if item.is_atomic) == 67
        assert sum(1 for item in items.values() if not item.is_atomic) == 26


def test_languages_share_number_kind_and_placeholders():
    zh = claro.load_templates("zh")
    en = claro.load_templates("en")
    assert set(zh) == set(en)
    differing = 0
    for number in zh:
        assert zh[number].kind == en[number].kind
        assert sorted(_SLOT_RE.findall(zh[number].text)) == sorted(_SLOT_RE.findall(en[number].text))
        if zh[number].text != en[number].text:
            differing += 1
    assert differing >= 30


def test_default_language_is_chinese_and_unknown_falls_back():
    assert claro.DEFAULT_LANG == "zh"
    assert claro.normalize_lang(None) == "zh"
    assert claro.normalize_lang("EN") == "en"
    assert claro.normalize_lang("fr") == "zh"
    assert claro.template_text("42") == "[EC1] 有哪些主要类型？"
    assert claro.template_text("42", "en") == "What are the main types of [EC1]"


def test_normalize_claro_matrix():
    assert claro.normalize_claro("42") == ("42", "")
    assert claro.normalize_claro(" 42. ") == ("42", "")
    assert claro.normalize_claro("#42") == ("42", "")
    assert claro.normalize_claro("T42") == ("42", "")
    assert claro.normalize_claro("none") == ("T0", "none")
    assert claro.normalize_claro("") == ("T0", "none")
    assert claro.normalize_claro(None) == ("T0", "none")
    # 43 是 compound 模板
    assert claro.normalize_claro("43") == ("T0", "compound")
    assert claro.normalize_claro("99") == ("T0", "invalid")
    assert claro.normalize_claro("abc") == ("T0", "invalid")


def test_atomic_block_only_lists_atomic_templates():
    block = claro.atomic_block("zh")
    lines = block.splitlines()
    assert len(lines) == 67
    assert lines[0].startswith("1. ")
    assert "42. [EC1] 有哪些主要类型？" in block
    assert re.search(r"(?m)^43\. ", block) is None
    assert re.search(r"(?m)^5\. ", block) is None
    assert "What are the main types of [EC1]" in claro.atomic_block("en")


def test_build_atomize_system_injects_selected_language():
    zh_prompt = claro.build_atomize_system("zh")
    en_prompt = claro.build_atomize_system("en")
    assert claro.PLACEHOLDER_TOKEN not in zh_prompt
    assert claro.PLACEHOLDER_TOKEN not in en_prompt
    assert "42. [EC1] 有哪些主要类型？" in zh_prompt
    assert "42. What are the main types of [EC1]" in en_prompt
    assert re.search(r"(?m)^43\. ", zh_prompt) is None
    assert "T1|T2|T3|T4|T5|T6" not in zh_prompt
