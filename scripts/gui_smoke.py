"""GUI 冒烟测试：offscreen 模式下构建主窗口、校验滚轮防误改与正式 UI 渲染。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tifclean.gui.band_dialog import BandSelectorDialog  # noqa: E402
from tifclean.gui.main_window import MainWindow  # noqa: E402
from tifclean.params import ProcessingParams  # noqa: E402


def _send_wheel_up(widget) -> None:
    ev = QWheelEvent(
        QPointF(5, 5), QPointF(5, 5),
        QPoint(0, 0), QPoint(0, 120),
        Qt.NoButton, Qt.NoModifier,
        Qt.ScrollUpdate, False,
    )
    QApplication.sendEvent(widget, ev)


def main() -> int:
    app = QApplication(sys.argv)

    from tifclean.gui.icons import ensure_ui_assets
    from tifclean.gui.style import build_stylesheet
    assets = ensure_ui_assets()
    qss = build_stylesheet("light", assets.get("check"))
    assert "QGroupBox" in qss and "QCheckBox" in qss
    app.setStyle("Fusion")
    app.setStyleSheet(qss)

    window = MainWindow(check_image=assets.get("check"))
    window._on_theme_changed("light")
    window.show()
    app.processEvents()

    # 截图输出以供视觉审查
    shot = window.grab()
    out = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "assets", "ui_preview.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    shot.save(out, "PNG")

    # 1) 窗口与控件构建（4 列：文件名、状态、植被占比、大小；无手动性能选项页）
    assert window.windowTitle().startswith("VegExtract"), window.windowTitle()
    assert window.table.columnCount() == 4
    assert not hasattr(window, "perf_combo")
    assert not hasattr(window, "workers_spin")

    # 2) 验证鼠标滚轮不会误选或误改数值框/下拉框
    orig_ndvi = window.ndvi_margin_spin.value()
    orig_manual = window.manual_threshold_spin.value()
    orig_sensor = window.sensor_combo.currentIndex()
    orig_scene = window.scene_combo.currentIndex()
    orig_idx = window.veg_index_combo.currentIndex()
    _send_wheel_up(window.ndvi_margin_spin)
    _send_wheel_up(window.manual_threshold_spin)
    _send_wheel_up(window.sensor_combo)
    _send_wheel_up(window.scene_combo)
    _send_wheel_up(window.veg_index_combo)
    assert window.ndvi_margin_spin.value() == orig_ndvi
    assert window.manual_threshold_spin.value() == orig_manual
    assert window.sensor_combo.currentIndex() == orig_sensor
    assert window.scene_combo.currentIndex() == orig_scene
    assert window.veg_index_combo.currentIndex() == orig_idx

    # 2b) 智能场景识别与手动阈值模式联动（不含重复机型项；含强力深度去土；透明背景默认开启）
    assert window.scene_combo.findData("auto") == 1
    assert window.method_combo.findData("auto_scene") >= 0
    assert window.method_combo.findData("manual") >= 0
    assert window.scene_combo.findData("hyperspectral_x20p") == -1
    assert window.scene_combo.findData("rgb_drone") == -1
    assert window.scene_combo.findData("strict_clean") > 0
    assert window.transparent_chk.isChecked()
    assert window.collect_params().transparent_background is True
    # 切换到自动场景识别：应禁用手动余量/阈值输入框
    window.scene_combo.setCurrentIndex(window.scene_combo.findData("auto"))
    assert window.collect_params().auto_scene is True
    assert not window.ndvi_margin_spin.isEnabled()
    assert not window.manual_threshold_spin.isEnabled()
    # 切换到手动固定阈值：应启用 manual_threshold_spin 并禁用 ndvi_margin_spin
    window.method_combo.setCurrentIndex(window.method_combo.findData("manual"))
    assert window.collect_params().method == "manual"
    assert window.manual_threshold_spin.isEnabled()
    assert not window.ndvi_margin_spin.isEnabled()
    # 切换到强力深度去土预设：应切回 standard + osavi 并启用 ndvi_margin_spin
    s_idx = window.scene_combo.findData("strict_clean")
    window.scene_combo.setCurrentIndex(s_idx)
    assert window.collect_params().veg_index == "osavi"
    assert window.ndvi_margin_spin.isEnabled()
    rgb_sensor = window.sensor_combo.findData("generic_rgb")
    window.sensor_combo.setCurrentIndex(rgb_sensor)
    rgb_p = window.collect_params()
    assert rgb_p.veg_index == "exg" and rgb_p.sensor_preset == "generic_rgb"

    # 2c) 文件列表勾选 / 全选 / 仅选未处理
    import tempfile
    from tests.test_core import make_synthetic_tif
    with tempfile.TemporaryDirectory() as td:
        make_synthetic_tif(os.path.join(td, "f1.tif"))
        make_synthetic_tif(os.path.join(td, "f2.tif"))
        window.input_row.set_text(td)
        window.refresh_file_list()
        assert window.table.rowCount() == 2
        assert len(window._checked_rows()) == 2
        window._on_select_all_clicked(False)
        assert len(window._checked_rows()) == 0
        window._on_select_all_clicked(True)
        assert len(window._checked_rows()) == 2
        # 模拟 f1 完成：应标注已处理并自动取消勾选，保留 f2 待处理
        window._on_file_status("f1", "ok")
        assert len(window._checked_rows()) == 1
        assert window._checked_rows() == [1]
        window._select_unprocessed_files()
        assert window._checked_rows() == [1]

    # 3) 参数收集/应用往返（性能默认 auto 智能调度）
    p = ProcessingParams(
        ndvi_margin=0.09, nir_pct=20, min_veg_pixels=120,
        enable_shadow_recovery=True, shadow_recovery_pixels=4,
    )
    p.apply_sensor_preset("cubert_x20p")
    window.apply_params(p)
    back = window.collect_params()
    assert back.ndvi_margin == 0.09
    assert back.nir_pct == 20
    assert back.min_veg_pixels == 120
    assert back.enable_shadow_recovery is True
    assert back.shadow_recovery_pixels == 4
    assert back.sensor_preset == "cubert_x20p"
    assert back.red_band == 81 and back.nir_band == 114 and back.green_band == 51
    assert back.performance_profile == "auto"

    # 4) 波段选择器对话框：加载 X20P、Excel 粘贴与滚轮防误改
    dlg = BandSelectorDialog(sensor_preset="cubert_x20p", red_band=81,
                             nir_band=114, green_band=51, parent=window)
    assert dlg.table.rowCount() == 164
    _send_wheel_up(dlg.red_spin)
    assert dlg.red_spin.value() == 81
    dlg._apply_parsed_wavelengths([(1, 450.0), (2, 550.0), (3, 670.0), (4, 800.0)])
    cfg = dlg.result_config()
    assert cfg["green_band"] == 2 and cfg["red_band"] == 3 and cfg["nir_band"] == 4
    dlg.close()

    # 5) 预设保存/删除
    window.config.save_preset("smoke-test", p)
    window._reload_preset_combo()
    assert window.preset_combo.findData("smoke-test") >= 0
    window.preset_combo.setCurrentIndex(
        window.preset_combo.findData("smoke-test"))
    window.config.delete_preset("smoke-test")
    window._reload_preset_combo()
    assert window.preset_combo.findData("smoke-test") == -1

    # 6) 自动输出框在运行结束后仍保持禁用
    window.auto_output_chk.setChecked(True)
    window._set_running(True)
    window._set_running(False)
    assert not window.output_row.isEnabled()

    # 7) 日志时间戳在切主题时保持不变
    window._log("info", "smoke test log line")
    orig_stamp = window._log_entries[-1][0]
    window._on_theme_changed("dark")
    window._on_theme_changed("light")
    assert window._log_entries[-1][0] == orig_stamp
    window._on_theme_changed("auto")

    # 8) 语言切换：中 → 英 → 中；语言菜单标题恒为 "Language"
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

    window.close()
    print("GUI SMOKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
