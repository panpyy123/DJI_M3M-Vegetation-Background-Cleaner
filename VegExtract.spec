# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置（onedir：dist/VegExtract/VegExtract.exe）。

构建：
    .venv\\Scripts\\python -m PyInstaller --noconfirm --clean VegExtract.spec
"""
from PyInstaller.utils.hooks import collect_all

datas, binaries, hiddenimports = [], [], []
# rasterio 自带 GDAL DLL / PROJ 数据 / 内部子模块，必须整包收集
for pkg in ("rasterio", "certifi"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter", "PyQt5", "PyQt6", "IPython", "pytest",
        # 预览已改用纯 Pillow/NumPy 线程安全渲染，不再依赖 matplotlib
        "matplotlib",
        # 以下仅被 rasterio.rio.* CLI 可选功能引用，GUI 不用
        "pandas", "scipy", "numba", "llvmlite",
        "openpyxl", "lxml", "jinja2", "pyarrow",
    ],
    noarchive=False,
)

# =============================================================================
# 体积瘦身：剔除用不到的 Qt 模块、OpenCV 视频 I/O、BLAS 与图片格式插件
# =============================================================================
import re  # noqa: E402

_KEEP_QT_MODULES = ("core", "gui", "widgets")


def _is_qt_file(low: str) -> bool:
    """是否位于 PySide6/Qt* 名下（.pyd 与 Qt6*.dll 两种命名）。"""
    return low.startswith("pyside6/qt")


def _keep_binary(name: str) -> bool:
    low = name.replace("\\", "/").lower()
    if _is_qt_file(low):
        if low.endswith(".conf"):            # 必须保留 qt.conf
            return True
        for mod in _KEEP_QT_MODULES:
            if low.startswith(f"pyside6/qt{mod}") or \
                    low.startswith(f"pyside6/qt6{mod}"):
                return True
        return False                          # 其余 Qt 模块（Qml/Quick/Pdf…）丢弃
    if low.startswith("pyside6/plugins/") and not low.startswith((
            "pyside6/plugins/platforms/",
            "pyside6/plugins/styles/",
            "pyside6/plugins/imageformats/",
            "pyside6/plugins/iconengines/")):
        return False                          # 只保留必要 Qt 插件
    if low.endswith("opengl32sw.dll"):        # WebEngine 软件渲染回退
        return False
    if "opencv_videoio" in low:               # 视频读写（本项目只用核心图像处理）
        return False
    # 注意：libopenblas 不能删——numpy 的 _multiarray_umath 直接链接它
    for plugin in ("_avif", "_webp", "_jpgxl", "_jxl"):
        if low.startswith("pil/") and plugin in low:
            return False                      # 现代图片格式插件（只用 PNG/JPEG）
    return True


def _keep_data(name: str) -> bool:
    low = name.replace("\\", "/").lower()
    if low.startswith(("pyside6/qml/", "pyside6/translations/",
                       "pyside6/examples/")):
        return False
    if low.startswith("pyside6/plugins/") and not low.startswith((
            "pyside6/plugins/platforms/",
            "pyside6/plugins/styles/",
            "pyside6/plugins/imageformats/",
            "pyside6/plugins/iconengines/")):
        return False
    return True


_before_bin, _before_data = len(a.binaries), len(a.datas)
a.binaries = [b for b in a.binaries if _keep_binary(b[0])]
a.datas = [d for d in a.datas if _keep_data(d[0])]
print(f"[slim] binaries {_before_bin} -> {len(a.binaries)}, "
      f"datas {_before_data} -> {len(a.datas)}")

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="VegExtract",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/app.ico",
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="VegExtract",
)
