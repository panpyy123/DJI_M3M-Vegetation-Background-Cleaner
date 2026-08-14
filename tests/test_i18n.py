"""国际化模块测试：词条完整性、切换、格式化与回退。"""
import pytest

from tifclean.i18n import (LANG_EN, LANG_ZH, STRINGS, default_language,
                           get_language, method_label, set_language,
                           stage_label, tr)


def test_catalog_complete():
    for key, table in STRINGS.items():
        assert isinstance(table, dict), key
        assert LANG_ZH in table, f"{key} 缺中文"
        assert LANG_EN in table, f"{key} 缺英文"
        assert table[LANG_ZH].strip(), f"{key} 中文为空"
        assert table[LANG_EN].strip(), f"{key} 英文为空"


def test_switch_and_tr():
    set_language(LANG_ZH)
    assert tr("btn.start") == "▶  开始处理"
    set_language(LANG_EN)
    assert tr("btn.start") == "▶  Start"
    set_language(LANG_ZH)


def test_invalid_language_falls_back():
    set_language("xx")
    assert get_language() in (LANG_ZH, LANG_EN)


def test_tr_format_and_fallback():
    set_language(LANG_ZH)
    assert tr("files.found", 3) == "发现 3 个待处理文件"
    assert tr("no.such.key") == "no.such.key"  # 缺失键回退键名
    # 参数过多/过少不崩溃
    assert tr("files.found", 1, 2, 3)
    assert tr("files.found")


def test_helpers():
    set_language(LANG_EN)
    assert stage_label("masking") == "Computing mask"
    assert method_label("adaptive") == "Adaptive (high-canopy protection)"
    assert stage_label("unknown") == tr("status.running")
    assert method_label("unknown") == tr("param.method")


def test_default_language_returns_supported():
    assert default_language() in (LANG_ZH, LANG_EN)
