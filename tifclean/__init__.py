"""VegExtract — 多光谱 TIF 植被提取软件。

- tifclean.core.processing  核心算法（NDVI Otsu + NIR 下限）
- tifclean.batch            多进程批量处理，带进度/取消事件
- tifclean.gui              PySide6 图形界面
- tifclean.cli              命令行入口（python -m tifclean）
"""

__version__ = "1.3.3"
APP_NAME = "VegExtract"
APP_DISPLAY_NAME = "VegExtract · 多光谱植被提取"
APP_SUBTITLE = "去土留绿 · NDVI-Otsu 自动分割"
ORG_NAME = "VegExtract"
AUTHOR = "Pan Yanyu"
COPYRIGHT = "© 2026 Pan Yanyu"
