"""VegExtract 启动入口（GUI）。

用法：
    python main.py          启动图形界面
    python -m tifclean ...  命令行模式（见 python -m tifclean --help）
"""
import sys

from tifclean.gui.app import main

if __name__ == "__main__":
    sys.exit(main())
