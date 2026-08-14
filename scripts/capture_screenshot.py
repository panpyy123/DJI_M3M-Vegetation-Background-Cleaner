"""真实窗口截图：加载样例数据 → 真实跑一遍处理 → 抓取窗口存 PNG。

用法（真实桌面平台，窗口会短暂显示几秒）：
    .venv\\Scripts\\python scripts\\capture_screenshot.py <输入目录> <输出PNG>
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QMessageBox

from tifclean.config import AppConfig, setup_logging
from tifclean.i18n import LANG_ZH, set_language
from tifclean.gui.icons import app_icon, ensure_ui_assets
from tifclean.gui.style import THEME_LIGHT, build_stylesheet


def main() -> int:
    sample_dir = os.path.abspath(sys.argv[1])
    out_png = os.path.abspath(sys.argv[2])

    setup_logging()
    cfg = AppConfig()
    set_language(LANG_ZH)          # 截图统一用中文界面

    # 必须先中和 shibokensupport 钩子（与 gui.app.main 相同），
    # 否则 matplotlib/six.moves 在 PySide6 之后导入会崩溃
    from tifclean.gui.app import _neutralize_shiboken_feature_loader
    _neutralize_shiboken_feature_loader()
    from tifclean.gui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    ui_assets = ensure_ui_assets()
    app.setStyleSheet(build_stylesheet(THEME_LIGHT, ui_assets.get("check")))
    app.setFont(QFont("Microsoft YaHei UI", 9))
    app.setWindowIcon(app_icon())

    # 截图流程中不弹对话框
    QMessageBox.information = lambda *a, **k: None
    QMessageBox.warning = lambda *a, **k: None
    QMessageBox.about = lambda *a, **k: None

    window = MainWindow(check_image=ui_assets.get("check"))
    window.show()
    app.processEvents()

    window.input_row.set_text(sample_dir)
    window.refresh_file_list()
    app.processEvents()

    # 真实跑一遍批量处理（小样例很快），完成后表格显示 ✓ 状态并生成预览
    if window.table.rowCount():
        window.on_start()
        deadline = time.time() + 60
        while window.worker is not None and time.time() < deadline:
            app.processEvents()
            time.sleep(0.05)

    # 打开第一个文件的预览页（概览图：NDVI / 掩膜 / 结果）
    if window.table.rowCount():
        window._show_preview_for_row(0)
    app.processEvents()

    def shoot() -> None:
        pixmap = window.grab()
        os.makedirs(os.path.dirname(out_png), exist_ok=True)
        pixmap.save(out_png, "PNG")
        print(f"saved: {out_png} ({pixmap.width()}x{pixmap.height()})")
        app.quit()

    QTimer.singleShot(1200, shoot)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
