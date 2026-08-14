"""GUI 冒烟测试：offscreen 模式下构建主窗口、走一遍关键交互。"""
import os
import sys

# 允许从任意目录直接运行本脚本
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# 与 tifclean.gui.app 一致：matplotlib 必须先于 PySide6 加载，
# 否则 shiboken 签名加载器在 six.moves 虚拟模块上崩溃。
import tifclean.preview  # noqa: E402, F401

from PySide6.QtWidgets import QApplication  # noqa: E402

from tifclean.gui.main_window import MainWindow  # noqa: E402
from tifclean.params import ProcessingParams  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)

    # 0) 样式表与 UI 资源生成
    from tifclean.gui.icons import ensure_ui_assets
    from tifclean.gui.style import build_stylesheet
    assets = ensure_ui_assets()
    qss = build_stylesheet(assets.get("check"))
    assert "QGroupBox" in qss and "QCheckBox" in qss
    if assets.get("check"):
        assert os.path.isfile(assets["check"].replace("/", os.sep))
    app.setStyle("Fusion")
    app.setStyleSheet(qss)

    window = MainWindow()
    window.show()
    app.processEvents()

    # 截图输出（供人工查看 UI 效果；offscreen 平台同样可渲染）
    try:
        shot = window.grab()
        out = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "assets", "ui_preview.png")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shot.save(out, "PNG")
        print(f"screenshot saved: {out}")
    except Exception as exc:
        print(f"screenshot failed: {exc}")

    # 1) 窗口与控件构建
    assert window.windowTitle().startswith("VegExtract"), window.windowTitle()
    assert window.table.columnCount() == 3

    # 2) 参数收集/应用往返
    p = ProcessingParams(ndvi_margin=0.09, nir_pct=20, min_veg_pixels=120,
                         enable_shadow_recovery=True,
                         shadow_recovery_pixels=4)
    window.apply_params(p)
    back = window.collect_params()
    assert back.ndvi_margin == 0.09
    assert back.nir_pct == 20
    assert back.min_veg_pixels == 120
    assert back.enable_shadow_recovery is True
    assert back.shadow_recovery_pixels == 4

    # 3) 预设保存/删除
    window.config.save_preset("smoke-test", p)
    window._reload_preset_combo()
    assert window.preset_combo.findData("smoke-test") >= 0
    window.preset_combo.setCurrentIndex(
        window.preset_combo.findData("smoke-test"))
    window.config.delete_preset("smoke-test")
    window._reload_preset_combo()
    assert window.preset_combo.findData("smoke-test") == -1

    # 4) 无效目录提示
    window.input_row.set_text(r"Z:\not-exists-dir")
    window.refresh_file_list()
    assert window.table.rowCount() == 0

    # 5) 日志面板
    window._log("info", "smoke test log line")
    assert window.log_view.document().blockCount() >= 1

    # 6) 语言切换：中 → 英 → 中；语言菜单标题恒为 "Language"
    from tifclean.i18n import LANG_EN, LANG_ZH, get_language
    assert window.lang_menu.title() == "Language"
    window._on_language_changed(LANG_EN)
    assert get_language() == LANG_EN
    assert window.lang_menu.title() == "Language"
    assert window.start_button.text() == "▶  Start"
    assert window.table.horizontalHeaderItem(0).text() == "Name"
    window._on_language_changed(LANG_ZH)
    assert get_language() == LANG_ZH
    assert window.lang_menu.title() == "Language"
    assert window.start_button.text() == "▶  开始处理"

    # 7) 主题：深色样式表、系统深色检测、浅色主题下基础控件不残留深色
    from tifclean.gui.style import (build_stylesheet, detect_system_dark,
                                    resolve_theme)
    dark_qss = build_stylesheet("dark")
    assert "#171a1f" in dark_qss
    light_qss = build_stylesheet("light")
    assert "#eef1f4" in light_qss and "#f6f8fa" in light_qss
    assert isinstance(detect_system_dark(), bool)
    assert resolve_theme("auto") in ("light", "dark")

    # 强制浅色主题后，应用样式表必须为浅色且日志按浅色重渲染
    window._on_theme_changed("light")
    qss = QApplication.instance().styleSheet()
    assert "background: #eef1f4" in qss
    assert not window._dark
    window._log("info", "theme smoke line")
    html = window.log_view.toPlainText()
    assert "theme smoke line" in html
    window._on_theme_changed("dark")
    assert window._dark
    html = window.log_view.toPlainText()
    assert "theme smoke line" in html  # 重渲染后旧日志仍在
    window._on_theme_changed("auto")

    # 8) 隐私脱敏
    from tifclean.privacy import redact
    import os as _os
    secret = _os.path.expanduser("~") + "\\data"
    assert secret not in redact(f"path {secret} done")

    window.close()
    print("GUI SMOKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
