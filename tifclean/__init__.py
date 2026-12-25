"""VegExtract — 多光谱 / 高光谱 / RGB 植被提取软件。

- tifclean.scene_detect     逐图自动场景识别与土壤锚定 Otsu 引擎
- tifclean.core.processing  核心算法（智能场景 / 多指数 Otsu + NIR 下限 + 手动阈值）
- tifclean.batch            多进程批量处理，带进度/取消事件
- tifclean.gui              PySide6 图形界面
- tifclean.cli              命令行入口（python -m tifclean）
"""

__version__ = "1.6.0"
APP_NAME = "VegExtract"
APP_DISPLAY_NAME = "VegExtract · 多光谱/高光谱/RGB 植被提取"
APP_SUBTITLE = "去土留绿 · 智能场景识别与多指数植被分割"
ORG_NAME = "VegExtract"
AUTHOR = "Pan Yanyu"
COPYRIGHT = "© 2026 Pan Yanyu"
