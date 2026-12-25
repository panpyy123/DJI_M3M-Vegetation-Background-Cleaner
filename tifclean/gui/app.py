"""GUI 应用启动入口。

隐藏自检参数（用于打包产物的自动化验证）：
    TIFClean.exe --smoke                    # 构建主窗口后 1.5s 自动退出
    TIFClean.exe --selftest-batch IN OUT   # 对 IN 目录执行一次真实批量处理
"""
from __future__ import annotations

import multiprocessing
import os
import sys


def _neutralize_shiboken_feature_loader() -> None:
    """中和 PySide6 6.11 shibokensupport 的 feature_imported 钩子。

    该钩子会对导入的模块执行 inspect.getsource；six.moves 的虚拟模块
    没有源码文件，触发即崩溃（TypeError: 'six' is a built-in module）。
    仅禁用 __feature__ 特性切换（我们未使用），不影响其它任何功能。
    """
    try:
        import PySide6  # noqa: F401  确保 shibokensupport 已加载
        from shibokensupport import feature
        feature.feature_imported = lambda module: None
    except Exception:
        pass  # PySide6 未安装或结构变化时静默跳过


def _selftest_batch(argv) -> int:
    """对输入目录执行一次真实批量处理（打包产物验证用），退出码 0/1。"""
    import logging
    import time

    from ..batch import batch_files_in_dir, build_unique_stems, run_batch
    from ..config import setup_logging
    from ..params import ProcessingParams
    from ..presets import SCENARIO_AUTO, apply_scenario
    from ..preview import generate_preview_from_cleaned

    setup_logging()
    log = logging.getLogger(__name__)
    try:
        flag_idx = argv.index("--selftest-batch")
        input_dir = os.path.abspath(argv[flag_idx + 1])
        output_dir = os.path.abspath(argv[flag_idx + 2])
    except (ValueError, IndexError):
        return 2

    files = list(batch_files_in_dir(input_dir))
    if not files:
        msg = f"SELFTEST no tif files in {input_dir}"
        log.error(msg)
        print(msg)
        return 3

    t0 = time.time()
    if "--standard" in argv:
        params = ProcessingParams(save_visuals=True)
    else:
        params = apply_scenario(ProcessingParams(save_visuals=True), SCENARIO_AUTO)
    events = []
    stats_by_stem: dict[str, dict] = {}
    summary = run_batch(files, output_dir, params, workers=None,
                        progress_cb=events.append)
    for ev in events:
        if ev.get("type") == "file_done":
            if ev.get("ok") and ev.get("stats"):
                stats_by_stem[ev.get("file", "")] = ev["stats"]
            elif not ev.get("ok") and ev.get("error"):
                msg = f"SELFTEST error [{ev.get('file')}]:\n{ev['error']}"
                log.error(msg)
                print(msg)
        elif ev.get("type") == "log":
            msg = f"SELFTEST log [{ev.get('level')}]: {ev.get('text')}"
            log.info(msg)
            print(msg)
    if summary["success"]:
        for stem, ipath in build_unique_stems(files):
            cleaned = os.path.join(output_dir, f"{stem}_cleaned.tif")
            if not os.path.isfile(cleaned):
                continue
            st = stats_by_stem.get(stem) or {}
            try:
                generate_preview_from_cleaned(
                    cleaned, ipath, output_dir,
                    red_band=params.red_band,
                    nir_band=params.nir_band,
                    green_band=params.green_band,
                    rededge_band=params.rededge_band,
                    blue_band=params.blue_band,
                    veg_index=st.get("veg_index", params.veg_index),
                    ndvi_thresh=st.get("ndvi_threshold"),
                    transparent_background=params.transparent_background,
                )
            except Exception as exc:  # 预览失败不影响核心自检
                log.warning("preview failed [%s]: %s", stem, exc)
                print(f"preview failed [{stem}]: {exc}")
    msg = f"SELFTEST summary={summary} elapsed={time.time() - t0:.1f}s"
    log.info(msg)
    print(msg)
    return 0 if summary["success"] and not summary["failed"] else 1


def main(argv=None) -> int:
    args = list(sys.argv if argv is None else argv)

    # Windows 下 ProcessPoolExecutor(spawn) 在打包后的 exe 中必须调用
    multiprocessing.freeze_support()

    # 必须先于任何 six.moves 相关导入执行（冻结 exe 中 PyInstaller 的
    # pyi_rth_pyside6 运行钩子会先于本函数加载 PySide6）。
    _neutralize_shiboken_feature_loader()

    if "--selftest-batch" in args:
        return _selftest_batch(args)

    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication

    from .. import APP_DISPLAY_NAME, APP_NAME, ORG_NAME, __version__
    from ..config import AppConfig, setup_logging
    from ..i18n import SUPPORTED, set_language
    from .icons import app_icon, ensure_ui_assets
    from .main_window import MainWindow
    from .style import THEME_AUTO, build_stylesheet, resolve_theme

    setup_logging()

    # 语言与主题偏好（在窗口创建前生效，避免闪烁）
    cfg = AppConfig()
    lang = cfg.data.get("language")
    set_language(lang if lang in SUPPORTED else None)
    theme_pref = cfg.data.get("theme") or THEME_AUTO

    app = QApplication(args)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(ORG_NAME)
    app.setStyle("Fusion")
    ui_assets = ensure_ui_assets()
    app.setStyleSheet(build_stylesheet(resolve_theme(theme_pref),
                                       ui_assets.get("check")))
    font = QFont("Microsoft YaHei UI", 9)
    app.setFont(font)
    app.setWindowIcon(app_icon())

    window = MainWindow(check_image=ui_assets.get("check"))
    window.show()

    if "--smoke" in args:
        # 自动化冒烟：构建完成后自动退出
        QTimer.singleShot(1500, app.quit)
        return app.exec()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
