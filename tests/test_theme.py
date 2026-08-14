"""主题样式表测试：两套模板关键配色齐全、主题解析正确。"""
from tifclean.gui.style import (build_stylesheet, detect_system_dark,
                                resolve_theme)


def test_light_template_covers_base_widgets_and_log():
    qss = build_stylesheet("light")
    assert "#eef1f4" in qss          # 窗口/基础控件底色（修复系统深色残留）
    assert "#f6f8fa" in qss          # 浅色日志面板
    assert "#ffffff" in qss          # 卡片
    assert "%(check_extra)s" not in qss


def test_dark_template():
    qss = build_stylesheet("dark")
    assert "#171a1f" in qss          # 深色窗口底色
    assert "#10141a" in qss          # 深色日志面板
    assert "#20252c" in qss          # 深色卡片


def test_checkmark_image_inserted():
    qss = build_stylesheet("light", "C:/x/check.png")
    assert "image: url(C:/x/check.png);" in qss
    assert "%(check_extra)s" not in qss


def test_resolve_theme():
    assert resolve_theme("light") == "light"
    assert resolve_theme("dark") == "dark"
    assert resolve_theme("auto") in ("light", "dark")
    assert resolve_theme("bogus") in ("light", "dark")


def test_system_dark_detection_returns_bool():
    assert isinstance(detect_system_dark(), bool)
