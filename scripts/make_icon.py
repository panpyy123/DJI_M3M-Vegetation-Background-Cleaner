"""生成应用图标文件 assets/app.ico 与 assets/app.png。"""
import os
import sys

# 允许从任意目录直接运行本脚本
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtGui import QGuiApplication

from tifclean.gui.icons import write_icon_files


def main() -> int:
    app = QGuiApplication(sys.argv)
    ico, png = write_icon_files("assets")
    print(f"icon written: {ico}\n               {png}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
